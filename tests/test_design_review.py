from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.mcp_server import MCP_TOOL_REGISTRY, split_ops_keys
from app.task_include import project_task


def test_review_contract():
    tools = {t.key: t for t in MCP_TOOL_REGISTRY}
    keys = {"design_audit_create_tasks", "design_audit_review"}
    assert split_ops_keys(keys) == (set(), keys, keys)
    marker = dict(reviewOnly=True, findingId=str(uuid4()), auditId=str(uuid4()), revision=1,
                  evidenceRefs={"crop": "asset:x"}, occurrences=[])
    assert project_task(marker, "plan") == marker
    review = tools["design_audit_review"].input_model
    args = dict(project_id="arc", findingId=marker["findingId"], expectedRevision=1, requestId="r")
    with pytest.raises(ValidationError):
        review(**args, decision="fix")
    with pytest.raises(ValidationError):
        review(**args, decision="approve_correction", scope="component", actor="admin")
    assert review(**args, decision="ignore_occurrence", scope="occurrence").payload()["scope"] == "occurrence"
