import json

import pytest
import respx
from httpx import Response
from pydantic import ValidationError

from app.mcp_server import build_mcp_server  # noqa: F401  registers every tool
from app.arc_todo_client import arc_todo_client
from app.tool_registry import CreateDesignPageInput, CreateProjectWireframeInput
from app.tools.handlers import create_design_page, create_project_wireframe
from app.tools.ideas import (
    PERSON_ONLY,
    GetIdeaInput,
    ListIdeasInput,
    SaveIdeasInput,
    get_idea,
    list_ideas,
    save_ideas,
)

ORG = "57df4a79-d87d-40e1-9fb0-2da29d8ebecf"
PROJECT = "d576e04d-f683-4b88-a374-0aab28a4be10"
IDEA = "cd9cd86c-4863-40b4-92fe-695fda34295e"
OTHER = "790948dc-9001-4f35-97fa-a97f0f84d518"
API = "http://api.test"
BASE = f"{API}/organizations/{ORG}/projects/{PROJECT}/ideas"
SAVED = {"id": IDEA, "url": f"/ideas/{IDEA}", "revision": 3}
ROW = Response(200, json={"id": IDEA, "revision": 3})


@pytest.fixture
def api(caller_auth):
    arc_todo_client._base_url = API
    with respx.mock as router:
        router.get(f"{API}/scope/resolve").mock(return_value=Response(200, json={
            "status": "resolved", "organization": {"id": ORG}, "project": {"id": PROJECT},
        }))
        yield router


def _body(route):
    return json.loads(route.calls.last.request.content)


async def _save(*items):
    out = await save_ideas(SaveIdeasInput(project="arc", agent="Claude", items=list(items)))
    return json.loads(out)["items"]


@pytest.mark.asyncio
async def test_list_gives_short_ideas_and_the_refused(api):
    api.get(BASE).mock(return_value=Response(200, json={"items": [{
        "id": IDEA, "title": "Streaks", "summary": "", "counts": {"for": 1},
        "page": {"blocks": []}, "working_agent": "Codex", "comment_waits": True,
    }]}))
    refused = [{"title": "Badges", "reason": "Childish"}]
    api.get(f"{BASE}/refused").mock(return_value=Response(200, json={"items": refused}))
    assert json.loads(await list_ideas(ListIdeasInput(project="arc"))) == {
        "ideas": [{"id": IDEA, "url": f"/ideas/{IDEA}", "title": "Streaks", "counts": {"for": 1},
                   "comment_waits": True}],
        "refused": refused,
    }


@pytest.mark.asyncio
async def test_get_gives_answers_in_words_and_blocks_only_on_request(api):
    blocks = [{"id": "a", "kind": "choice"}]
    api.get(f"{API}/ideas/{IDEA}").mock(return_value=Response(200, json={
        "id": IDEA, "organization_id": ORG, "project_id": PROJECT, "project_name": "Arc",
        "title": "Streaks", "summary": "", "state": "open", "revision": 2, "counts": {},
        "working_agent": None, "points": {"for": ["Fun"], "against": [], "open": []},
        "findings": [{"id": "f", "text": "T", "source_label": None, "source_url": None, "guess": True}],
        "turns": [{"id": "t", "author_kind": "person", "author_name": "wes", "role": None,
                   "text": "Go", "created_at": "2027-01-01"}],
        "links": [], "originals": [], "combined_into_id": None, "goal": None,
        "page": {"id": OTHER, "revision": 1, "state": "open", "blocks": blocks, "answers": {},
                 "summary": {"answers": [], "open": [{"block_id": "a"}], "stale": []}},
    }))
    expected = {
        "id": IDEA, "url": f"/ideas/{IDEA}", "project_name": "Arc", "title": "Streaks",
        "state": "open", "revision": 2, "points": {"for": ["Fun"]},
        "findings": [{"id": "f", "text": "T", "guess": True}],
        "turns": [{"author_name": "wes", "text": "Go"}], "open": [{"block_id": "a"}],
    }
    assert json.loads(await get_idea(GetIdeaInput(idea_id=IDEA))) == expected
    full = json.loads(await get_idea(GetIdeaInput(idea_id=IDEA, include="blocks")))
    assert full == {**expected, "blocks": blocks}


