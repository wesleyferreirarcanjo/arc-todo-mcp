from __future__ import annotations

import contextlib
from typing import Any

import jsonschema
from mcp.server import Server
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from mcp.types import ImageContent, TextContent, Tool
from starlette.applications import Starlette
from starlette.routing import Mount
from pydantic import BaseModel

from app.agent_runs import heartbeat
from app.caller_auth import (
    caller_token_scope,
    get_session_id,
    remember_session_token,
    resolve_caller_token,
)
from app.tool_registry import MCP_TOOL_REGISTRY, ToolDefinition

# Import handlers so @register_tool decorators populate MCP_TOOL_REGISTRY.
import app.tools.cloud  # noqa: F401
import app.tools.design_inspect  # noqa: F401
import app.tools.handlers  # noqa: F401
import app.tools.hub  # noqa: F401
import app.tools.metrics  # noqa: F401
import app.tools.observer  # noqa: F401
import app.tools.product  # noqa: F401
import app.tools.workflows  # noqa: F401

ToolContent = TextContent | ImageContent


def _json_schema(model: type[BaseModel] | None) -> dict[str, Any]:
    if model is None:
        return {"type": "object", "properties": {}, "additionalProperties": False}
    schema = model.model_json_schema()
    schema.setdefault("additionalProperties", False)
    return schema


# Served at /mcp-ops so everyday clients on /mcp do not carry them.
OPS_GROUPS = {"cloud", "metrics", "observer", "hub"}


def split_ops_keys(enabled_keys: set[str]) -> tuple[set[str], set[str]]:
    """Split enabled tool keys into (/mcp keys, /mcp-ops keys)."""
    ops = {t.key for t in MCP_TOOL_REGISTRY if t.group in OPS_GROUPS} & enabled_keys
    return enabled_keys - ops, ops


def _slim_schema(node: Any) -> Any:
    """Drop generated noise from an advertised schema: titles and null defaults.

    An optional field also loses its null branch, unless its description mentions
    null (there null is a real value). Calls are validated against the full schema,
    so a client that still sends null keeps working.
    """
    if isinstance(node, list):
        return [_slim_schema(item) for item in node]
    if not isinstance(node, dict):
        return node
    slim: dict[str, Any] = {}
    for key, value in node.items():
        if key == "title" or (key == "default" and value is None):
            continue
        if key in ("properties", "$defs"):
            slim[key] = {name: _slim_schema(child) for name, child in value.items()}
        elif key in ("default", "enum", "const", "examples"):
            slim[key] = value
        else:
            slim[key] = _slim_schema(value)
    optional = "default" in node and node["default"] is None
    if optional and "anyOf" in slim and "null" not in node.get("description", ""):
        branches = [b for b in slim.pop("anyOf") if b != {"type": "null"}]
        slim = {**branches[0], **slim} if len(branches) == 1 else {"anyOf": branches, **slim}
    return slim


def advertised_schema(
    model: type[BaseModel] | None, *, authenticated: bool = False
) -> dict[str, Any]:
    """Schema sent to clients; arc_todo_token is hidden when a header carries the JWT."""
    schema = _slim_schema(_json_schema(model))
    if authenticated:
        schema["properties"].pop("arc_todo_token", None)
    return schema


def _request_headers(server: Server) -> dict[str, str] | None:
    try:
        request = server.request_context.request
    except LookupError:
        return None
    if request is None:
        return None
    return request.headers


def _caller_token_from_request(
    server: Server,
    *,
    tool_name: str | None = None,
    arguments: dict[str, Any] | None = None,
) -> str | None:
    return resolve_caller_token(
        _request_headers(server),
        tool_name=tool_name,
        arguments=arguments,
    )


def _agent_name(server: Server) -> str:
    try:
        info = server.request_context.session.client_params.clientInfo
        return (info.name or "").strip() or "Agent"
    except (LookupError, AttributeError):
        return "Agent"


def _as_tool_content(result: Any) -> list[ToolContent]:
    if isinstance(result, list):
        return result
    return [TextContent(type="text", text=result)]


def build_mcp_server(
    enabled_keys: set[str], name: str = "arc-todo"
) -> tuple[Server, StreamableHTTPSessionManager]:
    from app.tools.handlers import set_enabled_keys

    if "list_enabled_mcp_tools" in enabled_keys:
        set_enabled_keys(enabled_keys)

    enabled_tools: dict[str, ToolDefinition] = {
        tool.key: tool
        for tool in sorted(MCP_TOOL_REGISTRY, key=lambda t: t.sort_order)
        if tool.key in enabled_keys
    }

    call_schemas = {key: _json_schema(t.input_model) for key, t in enabled_tools.items()}

    server = Server(name)

    @server.list_tools()
    async def list_tools() -> list[Tool]:
        authenticated = _caller_token_from_request(server) is not None
        return [
            Tool(
                name=tool.key,
                description=tool.description,
                inputSchema=advertised_schema(
                    tool.input_model, authenticated=authenticated
                ),
            )
            for tool in enabled_tools.values()
        ]

    # The SDK would validate against the last advertised list, which varies per caller.
    @server.call_tool(validate_input=False)
    async def call_tool(name: str, arguments: dict[str, Any]) -> list[ToolContent]:
        tool = enabled_tools.get(name)
        if tool is None:
            raise ValueError(f"Tool '{name}' is not enabled")

        arguments = dict(arguments or {})
        try:
            jsonschema.validate(instance=arguments, schema=call_schemas[name])
        except jsonschema.ValidationError as exc:
            raise ValueError(f"Input validation error: {exc.message}") from exc
        token = _caller_token_from_request(
            server, tool_name=name, arguments=arguments
        )
        session_id = get_session_id(_request_headers(server))
        with caller_token_scope(token):
            if tool.input_model is None:
                result = await tool.handler(None)
            else:
                validated = tool.input_model.model_validate(arguments)
                result = await tool.handler(validated)
            messages = await heartbeat(
                tool=name,
                arguments=arguments,
                session_id=session_id,
                agent_name=_agent_name(server),
            )
        remember_session_token(session_id, token)

        return _as_tool_content(result) + messages

    session_manager = StreamableHTTPSessionManager(server)
    return server, session_manager


def build_mcp_asgi_app(session_manager: StreamableHTTPSessionManager) -> Starlette:
    from mcp.server.fastmcp.server import StreamableHTTPASGIApp

    return Starlette(routes=[Mount("/", app=StreamableHTTPASGIApp(session_manager))])


@contextlib.asynccontextmanager
async def mcp_lifespan(session_manager: StreamableHTTPSessionManager):
    async with session_manager.run():
        yield
