from __future__ import annotations

import json
from contextlib import contextmanager
from types import SimpleNamespace

import pytest
from mcp.server.lowlevel.server import request_ctx
from mcp.types import CallToolRequest, CallToolRequestParams, ListToolsRequest

from app.mcp_server import OPS_GROUPS, OPS_ONLY_KEYS, advertised_schema, build_mcp_server, split_ops_keys
from app.tool_registry import MCP_TOOL_REGISTRY, CreateTaskInput, UpdateDesignOrganizationInput

ALL_KEYS = {tool.key for tool in MCP_TOOL_REGISTRY}


@contextmanager
def _request(headers: dict[str, str]):
    token = request_ctx.set(SimpleNamespace(request=SimpleNamespace(headers=headers)))
    try:
        yield
    finally:
        request_ctx.reset(token)


async def _list(server, headers):
    with _request(headers):
        result = await server.request_handlers[ListToolsRequest](None)
    return {tool.name: tool for tool in result.root.tools}


async def _call(server, name, arguments):
    params = CallToolRequestParams(name=name, arguments=arguments)
    result = await server.request_handlers[CallToolRequest](
        CallToolRequest(method="tools/call", params=params)
    )
    return result.root


def test_slim_schema_keeps_a_field_named_title_and_meaningful_nulls():
    task = advertised_schema(CreateTaskInput)
    assert task["properties"]["title"]["type"] == "string"
    assert "title" in task["required"]
    assert '"default": null' not in json.dumps(task)

    folders = advertised_schema(UpdateDesignOrganizationInput)["properties"]
    for field in ("folder_id", "parent_id", "before_folder_id", "before_page_id"):
        assert {"type": "null"} in folders[field]["anyOf"]
    assert "anyOf" not in folders["tag_id"]


@pytest.mark.asyncio
async def test_token_field_is_listed_only_without_an_auth_header():
    server, _ = build_mcp_server({"get_task"})
    signed_in = await _list(server, {"authorization": "Bearer jwt"})
    assert "arc_todo_token" not in signed_in["get_task"].inputSchema["properties"]
    anonymous = await _list(server, {})
    assert "arc_todo_token" in anonymous["get_task"].inputSchema["properties"]


@pytest.mark.asyncio
async def test_calls_accept_hidden_token_and_null_but_reject_unknown_fields():
    server, _ = build_mcp_server({"list_enabled_mcp_tools"})
    await _list(server, {"authorization": "Bearer jwt"})
    for arguments in ({"arc_todo_token": "jwt"}, {"arc_todo_token": None}):
        assert not (await _call(server, "list_enabled_mcp_tools", arguments)).isError
    rejected = await _call(server, "list_enabled_mcp_tools", {"nope": 1})
    assert rejected.isError
    assert "Input validation error" in rejected.content[0].text


@pytest.mark.asyncio
async def test_ops_tools_are_served_apart_from_everyday_tools():
    main, on_demand, ops = split_ops_keys(ALL_KEYS)
    assert main | ops == ALL_KEYS and not main & ops
    assert on_demand < ops and not on_demand & OPS_ONLY_KEYS
    assert {t.group for t in MCP_TOOL_REGISTRY if t.key in ops - on_demand - OPS_ONLY_KEYS} == OPS_GROUPS
    assert not {key for key in on_demand if key.startswith("delete_")}

    server, _ = build_mcp_server(main, on_demand=on_demand)
    build_mcp_server(ops, name="arc-ops")
    listed = (await _call(server, "list_enabled_mcp_tools", {})).content[0].text
    assert set(json.loads(listed)) == main | on_demand


@pytest.mark.asyncio
async def test_more_tools_describes_and_runs_only_on_demand_tools(monkeypatch):
    from app.tools import handlers

    calls = []

    async def fake_request(method, path, **kwargs):
        calls.append((method, path))
        return {"id": "org"}

    monkeypatch.setattr(handlers.arc_todo_client, "request", fake_request)
    main, on_demand, _ = split_ops_keys(ALL_KEYS)
    server, _ = build_mcp_server(main, on_demand=on_demand)
    listed = await _list(server, {"authorization": "Bearer jwt"})
    assert set(listed) == main | {"more_tools"}

    with _request({"authorization": "Bearer jwt"}):
        described = await _call(server, "more_tools", {"name": "get_organization"})
        assert "organization_id" in json.loads(described.content[0].text)["arguments"]["properties"]
        assert not calls

        ran = await _call(
            server, "more_tools", {"name": "get_organization", "arguments": {"organization_id": "org"}}
        )
        assert not ran.isError and calls[0] == ("GET", "/organizations/org")

        bad = await _call(server, "more_tools", {"name": "get_organization", "arguments": {"nope": 1}})
        assert bad.isError and "Input validation error" in bad.content[0].text
        for name in ("delete_task", "get_task", "cloud_deploy"):
            assert (await _call(server, "more_tools", {"name": name, "arguments": {}})).isError


@pytest.mark.asyncio
async def test_everyday_tool_list_stays_under_budget():
    """Fails when descriptions or schemas grow back; shorten them before raising it."""
    main, on_demand, _ = split_ops_keys(ALL_KEYS)
    server, _ = build_mcp_server(main, on_demand=on_demand)
    tools = await _list(server, {"authorization": "Bearer jwt"})
    size = sum(
        len(json.dumps({"name": t.name, "description": t.description, "inputSchema": t.inputSchema},
                       separators=(",", ":"), ensure_ascii=False))
        for t in tools.values()
    )
    print("size", size, len(tools))
    assert size < 60_000
