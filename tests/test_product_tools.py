import json

import pytest
import respx
from httpx import Response
from pydantic import ValidationError

from app.arc_todo_client import ArcTodoApiError, arc_todo_client
from app.mcp_server import build_mcp_server
from app.tool_registry import MCP_TOOL_REGISTRY
from app.tools.product import (
    DeleteProjectProductMapInput,
    GetProjectProductInput,
    ProductProjectInput,
    UpdateProjectProductInput,
    delete_project_product_map,
    get_project_product,
    list_project_product_maps,
    update_project_product,
)

ORG = "57df4a79-d87d-40e1-9fb0-2da29d8ebecf"
PROJECT = "d576e04d-f683-4b88-a374-0aab28a4be10"
MAPS_URL = f"http://api.test/organizations/{ORG}/projects/{PROJECT}/products"
URL = f"{MAPS_URL}/names"
IDS = {"organization_id": ORG, "project_id": PROJECT, "map_id": "names"}
PROJECT_IDS = {"organization_id": ORG, "project_id": PROJECT}
INDEX = {
    "revision": 4,
    "items": [
        {"id": "names", "kind": "module", "parentId": None, "title": "Names",
         "summary": "Pick names", "links": [], "hash": "h1"},
    ],
    "next": None,
}


def _point_client(monkeypatch):
    monkeypatch.setenv("ARC_TODO_API_BASE_URL", "http://api.test")
    arc_todo_client._base_url = "http://api.test"


def test_product_group_registers_map_tools():
    keys = sorted(t.key for t in MCP_TOOL_REGISTRY if t.group == "product")
    assert keys == [
        "delete_project_product_map",
        "get_project_product",
        "list_project_product_maps",
        "update_project_product",
    ]


@pytest.mark.asyncio
@respx.mock
async def test_list_maps_reads_the_project_collection(monkeypatch, caller_auth):
    _point_client(monkeypatch)
    maps = {"items": [{"id": "cloud", "name": "Arc Cloud", "revision": 2, "updatedAt": "x"}]}
    route = respx.get(MAPS_URL).mock(return_value=Response(200, json=maps))
    out = await list_project_product_maps(ProductProjectInput(**PROJECT_IDS))
    assert json.loads(out) == maps and route.call_count == 1


@pytest.mark.asyncio
@respx.mock
async def test_new_map_sends_name_with_records(monkeypatch, caller_auth):
    _point_client(monkeypatch)
    route = respx.patch(URL).mock(return_value=Response(200, json={
        "revision": 1, "changedIds": ["names"], "unchangedCount": 0,
    }))
    record = {"id": "names", "kind": "concept", "parentId": None, "title": "Names"}
    await update_project_product(
        UpdateProjectProductInput(**IDS, base_revision=0, name="Names", upserts=[record])
    )
    assert json.loads(route.calls.last.request.content) == {
        "base_revision": 0, "name": "Names", "upserts": [record],
    }


@pytest.mark.asyncio
@respx.mock
async def test_delete_map_targets_only_that_map(monkeypatch, caller_auth):
    _point_client(monkeypatch)
    route = respx.delete(URL).mock(return_value=Response(200, json={"deleted": "names"}))
    out = await delete_project_product_map(DeleteProjectProductMapInput(**IDS))
    assert json.loads(out) == {"deleted": "names"} and route.call_count == 1


@pytest.mark.asyncio
@respx.mock
async def test_summary_read_forwards_only_supplied_filters(monkeypatch, caller_auth):
    _point_client(monkeypatch)
    route = respx.get(URL).mock(return_value=Response(200, json=INDEX))
    out = await get_project_product(GetProjectProductInput(**IDS, q="rdap"))
    assert dict(route.calls.last.request.url.params) == {"q": "rdap"}
    assert json.loads(out) == INDEX
    assert route.calls.last.request.headers["Authorization"] == "Bearer token-abc"


