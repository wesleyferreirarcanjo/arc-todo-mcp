from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.mcp_server import MCP_TOOL_REGISTRY, split_ops_keys
from app.tools import workflows


@pytest.mark.asyncio
async def test_documentation(monkeypatch):
    tools = {t.key: t for t in MCP_TOOL_REGISTRY if t.key.startswith("documentation_")}
    assert set(tools) == {"documentation_" + name for name in ("plan", "get", "generate", "review", "export")}
    assert split_ops_keys(set(tools))[0] == set()
    project = str(uuid4())
    monkeypatch.setattr(workflows, "resolve_board_scope", AsyncMock(return_value=("org", project)))
    request = AsyncMock(return_value={"revision": 2})
    monkeypatch.setattr(workflows.arc_todo_client, "request", request)
    args = dict(project_id="arc", arc_todo_token="private", editionId="web", requestId="retry", revision=1)
    review = tools["documentation_review"]
    await review.handler(review.input_model(**args, decision="approve"))
    request.assert_awaited_once_with("POST", f"/projects/{project}/documentation/review",
                                     json_body={"editionId": "web", "revision": 1, "decision": "approve", "requestId": "retry"})
    with pytest.raises(ValidationError):
        review.input_model(**args, decision="publish")
    with pytest.raises(ValidationError):
        tools["documentation_export"].input_model(**args, audiences=["user"], locale="pt-BR", public=True)
