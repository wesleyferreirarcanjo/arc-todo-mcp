import pytest
from mcp.types import CallToolRequest, CallToolRequestParams

import app.mcp_server as mcp_server
from app.agent_runs import MESSAGE_PREFIX, refs_from_arguments
from app.arc_todo_client import ArcTodoApiError, arc_todo_client
from app.mcp_server import build_mcp_server

TASK = {"id": "t9", "organizationId": "o1", "projectId": "p1", "title": "Card"}


def test_refs_from_arguments_keeps_named_refs():
    assert refs_from_arguments({"project": "arc", "task_id": "#arc-9"}) == {
        "project": "arc",
        "task_id": "#arc-9",
    }
    assert refs_from_arguments(
        {"organization_id": "o1", "project_id": "p1", "page_id": "pg", "task_ref": "#arc-2", "ops": []}
    ) == {"organization_id": "o1", "project": "p1", "task_id": "#arc-2", "page_id": "pg"}
    assert refs_from_arguments({"project": "  ", "task_id": 3}) == {}
    assert refs_from_arguments({"goal_id": "#arc-7"}) == {"task_id": "#arc-7"}


async def _call_get_task(monkeypatch, heartbeat_reply):
    sent = []

    async def fake_request(method, path, **kwargs):
        if path == "/agent-runs/heartbeat":
            sent.append(kwargs)
            if isinstance(heartbeat_reply, Exception):
                raise heartbeat_reply
            return heartbeat_reply
        return TASK

    monkeypatch.setattr(arc_todo_client, "request", fake_request)
    monkeypatch.setattr(mcp_server, "_caller_token_from_request", lambda *a, **k: "token-abc")
    server, _ = build_mcp_server({"get_task"})
    called = await server.request_handlers[CallToolRequest](
        CallToolRequest(
            method="tools/call",
            params=CallToolRequestParams(name="get_task", arguments={"task_id": "#arc-9"}),
        )
    )
    assert not called.root.isError, called.root.content
    return called.root.content, sent


@pytest.mark.asyncio
async def test_call_tool_appends_redirect(monkeypatch, caller_auth):
    content, sent = await _call_get_task(
        monkeypatch, {"run_id": "r1", "messages": [{"kind": "redirect", "text": "Use the blue token"}]}
    )
    assert len(content) == 2
    assert content[1].text == f"{MESSAGE_PREFIX} REDIRECT: Use the blue token"
    assert sent[0]["json_body"]["tool"] == "get_task"
    assert sent[0]["json_body"]["task_id"] == "#arc-9"
    assert sent[0]["json_body"]["agent_name"] == "Agent"
    assert sent[0]["extra_headers"] == {"X-Arc-Source": "mcp"}


@pytest.mark.asyncio
async def test_call_tool_formats_stop(monkeypatch, caller_auth):
    content, _ = await _call_get_task(
        monkeypatch, {"run_id": "r1", "messages": [{"kind": "stop", "text": "The user asked you to stop."}]}
    )
    assert content[-1].text == f"{MESSAGE_PREFIX} STOP: The user asked you to stop."


@pytest.mark.asyncio
async def test_call_tool_unchanged_when_heartbeat_fails(monkeypatch, caller_auth):
    content, sent = await _call_get_task(monkeypatch, ArcTodoApiError("down", 503))
    assert len(content) == 1 and len(sent) == 1


@pytest.mark.asyncio
async def test_report_job_carries_the_stop_message_and_the_goal(monkeypatch, caller_auth):
    sent = {}

    async def fake_request(method, path, **kwargs):
        if path == "/agent-runs/heartbeat":
            sent["heartbeat"] = kwargs["json_body"]
            return {"run_id": "r1", "messages": [{"kind": "stop", "text": "The user asked you to stop."}]}
        if path == "/tasks/resolve":
            return {"id": "g1", "organizationId": "o1", "projectId": "p1"}
        sent[path] = kwargs.get("json_body")
        return {}

    monkeypatch.setattr(arc_todo_client, "request", fake_request)
    monkeypatch.setattr(mcp_server, "_caller_token_from_request", lambda *a, **k: "token-abc")
    server, _ = build_mcp_server({"report_job"})
    arguments = {"goal_id": "#arc-9", "job_id": "#arc-10", "run_id": "r1", "state": "working"}
    called = await server.request_handlers[CallToolRequest](
        CallToolRequest(method="tools/call", params=CallToolRequestParams(name="report_job", arguments=arguments))
    )

    assert not called.root.isError, called.root.content
    assert called.root.content[-1].text == f"{MESSAGE_PREFIX} STOP: The user asked you to stop."
    assert sent["heartbeat"]["task_id"] == "#arc-9"
    assert "/organizations/o1/projects/p1/goals/g1/report" in sent


@pytest.mark.parametrize("agent", ["claude-code", "codex"])
@pytest.mark.asyncio
async def test_take_job_holds_under_the_name_of_the_calling_agent(monkeypatch, caller_auth, agent):
    taken = {}

    async def fake_request(method, path, **kwargs):
        if path.endswith("/take"):
            taken.update(kwargs["json_body"])
            return {"none": "waits"}
        if path == "/tasks/resolve":
            return {"id": "g1", "organizationId": "o1", "projectId": "p1"}
        return {}

    monkeypatch.setattr(arc_todo_client, "request", fake_request)
    monkeypatch.setattr(mcp_server, "_caller_token_from_request", lambda *a, **k: "token-abc")
    monkeypatch.setattr(mcp_server, "_agent_name", lambda server: agent)
    server, _ = build_mcp_server({"take_job"})
    called = await server.request_handlers[CallToolRequest](
        CallToolRequest(method="tools/call", params=CallToolRequestParams(name="take_job", arguments={"goal_id": "#arc-9"}))
    )

    assert not called.root.isError, called.root.content
    assert taken == {"mcp_session_id": f"agent:{agent}", "agent_name": agent}


@pytest.mark.asyncio
async def test_report_job_shows_the_messages_of_its_run_once(monkeypatch, caller_auth):
    stop = "The user asked you to stop. Finish no further steps and reply to the user."

    async def fake_request(method, path, **kwargs):
        if path == "/agent-runs/heartbeat":
            return {"run_id": "r1", "messages": [{"kind": "stop", "text": stop}]}
        if path == "/tasks/resolve":
            return {"id": "g1", "organizationId": "o1", "projectId": "p1"}
        redirect = {"id": "m1", "kind": "redirect", "body": "Use the blue token"}
        return {"run_id": "r1", "state": "working", "messages": [redirect, redirect, {"id": "m2", "kind": "stop"}]}

    monkeypatch.setattr(arc_todo_client, "request", fake_request)
    monkeypatch.setattr(mcp_server, "_caller_token_from_request", lambda *a, **k: "token-abc")
    server, _ = build_mcp_server({"report_job"})
    arguments = {"goal_id": "#arc-9", "job_id": "#arc-10", "run_id": "r1", "state": "working"}
    called = await server.request_handlers[CallToolRequest](
        CallToolRequest(method="tools/call", params=CallToolRequestParams(name="report_job", arguments=arguments))
    )

    assert not called.root.isError, called.root.content
    assert [c.text for c in called.root.content] == [
        '{"run_id":"r1","state":"working"}',
        f"{MESSAGE_PREFIX} REDIRECT: Use the blue token",
        f"{MESSAGE_PREFIX} STOP: {stop}",
    ]