@pytest.mark.asyncio
@respx.mock
async def test_acronym_resolves_once_then_reads_requested_excerpt(monkeypatch, caller_auth):
    _point_client(monkeypatch)
    scope = respx.get("http://api.test/scope/resolve").mock(
        return_value=Response(200, json={
            "status": "resolved",
            "organization": {"id": ORG},
            "project": {"id": PROJECT},
        })
    )
    route = respx.get(URL).mock(return_value=Response(200, json={
        "revision": 4, "items": [{"id": "impl", "body": {"source": {"path": "a.ts"}}}], "next": None,
    }))
    await get_project_product(
        GetProjectProductInput(project="arc", map_id="names", ids=["impl"], fields=["id", "body"])
    )
    assert scope.call_count == 1
    assert dict(route.calls.last.request.url.params) == {"ids": "impl", "fields": "id,body"}


@pytest.mark.asyncio
async def test_unknown_field_never_leaves_the_client(caller_auth):
    with pytest.raises(ValueError, match="html"):
        await get_project_product(GetProjectProductInput(**IDS, fields=["html"]))


@pytest.mark.asyncio
@respx.mock
async def test_one_record_update_sends_only_that_record(monkeypatch, caller_auth):
    _point_client(monkeypatch)
    reply = {"revision": 5, "changedIds": ["domain-availability"], "unchangedCount": 0}
    route = respx.patch(URL).mock(return_value=Response(200, json=reply))
    record = {"id": "domain-availability", "kind": "feature", "parentId": "names",
              "title": "Domain availability"}
    out = await update_project_product(
        UpdateProjectProductInput(**IDS, base_revision=4, upserts=[record])
    )
    sent = route.calls.last.request.content
    assert json.loads(sent) == {"base_revision": 4, "upserts": [record]}
    assert json.loads(out) == reply
    # A one-feature edit stays small no matter how many modules the project holds.
    assert len(sent) < 300 and len(out) < 100


@pytest.mark.asyncio
@respx.mock
async def test_stale_base_raises_once_with_current_revision(monkeypatch, caller_auth):
    _point_client(monkeypatch)
    route = respx.patch(URL).mock(return_value=Response(409, json={
        "statusCode": 409,
        "code": "ERR-ARC-SYS-03",
        "message": "Product changed since your last read and is now at revision 7. Read the records you need again and retry.",
        "revision": 7,
    }))
    with pytest.raises(ArcTodoApiError, match="revision 7") as error:
        await update_project_product(
            UpdateProjectProductInput(**IDS, base_revision=4, upserts=[{"id": "x"}])
        )
    assert error.value.status_code == 409 and route.call_count == 1


@pytest.mark.asyncio
@respx.mock
async def test_forbidden_caller_gets_no_content(monkeypatch, caller_auth):
    _point_client(monkeypatch)
    respx.get(URL).mock(return_value=Response(403, json={
        "statusCode": 403, "code": "ERR-ARC-ACL-01", "message": "You do not have access to this project.",
    }))
    with pytest.raises(ArcTodoApiError) as error:
        await get_project_product(GetProjectProductInput(**IDS))
    assert error.value.status_code == 403 and "body" not in str(error.value)


@pytest.mark.parametrize(
    "extra",
    [
        {"upserts": [{"id": "x"}]},
        {"base_revision": -1, "upserts": [{"id": "x"}]},
        {"base_revision": 1, "upserts": []},
        {"base_revision": 1, "name": "", "upserts": [{"id": "x"}]},
        {"base_revision": 1, "map_id": "Bad Id", "upserts": [{"id": "x"}]},
        {"base_revision": 1, "upserts": [{"id": str(i)} for i in range(101)]},
    ],
)
def test_bad_update_shapes_never_leave_the_client(extra):
    with pytest.raises(ValidationError):
        UpdateProjectProductInput(**{**IDS, **extra})


@pytest.mark.asyncio
async def test_disabled_product_group_is_not_listed_or_callable():
    from mcp.types import CallToolRequest, CallToolRequestParams, ListToolsRequest

    server, _ = build_mcp_server({"get_task"})
    listed = await server.request_handlers[ListToolsRequest](ListToolsRequest(method="tools/list"))
    assert [t.name for t in listed.root.tools] == ["get_task"]
    called = await server.request_handlers[CallToolRequest](
        CallToolRequest(
            method="tools/call",
            params=CallToolRequestParams(name="update_project_product", arguments={}),
        )
    )
    assert called.root.isError and "not enabled" in called.root.content[0].text
