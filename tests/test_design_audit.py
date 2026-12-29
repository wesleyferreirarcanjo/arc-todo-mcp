from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.mcp_server import MCP_TOOL_REGISTRY, split_ops_keys
from app.tools import workflows

tools = {t.key: t for t in MCP_TOOL_REGISTRY if t.key.startswith("design_audit_")}


def test_audit_contract():
    expected = {"design_audit_" + op for op in ("start", "findings", "observe", "evidence")}
    assert expected <= tools.keys()
    assert split_ops_keys(expected) == (set(), expected, expected)
    with pytest.raises(ValidationError):
        tools["design_audit_observe"].input_model(project_id="arc", jobId=uuid4(), unitId="u",
            lease=uuid4(), observations=[], requestId="r", fix=True)


@pytest.mark.asyncio
async def test_private_evidence(monkeypatch):
    project, audit, finding = uuid4(), uuid4(), uuid4()
    monkeypatch.setattr(workflows, "resolve_board_scope", AsyncMock(return_value=("org", str(project))))
    download = AsyncMock(return_value=(b"sample", "image/png", "image"))
    monkeypatch.setattr(workflows.arc_todo_client, "download", download)
    tool = tools["design_audit_evidence"]
    args = dict(project_id="arc", auditId=audit, findingId=str(finding), view="crop")
    image = await tool.handler(tool.input_model(**args))
    assert image[0].type == "image" and image[0].mimeType == "image/png"
    download.assert_awaited_once_with(f"/projects/{project}/generation/design-audit/evidence/{audit}/{finding}/crop")
    with pytest.raises(ValidationError):
        tool.input_model(**{**args, "findingId": "../../other"})
