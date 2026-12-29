"""Exercise registered MCP handlers with simulated HTTP replies, never a live board."""
from json import loads
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.mcp_server import MCP_TOOL_REGISTRY
from app.tools import workflows

tools = {t.key: t for t in MCP_TOOL_REGISTRY if t.group == "generation"}


@pytest.fixture
def client(monkeypatch):
    project = str(uuid4())
    monkeypatch.setattr(workflows, "resolve_board_scope", AsyncMock(return_value=("org", project)))
    request = AsyncMock()
    monkeypatch.setattr(workflows.arc_todo_client, "request", request)

    async def call(name, path, reply, **body):
        tool = tools[name]
        args = tool.input_model(project_id="demo", arc_todo_token="private", **body)
        request.side_effect = [reply]
        try:
            return loads(await tool.handler(args))
        finally:
            request.assert_awaited_once_with("POST", f"/projects/{project}/{path}", json_body=body)
            request.reset_mock()

    return call


@pytest.mark.asyncio
async def test_lost_completion_then_reconnect(client):
    job, lease = str(uuid4()), str(uuid4())
    source, output = f"source:{uuid4()}", f"asset:{uuid4()}"
    sources = await client("generation_sources", "generation/sources", {"items": [{"ref": source}]},
                           scope={"kind": "saved", "target": "web"})
    graph = dict(product="board", sourceRefs=[sources["items"][0]["ref"]],
                 options={"modelPolicy": "normal"},
                 scope={"units": [{"unitId": "diagram", "outputContract": "image"}]})
    preview = await client("generation_plan", "generation/plan", {"planDigest": "a" * 64}, **graph)
    started = await client("generation_start", "generation/start", {"jobId": job},
                           **graph, **preview, requestId="start")
    status = await client("generation_status", "generation/status", {"readyIds": ["diagram"]}, **started)
    unit = dict(**started, unitId=status["readyIds"][0])
    claimed = await client("generation_claim", "generation/claim", {"unitRevision": 2, "lease": lease},
                           **unit, workerId="author", requestId="claim")
    completion = dict(**unit, lease=claimed["lease"], expectedRevision=claimed["unitRevision"],
                      state="succeeded", resultRefs=[output], requestId="save")
    with pytest.raises(TimeoutError):
        await client("generation_checkpoint", "generation/checkpoint", TimeoutError(), **completion)
    recovered = await client("generation_status", "generation/status",
                             {"remaining": 0, "units": [{"resultRefs": [output]}]},
                             jobId=job, fields=["resultRefs"])
    assert recovered["remaining"] == 0
    ref = recovered["units"][0]["resultRefs"][0]
    await client("generation_asset", "generation/asset", {"ref": ref},
                 jobId=job, operation="inspect", ref=ref)


@pytest.mark.asyncio
async def test_cancel_conflict_and_revocation(client):
    job = str(uuid4())
    stopped = await client("generation_cancel", "generation/cancel", {"revision": 9},
                           jobId=job, requestId="stop")
    with pytest.raises(workflows.ArcTodoApiError, match="Refresh the revision"):
        await client("generation_resume", "generation/resume", workflows.ArcTodoApiError("stale", 409),
                     jobId=job, expectedRevision=stopped["revision"], requestId="resume")
    with pytest.raises(workflows.ArcTodoApiError, match="Check project access"):
        await client("generation_status", "generation/status", workflows.ArcTodoApiError("denied", 403),
                     jobId=job)


@pytest.mark.asyncio
async def test_read_only_inventory_and_worker_limits(client):
    await client("documentation_plan", "documentation/plan", {}, product="board",
                 audiences=["user", "developer"], locales=["en"])
    await client("tutorial_list", "generation/tutorials/list", {}, product="board", locale="en")
    await client("design_audit_findings", "generation/design-audit/findings", {}, auditId=str(uuid4()))
    for name, args in [
        ("design_audit_findings", dict(auditId=uuid4(), create_tasks=True)),
        ("generation_status", dict(jobId=uuid4(), fields=["privateCaptures"])),
        ("generation_checkpoint", dict(jobId=uuid4(), unitId="lesson", expectedRevision=2,
                                       lease=uuid4(), state="succeeded", requestId="large",
                                       resultRefs=["asset:" + "x" * 65536])),
    ]:
        with pytest.raises(ValidationError):
            tools[name].input_model(project_id="demo", **args)
