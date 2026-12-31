from __future__ import annotations

import json
from typing import Any

import httpx

from app.caller_auth import MISSING_CALLER_TOKEN_MESSAGE, get_caller_token
from app.config import settings


class ArcTodoApiError(Exception):
    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


class ArcTodoClient:
    def __init__(self) -> None:
        self._base_url = settings.arc_todo_api_base_url.rstrip("/")
        self._token = settings.arc_todo_access_token

    async def get_service_bearer_token(self) -> str:
        """Service-account token for startup / no-user-context calls only."""
        if not self._token:
            raise ArcTodoApiError(
                "Missing ARC_TODO_ACCESS_TOKEN: service-account calls require a pre-issued token"
            )
        return self._token

    def _auth_headers(self, *, allow_service_account: bool = False) -> dict[str, str]:
        # Says an agent is calling: the API refuses what only a person may do.
        source = {"X-Arc-Source": "mcp"}
        caller = get_caller_token()
        if caller:
            return {"Authorization": f"Bearer {caller}", **source}
        if allow_service_account and self._token:
            return {"Authorization": f"Bearer {self._token}", **source}
        raise ArcTodoApiError(
            MISSING_CALLER_TOKEN_MESSAGE,
            401,
        )

    async def _raise_api_error(self, response: httpx.Response) -> None:
        message = f"Request failed ({response.status_code})"
        try:
            data = response.json()
            if isinstance(data.get("message"), list):
                message = ", ".join(data["message"])
            elif isinstance(data.get("message"), str):
                message = data["message"]
            code = data.get("code")
            if isinstance(code, str) and code:
                message = f"{code}: {message}"
        except Exception:
            pass
        raise ArcTodoApiError(message, response.status_code)

    async def request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
        auth: bool = True,
        extra_headers: dict[str, str] | None = None,
        timeout: float = 60.0,
    ) -> Any:
        async with httpx.AsyncClient(timeout=timeout) as client:
            headers = None
            if auth:
                headers = self._auth_headers(allow_service_account=False)
            if extra_headers:
                headers = {**(headers or {}), **extra_headers}
            response = await client.request(
                method,
                f"{self._base_url}{path}",
                params=params,
                json=json_body,
                headers=headers,
            )
            if not response.is_success:
                await self._raise_api_error(response)
            if response.status_code == 204:
                return None
            if not response.content:
                return None
            return response.json()

    async def request_public(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
    ) -> Any:
        return await self.request(method, path, params=params, auth=False)

    async def download(self, path: str) -> tuple[bytes, str, str]:
        async with httpx.AsyncClient(timeout=120.0) as client:
            response = await client.get(
                f"{self._base_url}{path}",
                headers=self._auth_headers(allow_service_account=False),
            )
            if not response.is_success:
                await self._raise_api_error(response)
            content_type = response.headers.get("content-type", "application/octet-stream")
            filename = "download"
            disposition = response.headers.get("content-disposition")
            if disposition:
                if "filename*=" in disposition:
                    part = disposition.split("filename*=UTF-8''", 1)[-1]
                    filename = httpx.URL(part).raw_path.decode() if part else filename
                elif 'filename="' in disposition:
                    filename = disposition.split('filename="', 1)[-1].split('"', 1)[0]
            return response.content, content_type, filename

    @staticmethod
    def format_result(data: Any) -> str:
        return json.dumps(data, separators=(",", ":"), default=str)


arc_todo_client = ArcTodoClient()
