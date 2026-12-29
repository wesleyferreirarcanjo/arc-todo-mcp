from uuid import uuid4
from unittest.mock import AsyncMock

import pytest
from pydantic import ValidationError

from app.mcp_server import MCP_TOOL_REGISTRY, split_ops_keys
from app.tools import workflows

tools = {t.key: t for t in MCP_TOOL_REGISTRY if t.group == "generation"}


def test_disabled_tools():
    expected = {"plan", "start", "status", "claim", "checkpoint", "cancel", "resume"}
    assert {"generation_" + name for name in expected} <= tools.keys()
    assert split_ops_keys({"generation_plan"}) == (set(), {"generation_plan"}, {"generation_plan"})
    with pytest.raises(ValidationError):
        tools["generation_plan"].input_model.model_validate({"project_id": "arc", "prompt": "private"})


@pytest.mark.asyncio
async def test_scoped_retry_and_cursor(monkeypatch):
    project, job = str(uuid4()), str(uuid4())
    monkeypatch.setattr(workflows, "resolve_board_scope", AsyncMock(return_value=("org", project)))
    request = AsyncMock(return_value={"next": "50"})
    monkeypatch.setattr(workflows.arc_todo_client, "request", request)
    args = dict(project_id="arc", arc_todo_token="private", jobId=job)
    tool = tools["generation_status"]
    await tool.handler(tool.input_model(**args, cursor="25"))
    request.assert_awaited_once_with("POST", f"/projects/{project}/generation/status",
                                     json_body={"jobId": job, "cursor": "25"})
    tool = tools["generation_cancel"]
    for _ in range(2):
        await tool.handler(tool.input_model(**args, requestId="retry"))
    assert request.await_args_list[-1] == request.await_args_list[-2]
    assert request.await_args.kwargs["json_body"] == {"jobId": job, "requestId": "retry"}
