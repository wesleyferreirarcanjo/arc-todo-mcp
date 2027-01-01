import json
import os
from uuid import uuid4

import pytest
import respx
from pydantic import ValidationError

from app.arc_todo_client import ArcTodoApiError, arc_todo_client
from app.caller_auth import caller_token_scope
from app.mcp_server import MCP_TOOL_REGISTRY

pytestmark = pytest.mark.asyncio
project = str(uuid4())
run = str(uuid4())
base = f"http://api.test/projects/{project}"
verification = os.getenv("ARC_QA_VERIFICATION") == "on"
tools = {t.key: t for t in MCP_TOOL_REGISTRY}


@pytest.fixture(autouse=True)
def api_url(monkeypatch):
    monkeypatch.setattr(arc_todo_client, "_base_url", "http://api.test")


async def call(name, **args):
    tool = tools["workflow_" + name]
    return await tool.handler(tool.input_model(project_id=project, **args))


async def test_verification_registry():
    names = {"workflow_verification_capabilities", "workflow_tests", "workflow_export_preview"}
    assert names.intersection(tools) == (names if verification else set())
    if verification:
        assert all(not tools[name].default_enabled for name in names)


@pytest.mark.skipif(not verification, reason="isolated verification only")
@respx.mock
async def test_verification_capabilities():
    fields = dict(mode="classic", canTransition=False, legacyFallback=True, epoch=0, version=None)
    route = respx.get(f"{base}/qa-runs/verification/{run}").respond(json={**fields, "private": "hidden"})
    with caller_token_scope("caller"):
        assert json.loads(await call("verification_capabilities", task_id=run)) == fields
        with pytest.raises(ValidationError):
            await call("verification_capabilities", task_id=run, mode="automated")
    assert route.call_count == 1
    assert route.calls[0].request.headers["Authorization"] == "Bearer caller"


@pytest.mark.skipif(not verification, reason="isolated verification only")
@respx.mock
async def test_pinned_tests_and_read_only_preview():
    commit = "a" * 40
    route = respx.get(base + "/workflows/tests", params={"commit": commit}).respond(
        json=[{"journeyId": "cart", "intent": "Checkout", "internal": "hidden"}])
    preview = respx.get(f"{base}/workflows/{run}/revisions/1/export-preview").respond(
        json={"draft": {"journey": "Checkout"}, "internal": "hidden"})
    with caller_token_scope("caller"):
        with pytest.raises(ValidationError):
            await call("tests", commit="HEAD")
        assert json.loads(await call("tests", commit=commit)) == [{"journeyId": "cart", "intent": "Checkout"}]
        assert json.loads(await call("export_preview", id=run, revision=1)) == {"draft": {"journey": "Checkout"}}
    assert route.call_count == preview.call_count == 1
    assert route.calls[0].request.headers["Authorization"] == "Bearer caller"


@respx.mock
async def test_checkout_search():
    summary = {"workflowId": run, "name": "Forma Guest checkout"}
    route = respx.get(base + "/workflows").respond(json={
        "summaries": [{**summary, "graph": {}, "image": "secret"}], "nextCursor": "next"
    })
    with caller_token_scope(None), pytest.raises(ArcTodoApiError):
        await call("list")
    assert not route.called
    with caller_token_scope("caller"):
        result = await call("list", query="Forma")
    assert json.loads(result) == {"summaries": [summary], "nextCursor": "next"}
    assert route.calls[0].request.headers["Authorization"] == "Bearer caller"


@respx.mock
async def test_explicit_selection_and_replay():
    route = respx.post(base + "/qa-runs").respond(json={"runIds": [run]})
    args = dict(environment="sandbox", requestId="retry",
                options=dict(personas=["guest"], mode="assisted", strategy="adaptive"))
    with caller_token_scope("caller"):
        for extra in [{}, {"selection": []}, {"selection": "all", "userId": run}]:
            with pytest.raises(ValidationError):
                await call("start", **args, **extra)
        for _ in range(2):
            await call("start", selection="all", **args)
    assert route.calls[0].request.content == route.calls[1].request.content
    assert json.loads(route.calls[0].request.content) == {
        "environmentRef": "sandbox", "requestId": "retry", "revisionRefs": "all", **args["options"]
    }


@respx.mock
async def test_foreign_run_and_stale_decision():
    respx.get(f"{base}/qa-runs/{run}/snapshot").respond(403)
    route = respx.post(f"{base}/qa-runs/decisions/{run}/answer").respond(json={"status":"stale"})
    with caller_token_scope("caller"):
        with pytest.raises(ArcTodoApiError, match="access"):
            await call("inspect", runId=run)
        result = await call("answer", id=run, seq=3, answer="retry")
    assert json.loads(result)["status"] == "stale"
    assert json.loads(route.calls[0].request.content) == {"seq":3, "response":{"action":"retry"}}


