import json
import logging

import pytest
import respx
from httpx import Response
from mcp.types import CallToolRequest, CallToolRequestParams

from app.arc_todo_client import ArcTodoApiError, arc_todo_client
from app.mcp_server import build_mcp_server
from app.tools.handlers import (
    create_organization,
    create_project,
    delete_organization,
    get_test_login,
    update_organization,
    update_project,
    update_project_qa_info,
)
from app.tool_registry import (
    CreateOrganizationInput,
    CreateProjectInput,
    GetOrganizationInput,
    GetTestLoginInput,
    UpdateOrganizationInput,
    UpdateProjectInput,
    UpdateProjectQaInfoInput,
)

ORG_ID = "57df4a79-d87d-40e1-9fb0-2da29d8ebecf"
PROJECT_ID = "d576e04d-f683-4b88-a374-0aab28a4be10"
ACL_403 = {
    "statusCode": 403,
    "code": "ERR-ARC-ACL-01",
    "message": "This action is limited to administrators.",
}


def _point_client(monkeypatch):
    monkeypatch.setenv("ARC_TODO_API_BASE_URL", "http://api.test")
    monkeypatch.setenv("ARC_TODO_ACCESS_TOKEN", "token-abc")
    arc_todo_client._base_url = "http://api.test"
    arc_todo_client._token = "token-abc"


@pytest.mark.asyncio
@respx.mock
async def test_create_project_calls_api(monkeypatch, caller_auth):
    _point_client(monkeypatch)
    list_route = respx.get(f"http://api.test/organizations/{ORG_ID}/projects").mock(
        return_value=Response(200, json=[])
    )
    create_route = respx.post(
        f"http://api.test/organizations/{ORG_ID}/projects"
    ).mock(
        return_value=Response(
            201,
            json={
                "id": PROJECT_ID,
                "organizationId": ORG_ID,
                "name": "arc-todo",
                "description": None,
                "color": "#8778a3",
            },
        )
    )

    result = await create_project(
        CreateProjectInput(
            organization_id=ORG_ID,
            name="arc-todo",
            color="#8778a3",
        )
    )

    assert list_route.called
    assert create_route.called
    assert create_route.calls[0].request.headers["Authorization"] == "Bearer token-abc"
    assert '"name":"arc-todo"' in result
    assert '"color":"#8778a3"' in result


@pytest.mark.asyncio
@respx.mock
async def test_create_project_returns_existing_on_trimmed_name(monkeypatch, caller_auth):
    _point_client(monkeypatch)
    existing = {
        "id": PROJECT_ID,
        "organizationId": ORG_ID,
        "name": "arc-todo",
        "color": "#8778a3",
    }
    list_route = respx.get(f"http://api.test/organizations/{ORG_ID}/projects").mock(
        return_value=Response(200, json=[existing])
    )
    create_route = respx.post(f"http://api.test/organizations/{ORG_ID}/projects")

    result = await create_project(
        CreateProjectInput(organization_id=ORG_ID, name="  arc-todo  ")
    )

    assert list_route.called
    assert not create_route.called
    assert json.loads(result)["id"] == PROJECT_ID


@pytest.mark.asyncio
@respx.mock
async def test_create_organization_posts_when_missing(monkeypatch, caller_auth):
    _point_client(monkeypatch)
    list_route = respx.get("http://api.test/organizations").mock(
        return_value=Response(200, json=[])
    )
    create_route = respx.post("http://api.test/organizations").mock(
        return_value=Response(
            201,
            json={
                "id": ORG_ID,
                "name": "Throwaway",
                "slug": "throwaway",
                "color": "#737373",
            },
        )
    )

    result = await create_organization(
        CreateOrganizationInput(name="Throwaway", color="#737373")
    )

    assert list_route.called
    assert create_route.called
    body = json.loads(create_route.calls[0].request.content)
    assert body == {"name": "Throwaway", "color": "#737373"}
    assert json.loads(result)["id"] == ORG_ID


@pytest.mark.asyncio
@respx.mock
async def test_create_organization_returns_existing_on_trimmed_name(
    monkeypatch, caller_auth
):
    _point_client(monkeypatch)
    existing = {
        "id": ORG_ID,
        "name": "Throwaway",
        "slug": "throwaway",
        "color": "#737373",
    }
    list_route = respx.get("http://api.test/organizations").mock(
        return_value=Response(200, json=[existing])
    )
    create_route = respx.post("http://api.test/organizations")

    result = await create_organization(CreateOrganizationInput(name=" Throwaway "))

    assert list_route.called
    assert not create_route.called
    assert json.loads(result)["id"] == ORG_ID


@pytest.mark.asyncio
@respx.mock
async def test_update_organization_patches_name_and_color(monkeypatch, caller_auth):
    _point_client(monkeypatch)
    route = respx.patch(f"http://api.test/organizations/{ORG_ID}").mock(
        return_value=Response(
            200,
            json={
                "id": ORG_ID,
                "name": "Renamed",
                "slug": "throwaway",
                "color": "#111111",
            },
        )
    )

    result = await update_organization(
        UpdateOrganizationInput(
            organization_id=ORG_ID,
            name="Renamed",
            color="#111111",
        )
    )

    assert route.called
    body = json.loads(route.calls[0].request.content)
    assert body == {"name": "Renamed", "color": "#111111"}
    assert '"name":"Renamed"' in result


