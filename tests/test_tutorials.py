from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.mcp_server import MCP_TOOL_REGISTRY, split_ops_keys
from app.tools import workflows

tools = {t.key: t for t in MCP_TOOL_REGISTRY if t.key.startswith("tutorial_")}


@pytest.mark.asyncio
async def test_scoped_tutorial_render(monkeypatch):
    assert len(tools) == 5 and split_ops_keys(set(tools))[1] == set(tools)
    project = str(uuid4())
    monkeypatch.setattr(workflows, "resolve_board_scope", AsyncMock(return_value=("org", project)))
    request = AsyncMock(return_value={"jobId": str(uuid4())})
    monkeypatch.setattr(workflows.arc_todo_client, "request", request)
    tool = tools["tutorial_render"]
    body = dict(tutorialId=str(uuid4()), revision=1, format="webm", requestId="render")
    await tool.handler(tool.input_model(project_id="arc", arc_todo_token="private", **body))
    request.assert_awaited_once_with("POST", f"/projects/{project}/generation/tutorials/render", json_body=body)
    with pytest.raises(ValidationError):
        tool.input_model(project_id="arc", **body, audio="bytes")
