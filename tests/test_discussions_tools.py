import json

import pytest
import respx
from httpx import Response
from pydantic import ValidationError

from app.arc_todo_client import ArcTodoApiError, arc_todo_client
from app.mcp_server import build_mcp_server  # noqa: F401  registers every tool
from app.tool_registry import MCP_TOOL_REGISTRY
from app.tools.discussions import (
    GetDiscussionInput,
    SaveDiscussionInput,
    get_discussion,
    save_discussion,
)

ORG = "57df4a79-d87d-40e1-9fb0-2da29d8ebecf"
PROJECT = "d576e04d-f683-4b88-a374-0aab28a4be10"
PAGE = "cd9cd86c-4863-40b4-92fe-695fda34295e"
GOAL = "790948dc-9001-4f35-97fa-a97f0f84d518"
URL = f"http://api.test/organizations/{ORG}/projects/{PROJECT}/discussions"
IDS = {"organization_id": ORG, "project_id": PROJECT}
BLOCKS = [{"id": "want", "kind": "text", "text": "Repeat posts."}]
LINK = f"/discuss/{PAGE}?org={ORG}&project={PROJECT}"


def _point_client():
    arc_todo_client._base_url = "http://api.test"


def test_registers_both_tools():
    keys = {t.key for t in MCP_TOOL_REGISTRY}
    assert {"save_discussion", "get_discussion"} <= keys


def test_changing_a_page_needs_its_revision():
    with pytest.raises(ValidationError, match="base_revision"):
        SaveDiscussionInput(**IDS, title="Plan", blocks=BLOCKS, discussion_id=PAGE)


def test_id_cannot_leave_the_route():
    with pytest.raises(ValidationError):
        GetDiscussionInput(discussion_id="../users")


@pytest.mark.asyncio
@respx.mock
async def test_new_page_resolves_goal_ids_and_returns_the_link(caller_auth):
    _point_client()
    respx.get("http://api.test/tasks/resolve").mock(return_value=Response(200, json={
        "id": GOAL, "organizationId": ORG, "projectId": PROJECT,
    }))
    route = respx.post(URL).mock(return_value=Response(201, json={"id": PAGE, "revision": 1}))
    out = await save_discussion(SaveDiscussionInput(
        **IDS, title="Plan", blocks=BLOCKS, goal_ids=["arc-1325"], idea_ids=[GOAL], system="Calendar",
    ))
    assert json.loads(out) == {"id": PAGE, "url": LINK, "revision": 1}
    assert json.loads(route.calls.last.request.content) == {
        "title": "Plan", "blocks": BLOCKS, "goal_ids": [GOAL], "idea_ids": [GOAL], "system": "Calendar",
    }


def test_a_page_is_changed_or_followed_not_both():
    with pytest.raises(ValidationError, match="follows"):
        SaveDiscussionInput(
            **IDS, title="Plan", blocks=BLOCKS, discussion_id=PAGE, base_revision=1, follows=PAGE,
        )


@pytest.mark.asyncio
@respx.mock
async def test_next_page_names_the_one_before(caller_auth):
    _point_client()
    route = respx.post(URL).mock(return_value=Response(201, json={"id": PAGE, "revision": 1}))
    await save_discussion(SaveDiscussionInput(**IDS, title="Details", blocks=BLOCKS, follows=GOAL))
    assert json.loads(route.calls.last.request.content) == {
        "title": "Details", "blocks": BLOCKS, "follows": GOAL,
    }


@pytest.mark.asyncio
@respx.mock
async def test_change_sends_base_revision_and_reports_a_conflict(caller_auth):
    _point_client()
    route = respx.put(f"{URL}/{PAGE}").mock(return_value=Response(409, json={
        "code": "ERR-ARC-DISC-02", "message": "Now at revision 3.",
    }))
    with pytest.raises(ArcTodoApiError, match="ERR-ARC-DISC-02"):
        await save_discussion(SaveDiscussionInput(
            **IDS, title="Plan", blocks=BLOCKS, discussion_id=PAGE, base_revision=2,
        ))
    assert json.loads(route.calls.last.request.content) == {
        "title": "Plan", "blocks": BLOCKS, "base_revision": 2,
    }


@pytest.mark.asyncio
@respx.mock
async def test_read_gives_words_and_blocks_only_on_request(caller_auth):
    _point_client()
    summary = {
        "answers": [{"block_id": "a", "question": "Missed?", "answer": "Send it"}],
        "open": [],
        "stale": [],
    }
    respx.get(f"http://api.test/discussions/{PAGE}").mock(return_value=Response(200, json={
        "id": PAGE, "organization_id": ORG, "project_id": PROJECT, "title": "Plan",
        "revision": 2, "state": "answered", "task_ids": [GOAL], "blocks": BLOCKS,
        "answers": {}, "summary": summary, "pages": [{"id": PAGE, "title": "Plan", "state": "answered"}],
    }))
    out = json.loads(await get_discussion(GetDiscussionInput(discussion_id=PAGE)))
    assert out == {
        "id": PAGE, "url": LINK, "title": "Plan", "revision": 2, "state": "answered",
        "goal_ids": [GOAL], **summary,
    }
    full = json.loads(await get_discussion(GetDiscussionInput(discussion_id=PAGE, include="blocks")))
    assert full["blocks"] == BLOCKS


@pytest.mark.asyncio
@respx.mock
async def test_follow_up_several_and_amount_pass_unchanged(caller_auth):
    _point_client()
    options = [{"id": "send", "label": "Send"}, {"id": "skip", "label": "Skip"}]
    blocks = [
        {"id": "missed", "kind": "choice", "question": "Missed?", "options": options},
        {"id": "late", "kind": "several", "question": "How late?", "options": options,
         "when": {"missed": ["send"]}},
        {"id": "posts", "kind": "amount", "question": "Posts?", "min": 0, "max": 100, "step": 1,
         "results": [{"id": "cost", "label": "Cost", "per": 2, "unit": "R$"}]},
    ]
    route = respx.post(URL).mock(return_value=Response(201, json={"id": PAGE, "revision": 1}))
    await save_discussion(SaveDiscussionInput(**IDS, title="Plan", blocks=blocks))
    assert json.loads(route.calls.last.request.content)["blocks"] == blocks

    summary = {"answers": [
        {"block_id": "late", "question": "How late?", "answer": "Send",
         "picked": [{"option_id": "send", "label": "Send", "recommended": False}],
         "not_chosen": ["Skip"]},
        {"block_id": "posts", "question": "Posts?", "answer": "30", "amount": 30,
         "results": ["Cost: 60 R$"]},
    ]}
    respx.get(f"http://api.test/discussions/{PAGE}").mock(return_value=Response(200, json={
        "id": PAGE, "organization_id": ORG, "project_id": PROJECT, "title": "Plan",
        "revision": 1, "state": "answered", "task_ids": [], "summary": summary,
    }))
    out = json.loads(await get_discussion(GetDiscussionInput(discussion_id=PAGE)))
    assert out["answers"] == summary["answers"]