@respx.mock
async def test_masked_frame_only_on_demand():
    ref = str(uuid4())
    respx.get(f"{base}/qa-runs/{run}/snapshot").respond(json={
        "events": [{"seq": 1, "after": ref, "status": "passed"}],
        "lastSeq": 1, "state": {"sourceBinding": "private"}
    })
    frame = respx.get(f"{base}/qa-runs/{run}/artifacts/{ref}").respond(
        content=b"\x89PNG\r\n\x1a\n", headers={"Content-Type": "image/png"}
    )
    with caller_token_scope("caller"):
        default = await call("inspect", runId=run)
        assert ref not in default and "private" not in default
        detail = await call("inspect", runId=run, seq=1, fields=["after"])
        assert json.loads(detail)["event"]["after"] == ref and not frame.called
        with pytest.raises(ValidationError):
            await call("evidence", runId=run, ref="../run.json")
        assert (await call("evidence", runId=run, ref=ref))[0].mimeType == "image/png"


@respx.mock
async def test_revision_and_export():
    path = f"{base}/workflows/{run}/revisions"
    row = {"revision": 1, "workflowId": run, "draft": {"journey": "Checkout", "steps": []}}
    respx.get(path + "/1").respond(json=row)
    respx.post(path).respond(409)
    respx.get(f"{base}/qa-runs/{run}/export/{run}").respond(text="spec")
    with caller_token_scope("caller"):
        data = await call("get", id=run, revision=1, fields=["journey"])
        assert json.loads(data)["draft"] == {"journey": "Checkout"}
        with pytest.raises(ArcTodoApiError, match="Refresh"):
            await call("save", id=run, baseRevision=0, draft=row["draft"])
        assert await call("export", runId=run, branchId=run) == "spec"


@respx.mock
async def test_deleted_reference_preserves_null():
    route = respx.post(base + "/workflows/impact").respond(json={})
    with caller_token_scope("caller"):
        await call("impact_save", requestId="change", sourceRevision="abc",
                   repository="web", environmentRef="sandbox", stage="development",
                   changedRefs=[{"ref": "zip", "fingerprint": None}], arc_todo_token="private")
    body = json.loads(route.calls[0].request.content)
    assert body["changedRefs"] == [{"ref": "zip", "fingerprint": None}]
    assert "arc_todo_token" not in body


@respx.mock
async def test_coverage_reads_apps_then_open_flows():
    def flow(state):
        return {"caseId": state, "label": state, "state": state, "workflows": []}

    data = {"mapId": "todo", "total": 3, "covered": 1, "skipped": 1, "modules": [
        {"id": "board", "total": 3, "covered": 1, "skipped": 1, "features": [
            {"id": "create", "flows": [flow(s) for s in ("passed", "failed", "missing", "skipped")]},
            {"id": "move", "flows": [flow("passed")]}]}], "unlinked": [], "stale": []}
    route = respx.get(base + "/workflows/coverage").respond(json=data)
    with caller_token_scope("caller"):
        assert json.loads(await call("coverage")) == data
        assert not route.calls[0].request.url.query
        short = json.loads(await call("coverage", map_id="todo"))
        assert dict(route.calls[1].request.url.params) == {"mapId": "todo"}
        assert json.loads(await call("coverage", map_id="todo", all=True)) == data
    board = short["modules"][0]
    assert (board["total"], board["covered"], board["skipped"]) == (3, 1, 1)
    assert [(f["id"], [x["state"] for x in f["flows"]]) for f in board["features"]] == [("create", ["failed", "missing"])]


@respx.mock
async def test_coverage_save_links_or_skips_but_never_both():
    flows = respx.put(f"{base}/workflows/{run}/flows").respond(json={})
    skips = respx.put(base + "/workflows/flow-skips").respond(json={})
    flow = {"featureId": "create", "caseId": "ok"}
    with caller_token_scope("caller"):
        await call("coverage_save", map_id="todo", id=run, flows=[flow, {"featureId": "move"}])
        await call("coverage_save", map_id="todo", id=run, flows=[])
        await call("coverage_save", map_id="todo", skip={**flow, "reason": "Internal rule"})
        await call("coverage_save", map_id="todo", skip={**flow, "reason": None})
        for bad in [{}, {"id": run}, {"flows": [flow]}, {"skip": flow},
                    {"id": run, "flows": [flow], "skip": {**flow, "reason": "x"}},
                    {"id": run, "skip": {**flow, "reason": "x"}}, {"flows": [], "skip": {**flow, "reason": "x"}}]:
            with pytest.raises(ValidationError):
                await call("coverage_save", map_id="todo", **bad)
    sent = [json.loads(c.request.content) for c in [*flows.calls, *skips.calls]]
    assert sent == [
        {"mapId": "todo", "flows": [flow, {"featureId": "move", "caseId": ""}]},
        {"mapId": "todo", "flows": []},
        {"mapId": "todo", **flow, "reason": "Internal rule"},
        {"mapId": "todo", **flow, "reason": None},
    ]