def test_ids_cannot_leave_the_route():
    with pytest.raises(ValidationError):
        GetIdeaInput(idea_id="../users")


@pytest.mark.asyncio
async def test_create_sends_the_first_turn_as_an_agent(api):
    route = api.post(BASE).mock(return_value=ROW)
    assert await _save({"title": "Streaks", "turn": "Why", "role": "builds"}) == [SAVED]
    assert _body(route) == {"title": "Streaks", "text": "Why", "role": "builds", "agent": "Claude"}
    assert route.calls.last.request.headers["x-arc-source"] == "mcp"


@pytest.mark.asyncio
async def test_change_reads_the_revision_and_adds_the_turn(api):
    read = api.get(f"{BASE}/{IDEA}").mock(return_value=Response(200, json={"revision": 2}))
    patch = api.patch(f"{BASE}/{IDEA}").mock(return_value=ROW)
    turn = api.post(f"{BASE}/{IDEA}/turns").mock(return_value=ROW)
    assert await _save({"id": IDEA, "summary": "S", "turn": "No", "role": "doubts"}) == [SAVED]
    assert _body(patch) == {"summary": "S", "base_revision": 2, "agent": "Claude"}
    assert _body(turn) == {"text": "No", "role": "doubts", "agent": "Claude"}
    await _save({"id": IDEA, "base_revision": 1, "remove_findings": ["f"]})
    assert read.call_count == 1 and _body(patch)["base_revision"] == 1
    await _save({"id": IDEA, "turn": "Only talk"})
    assert read.call_count == 1 and patch.call_count == 2


@pytest.mark.asyncio
async def test_a_failed_item_keeps_the_others(api):
    api.post(BASE).mock(return_value=ROW)
    api.patch(f"{BASE}/{IDEA}").mock(return_value=ROW)
    api.post(f"{BASE}/{IDEA}/turns").mock(return_value=Response(409, json={
        "code": "IDEA_TALK_FULL", "message": "Full.",
    }))
    out = await _save(
        {"id": "../x", "turn": "t"},
        {"title": "Good"},
        {"id": IDEA, "base_revision": 2, "summary": "S", "turn": "t"},
        {"title": "B", "colour": "red"},
    )
    assert out[0] == {"item": 1, "id": "../x", "error": "id must be the UUID of an idea."}
    assert out[1] == SAVED
    assert out[2] == {**SAVED, "item": 3, "error":
                      "The idea was changed, but the turn was not added: IDEA_TALK_FULL: Full."}
    assert out[3] == {"item": 4, "title": "B", "error": "Unknown field: colour."}


@pytest.mark.asyncio
@pytest.mark.parametrize("field", ["goal", "make_goal", "goal_id", "delete", "deleted", "restore", "state"])
async def test_only_a_person_makes_goals_or_deletes(api, field):
    assert await _save({"id": IDEA, field: True}) == [{"item": 1, "id": IDEA, "error": PERSON_ONLY}]
    assert [call.request.url.path for call in api.calls] == ["/scope/resolve"]


@pytest.mark.asyncio
async def test_combine(api):
    route = api.post(f"{BASE}/combine").mock(return_value=ROW)
    assert await _save({"combine": [IDEA, OTHER], "title": "Both"}) == [SAVED]
    assert _body(route) == {"idea_ids": [IDEA, OTHER], "title": "Both", "agent": "Claude"}


@pytest.mark.asyncio
async def test_wireframes_and_design_pages_name_their_idea(api):
    ids = {"organization_id": ORG, "project_id": PROJECT}
    scope = f"{API}/organizations/{ORG}/projects/{PROJECT}"
    wireframe = api.post(f"{scope}/wireframes").mock(return_value=ROW)
    page = api.post(f"{scope}/design/pages").mock(return_value=ROW)
    await create_project_wireframe(CreateProjectWireframeInput(**ids, title="W", idea_id=IDEA))
    assert _body(wireframe) == {"title": "W", "idea_id": IDEA}
    await create_design_page(CreateDesignPageInput(**ids, name="P", idea_id=IDEA))
    assert _body(page) == {"name": "P", "idea_id": IDEA}