@pytest.mark.asyncio
@respx.mock
async def test_delete_organization_calls_api(monkeypatch, caller_auth):
    _point_client(monkeypatch)
    route = respx.delete(f"http://api.test/organizations/{ORG_ID}").mock(
        return_value=Response(204)
    )

    result = await delete_organization(GetOrganizationInput(organization_id=ORG_ID))

    assert route.called
    assert result == '{"deleted": true}'


@pytest.mark.asyncio
@respx.mock
async def test_update_project_patches_fields(monkeypatch, caller_auth):
    _point_client(monkeypatch)
    route = respx.patch(
        f"http://api.test/organizations/{ORG_ID}/projects/{PROJECT_ID}"
    ).mock(
        return_value=Response(
            200,
            json={
                "id": PROJECT_ID,
                "organizationId": ORG_ID,
                "name": "Renamed project",
                "description": "Notes",
                "color": "#222222",
            },
        )
    )

    result = await update_project(
        UpdateProjectInput(
            organization_id=ORG_ID,
            project_id=PROJECT_ID,
            name="Renamed project",
            description="Notes",
            color="#222222",
        )
    )

    assert route.called
    body = json.loads(route.calls[0].request.content)
    assert body == {
        "name": "Renamed project",
        "description": "Notes",
        "color": "#222222",
    }
    assert '"name":"Renamed project"' in result


@pytest.mark.asyncio
@respx.mock
async def test_create_organization_passthrough_admin_403(monkeypatch, caller_auth):
    _point_client(monkeypatch)
    respx.get("http://api.test/organizations").mock(return_value=Response(200, json=[]))
    respx.post("http://api.test/organizations").mock(
        return_value=Response(403, json=ACL_403)
    )

    with pytest.raises(ArcTodoApiError, match="ERR-ARC-ACL-01") as exc:
        await create_organization(CreateOrganizationInput(name="Throwaway"))

    assert exc.value.status_code == 403


QA_PATH = f"http://api.test/organizations/{ORG_ID}/projects/{PROJECT_ID}/qa-info"
FAKE_PASSWORD = "fictional-Pass-9271"


@pytest.mark.asyncio
@respx.mock
async def test_get_test_login_reads_one_login_without_logging_it(
    monkeypatch, caller_auth, caplog
):
    _point_client(monkeypatch)
    caplog.set_level(logging.DEBUG)
    respx.get("http://api.test/scope/resolve").mock(
        return_value=Response(
            200,
            json={
                "status": "resolved",
                "organization": {"id": ORG_ID},
                "project": {"id": PROJECT_ID},
            },
        )
    )
    respx.get(QA_PATH).mock(
        return_value=Response(
            200,
            json={
                "users": [{"label": "Member", "howToSignIn": "Email form"}],
                "logins": [{"id": "login-1", "environment": "Staging", "label": "Member"}],
            },
        )
    )
    read = respx.post(f"{QA_PATH}/logins/login-1/read").mock(
        return_value=Response(
            200,
            json={"username": "member@example.com", "password": FAKE_PASSWORD, "url": "https://s.test"},
        )
    )

    result = await get_test_login(
        GetTestLoginInput(project="arc", environment="Staging", label="Member")
    )

    assert json.loads(result) == {
        "url": "https://s.test",
        "username": "member@example.com",
        "password": FAKE_PASSWORD,
        "how_to_sign_in": "Email form",
    }
    assert json.loads(read.calls.last.request.content) == {"reason": "agent"}
    assert FAKE_PASSWORD not in caplog.text

    with pytest.raises(ValueError, match="Staging/Member"):
        await get_test_login(
            GetTestLoginInput(project="arc", environment="Staging", label="Admin")
        )
    assert read.call_count == 1


async def _call_tool(name, arguments):
    server, _ = build_mcp_server({name})
    result = await server.request_handlers[CallToolRequest](
        CallToolRequest(method="tools/call", params=CallToolRequestParams(name=name, arguments=arguments))
    )
    return result.root


@pytest.mark.asyncio
@respx.mock
async def test_update_qa_info_sends_kind_and_fakes_and_refuses_passwords(
    monkeypatch, caller_auth, caplog
):
    _point_client(monkeypatch)
    caplog.set_level(logging.DEBUG)
    put = respx.put(QA_PATH).mock(return_value=Response(200, json={}))
    ids = {"organization_id": ORG_ID, "project_id": PROJECT_ID}
    environment = {"name": "Staging", "url": "https://s.test", "kind": "test"}
    fake = {"service": "mail", "url": "http://localhost:1025", "covers": "send"}

    await update_project_qa_info(
        UpdateProjectQaInfoInput(
            **ids,
            environments=[environment],
            fakes=[{**fake, "reset_url": "http://localhost:1025/reset"}],
        )
    )
    assert json.loads(put.calls.last.request.content) == {
        "environments": [environment],
        "fakes": [{**fake, "resetUrl": "http://localhost:1025/reset"}],
    }

    secret = {"password": FAKE_PASSWORD}
    for extra in (
        secret,
        {"users": [{"label": "Member", **secret}]},
        {"environments": [{**environment, **secret}]},
        {"fakes": [{**fake, **secret}]},
    ):
        result = await _call_tool("update_project_qa_info", {**ids, **extra})
        assert result.isError
        assert "password" in result.content[0].text
        assert FAKE_PASSWORD not in result.content[0].text
    assert put.call_count == 1
    assert FAKE_PASSWORD not in caplog.text
