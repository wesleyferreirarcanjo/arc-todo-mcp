import json
from copy import deepcopy
from types import SimpleNamespace

import pytest
from mcp.server.lowlevel.server import request_ctx
from mcp.types import CallToolRequest, CallToolRequestParams
from pydantic import ValidationError

from app import mcp_server
from app.caller_auth import get_caller_token
from app.tool_registry import PublishSkillInventoryInput
from app.tools.handlers import arc_todo_client


def snapshot():
    return {
        "schemaVersion": 1, "sourceId": "desktop", "revision": "v1",
        "capturedAt": "2026-12-31T00:00:00Z",
        "requestId": "1ae1cfb6-8794-458b-9d1f-c578db9169ea",
        "partitions": [{"key": "skills", "complete": True, "entries": [{
            "kind": "skill", "sourceKey": "personal:demo", "name": "demo",
            "provider": "Personal", "summary": "Demo", "revision": "r1",
            "filePath": "skills/demo/SKILL.md", "tags": ["demo"],
            "links": [{"kind": "tool", "sourceKey": "arc-todo:get_task"}],
            "agentModes": {"codex": "manual", "claude": "agent-only", "antigravity": "missing"},
        }]}],
    }


@pytest.mark.asyncio
async def test_publish_only_as_caller(monkeypatch):
    calls = []
    receipt = {"changed": True, "revision": "v1", "partial": False, "lastSuccessfulAt": None}

    async def post(method, path, *, json_body):
        calls.append((get_caller_token(), method, path, json_body))
        return receipt

    async def heartbeat(**kwargs):
        return []

    monkeypatch.setattr(arc_todo_client, "request", post)
    monkeypatch.setattr(mcp_server, "heartbeat", heartbeat)
    key = "publish_skill_inventory"
    main, demand, _ = mcp_server.split_ops_keys({key})
    server, _ = mcp_server.build_mcp_server(main, on_demand=demand)
    payload = snapshot()
    params = CallToolRequestParams(name="more_tools", arguments={"name": key, "arguments": payload})
    request = CallToolRequest(method="tools/call", params=params)
    for headers in ({}, {"authorization": "Bearer caller"}):
        ctx = request_ctx.set(SimpleNamespace(request=SimpleNamespace(headers=headers)))
        try:
            result = (await server.request_handlers[CallToolRequest](request)).root
        finally:
            request_ctx.reset(ctx)
        if not headers:
            assert result.isError and not calls
        else:
            assert not result.isError and json.loads(result.content[0].text) == receipt
    assert calls == [("caller", "POST", "/skill-library/snapshots", payload)]


def test_invalid_snapshots():
    for override in ({"schemaVersion": 2}, {"schemaVersion": True}, {"ownerId": "other"},
                     {"requestId": "not-a-uuid"}, {"capturedAt": "yesterday"},
                     {"sourceId": "x" * 129}, {"partitions": []}):
        with pytest.raises(ValidationError):
            PublishSkillInventoryInput.model_validate(snapshot() | override)
    for override in ({"kind": "command"}, {"owner": "other"}, {"agentModes": {"codex": "auto"}},
                     {"filePath": "../secret"}, {"kind": "tool", "sourceKey": "unnamespaced"},
                     {"instructions": "x" * 32769}, {"links": [{"kind": "tool", "sourceKey": "x", "url": "bad"}]}):
        data = snapshot()
        data["partitions"][0]["entries"][0].update(override)
        with pytest.raises(ValidationError):
            PublishSkillInventoryInput.model_validate(data)
    data = snapshot()
    entries = data["partitions"][0]["entries"]
    for i in range(65):
        entries.append(deepcopy(entries[0]) | {"instructions": "x" * 32768, "sourceKey": str(i)})
    with pytest.raises(ValidationError, match="2 MiB"):
        PublishSkillInventoryInput.model_validate(data)
