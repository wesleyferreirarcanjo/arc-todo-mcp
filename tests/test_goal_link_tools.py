import json

import pytest
import respx
from httpx import Response

from app.arc_todo_client import arc_todo_client
from app.tool_registry import CreateProjectDiagramInput, CreateProjectWireframeInput
from app.tools import handlers, tutorials, workflows

ORG = "57df4a79-d87d-40e1-9fb0-2da29d8ebecf"
PROJECT = "d576e04d-f683-4b88-a374-0aab28a4be10"
GOAL = "22222222-2222-2222-2222-222222222222"
MADE = "33333333-3333-3333-3333-333333333333"
API = "http://api.test"
SCOPE = f"{API}/organizations/{ORG}/projects/{PROJECT}"


@pytest.fixture
def api(monkeypatch, caller_auth):
    monkeypatch.setattr(arc_todo_client, "_base_url", API)
    with respx.mock(assert_all_called=False) as mock:
        mock.get(url__regex=r".*/tasks/resolve.*").mock(
            return_value=Response(200, json={"id": GOAL, "organizationId": ORG, "projectId": PROJECT})
        )
        mock.get(f"{API}/scope/resolve").mock(
            return_value=Response(200, json={"organizationId": ORG, "projectId": PROJECT})
        )
        yield mock


def body(route):
    return json.loads(route.calls.last.request.content)


@pytest.mark.asyncio
@pytest.mark.parametrize("kind,handler,model", [
    ("diagram", handlers.create_project_diagram, CreateProjectDiagramInput),
    ("wireframe", handlers.create_project_wireframe, CreateProjectWireframeInput),
])
async def test_saved_drawing_is_linked_to_its_goal(api, kind, handler, model):
    saved = api.post(f"{SCOPE}/{kind}s").mock(return_value=Response(201, json={"id": MADE}))
    link = api.post(f"{SCOPE}/goals/{GOAL}/links").mock(return_value=Response(201, json={"items": []}))
    input = model(organization_id=ORG, project_id=PROJECT, title="Plan", goal_id="arc-12")

    answer = json.loads(await handler(input))

    assert body(link) == {"kind": kind, "refId": MADE}
    assert "goal_id" not in body(saved) and "link_failed" not in answer


@pytest.mark.asyncio
async def test_a_failed_link_keeps_the_save_and_says_so(api):
    api.post(f"{SCOPE}/diagrams").mock(return_value=Response(201, json={"id": MADE}))
    api.post(f"{SCOPE}/goals/{GOAL}/links").mock(return_value=Response(400, json={"message": "Not here"}))
    input = CreateProjectDiagramInput(organization_id=ORG, project_id=PROJECT, title="Plan", goal_id="arc-12")

    answer = json.loads(await handlers.create_project_diagram(input))

    assert answer["id"] == MADE and "arc-12" in answer["link_failed"]


@pytest.mark.asyncio
async def test_workflow_save_and_start_carry_the_goal(api):
    base = f"{API}/projects/{PROJECT}"
    saved = api.post(f"{base}/workflows/{MADE}/revisions").mock(
        return_value=Response(201, json={"id": "r", "workflowId": MADE, "revision": 1})
    )
    link = api.post(f"{SCOPE}/goals/{GOAL}/links").mock(return_value=Response(201, json={"items": []}))
    await workflows.workflow_save(
        workflows.Save(project_id=PROJECT, id=MADE, baseRevision=0, draft={}, goal_id="arc-12")
    )
    assert body(link) == {"kind": "workflow", "refId": MADE}
    assert "goal_id" not in body(saved)

    start = api.post(f"{base}/qa-runs").mock(
        return_value=Response(201, json={"runIds": ["x"], "linkError": "That line is not part of this goal."})
    )
    answer = json.loads(await workflows.workflow_start(workflows.Start(
        project_id=PROJECT, selection=[MADE], environment="env", requestId="one",
        options={"personas": ["p"], "mode": "offline", "strategy": "strict"},
        goal_id="arc-12", line_id=GOAL,
    )))
    assert (body(start)["goalId"], body(start)["lineId"]) == (GOAL, GOAL)
    assert answer["runIds"] == ["x"] and "line is not part" in answer["link_failed"]


@pytest.mark.asyncio
async def test_a_lesson_video_is_linked_by_its_web_id(api):
    from app.tool_registry import MCP_TOOL_REGISTRY

    api.post(f"{API}/projects/{PROJECT}/generation/tutorials/generate").mock(
        return_value=Response(201, json={"tutorialId": MADE, "revision": 1})
    )
    link = api.post(f"{SCOPE}/goals/{GOAL}/links").mock(return_value=Response(201, json={"items": []}))
    scene = {"id": "s", "script": "Hi", "sourceRefs": ["source:1"], "visualRef": "asset:1", "startMs": 0, "endMs": 1000}
    input = tutorials.Generate(
        project_id=PROJECT, jobId=MADE, requestId="one", unitId="u", lease=MADE, baseRevision=0,
        lesson="intro", title="Intro", brand="Arc", locale="en", scenes=[scene], goal_id="arc-12",
    )

    await next(t for t in MCP_TOOL_REGISTRY if t.key == "tutorial_generate").handler(input)

    assert body(link) == {"kind": "video", "refId": f"tutorial-{MADE}"}
