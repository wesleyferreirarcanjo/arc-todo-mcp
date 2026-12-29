from json import loads
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.mcp_server import MCP_TOOL_REGISTRY, split_ops_keys
from app.tools import workflows, generation

tools = {t.key: t for t in MCP_TOOL_REGISTRY if t.group == "generation"}


def test_source_contract():
    names = {"generation_sources", "generation_source_save", "generation_asset"}
    assert names <= tools.keys()
    assert split_ops_keys(names) == (set(), names, names)
    with pytest.raises(ValidationError):
        generation.Asset(project_id="arc", jobId=uuid4(), operation="prepare", metadata={"path": "/secret"})


@pytest.mark.asyncio
async def test_transfer(monkeypatch):
    project, transfer = uuid4(), uuid4()
    monkeypatch.setattr(workflows, "resolve_board_scope", AsyncMock(return_value=("org", str(project))))
    path = f"/projects/{project}/generation/transfer/{transfer}"
    request = AsyncMock(return_value={"transferPath": path})
    monkeypatch.setattr(workflows.arc_todo_client, "request", request)
    tool = tools["generation_asset"]
    args = dict(project_id="arc", jobId=uuid4(), operation="fetch", ref=f"asset:{uuid4()}")
    gap = loads(await tool.handler(tool.input_model(**args)))
    assert gap["gap"] == "private-transfer-unavailable"
    request.assert_not_awaited()
    result = loads(await tool.handler(tool.input_model(**args, transfer="resource")))
    assert result["uri"] == "arc-generation://private" + path
    assert "transfer" not in request.await_args.kwargs["json_body"]
    download = AsyncMock(return_value=(b"host", "application/pdf", "file"))
    monkeypatch.setattr(workflows.arc_todo_client, "download", download)
    with pytest.raises(ValueError):
        await generation.read_asset("arc-generation://private/projects/../secrets")
    download.assert_not_awaited()
    assert (await generation.read_asset(result["uri"]))[0].content == b"host"
    download.assert_awaited_once_with(path)
