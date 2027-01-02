import json

import pytest
import respx
from httpx import Response

from app.agent_runs import caller_scope
from app.arc_todo_client import arc_todo_client
from app.board_scope import reset_last_board
from app.mcp_server import ON_DEMAND_KEYS
from app.tool_registry import (
    MCP_TOOL_REGISTRY,
    AskPersonInput,
    GetGoalInput,
    ImportGoalsInput,
    ListGoalsInput,
    ReportJobInput,
    SaveGoalsInput,
    SaveSystemsInput,
    SortBacklogInput,
    StartGoalsInput,
    TakeJobInput,
)
from app.tools.goals import (
    ask_person,
    get_goal,
    import_goals,
    list_goals,
    report_job,
    save_goals,
    save_systems,
    sort_backlog,
    start_goals,
    take_job,
)

ORG = "57df4a79-d87d-40e1-9fb0-2da29d8ebecf"
PROJECT = "d576e04d-f683-4b88-a374-0aab28a4be10"
GOAL = "22222222-2222-2222-2222-222222222222"
OTHER = "33333333-3333-3333-3333-333333333333"
WEB = "44444444-4444-4444-4444-444444444444"
LOGIN = "55555555-5555-5555-5555-555555555555"
BASE = f"http://api.test/organizations/{ORG}/projects/{PROJECT}"
SYSTEMS = [
    {"id": WEB, "name": "Web", "parentId": None},
    {"id": LOGIN, "name": "Login", "parentId": WEB},
]


@pytest.fixture(autouse=True)
def api(monkeypatch, caller_auth):
    monkeypatch.setattr(arc_todo_client, "_base_url", "http://api.test")
    reset_last_board()
    with respx.mock(assert_all_called=False) as mock:
        mock.get("http://api.test/scope/resolve").mock(
            return_value=Response(
                200,
                json={"status": "resolved", "organization": {"id": ORG}, "project": {"id": PROJECT}},
            )
        )
        for number, goal_id in (("#arc-12", GOAL), ("#arc-13", OTHER)):
            mock.get("http://api.test/tasks/resolve", params={"identifier": number}).mock(
                return_value=Response(
                    200, json={"id": goal_id, "organizationId": ORG, "projectId": PROJECT}
                )
            )
        mock.get(f"{BASE}/systems").mock(return_value=Response(200, json=SYSTEMS))
        yield mock


def _sent(route, call=0):
    return json.loads(route.calls[call].request.content)


@pytest.mark.asyncio
async def test_list_goals_filters_and_answers_short_rows(api):
    route = api.get("http://api.test/goals").mock(
        return_value=Response(
            200,
            json={
                "items": [
                    {
                        "id": GOAL, "displayId": "#arc-12", "title": "Sign in", "projectId": PROJECT,
                        "stage": "ready", "place": "next", "size": None, "systemId": WEB,
                        "need": None, "waitsFor": ["#arc-13"], "jobs": {"done": 0, "total": 1},
                    }
                ],
                "next": "abc",
            },
        )
    )

    result = await list_goals(ListGoalsInput(project="arc", stage="ready", system="web"))

    assert dict(route.calls[0].request.url.params) == {
        "projectId": PROJECT, "stage": "ready", "systemId": WEB, "limit": "50",
    }
    assert json.loads(result) == {
        "goals": [
            {
                "number": "#arc-12", "title": "Sign in", "stage": "ready", "place": "next",
                "system": "Web", "waitsFor": ["#arc-13"],
            }
        ],
        "more": True,
    }


@pytest.mark.asyncio
async def test_get_goal_reads_by_number_and_cuts_old_texts(api):
    api.get(f"{BASE}/goals/{GOAL}").mock(
        return_value=Response(
            200,
            json={
                "displayId": "#arc-12", "systemId": WEB, "featureId": LOGIN,
                "old": {"plan": "x" * 5000, "overview": "short", "hasComments": True},
                "jobs": [{"title": "Was a card", "card": {"plan": "y" * 900, "hasComments": True}}, {"title": "New"}],
            },
        )
    )

    goal = json.loads(await get_goal(GetGoalInput(goal_id="#arc-12")))

    assert (goal["system"], goal["feature"]) == ("Web", "Login")
    assert goal["old"]["plan"].startswith("x" * 4000 + "\n[cut:")
    assert 'get_task(include="full")' in goal["old"]["plan"]
    assert goal["old"]["overview"] == "short"
    assert goal["jobs"][0]["card"]["plan"].startswith("y" * 300 + "\n[cut:")
    assert goal["jobs"][0]["card"]["hasComments"] is True


@pytest.mark.asyncio
async def test_take_job_gives_the_texts_of_a_step_that_was_a_card(api):
    _goal_read(api)
    job = {**TAKEN["job"], "card": {"plan": "y" * 900, "overview": "z" * 5000}}
    api.post(f"{BASE}/goals/{GOAL}/take").mock(return_value=Response(200, json={**TAKEN, "job": job}))

    card = json.loads(await take_job(TakeJobInput(goal_id="#arc-12")))["job"]["card"]

    assert card["plan"] == "y" * 900
    assert card["overview"].startswith("z" * 4000 + "\n[cut:")


@pytest.mark.asyncio
async def test_save_goals_creates_and_changes_in_one_call(api):
    create = api.post(f"{BASE}/goals").mock(
        return_value=Response(201, json={"items": [{"displayId": "#arc-20", "title": "New one"}]})
    )
    change = api.patch(f"{BASE}/goals/{GOAL}").mock(
        return_value=Response(200, json={"displayId": "#arc-12", "title": "Sign in"})
    )

    result = await save_goals(
        SaveGoalsInput(
            project="arc",
            items=[
                {"title": "New one", "feature": "login", "after": ["#arc-13"], "lines": ["Works"]},
                {"id": "#arc-12", "stage": "running", "system": None},
            ],
        )
    )

    assert _sent(create) == {
        "items": [
            {
                "title": "New one", "systemId": WEB, "featureId": LOGIN,
                "after": [OTHER], "lines": ["Works"], "addedBy": "ai",
            }
        ]
    }
    assert _sent(change) == {"stage": "running", "systemId": None}
    assert json.loads(result) == [
        {"number": "#arc-20", "title": "New one"},
        {"number": "#arc-12", "title": "Sign in"},
    ]


@pytest.mark.asyncio
async def test_unknown_system_name_lists_the_names_and_saves_nothing(api):
    create = api.post(f"{BASE}/goals")
    change = api.patch(f"{BASE}/goals/{GOAL}")

    with pytest.raises(ValueError, match="No system named 'Phone'. Existing: Web"):
        await save_goals(
            SaveGoalsInput(
                project="arc",
                items=[{"id": "#arc-12", "title": "A"}, {"title": "B", "system": "Phone"}],
            )
        )

    assert not create.called and not change.called


@pytest.mark.asyncio
async def test_save_goals_change_sends_only_the_new_lines_and_jobs(api):
    """The API only adds lines and jobs, so the tool must not read or resend the old ones."""
    change = api.patch(f"{BASE}/goals/{GOAL}").mock(
        return_value=Response(200, json={"displayId": "#arc-12", "title": "Sign in"})
    )

    await save_goals(
        SaveGoalsInput(
            project="arc",
            items=[{"id": "#arc-12", "lines": ["Extra"], "jobs": [{"title": "Test it"}]}],
        )
    )

    assert _sent(change) == {"lines": ["Extra"], "jobs": [{"title": "Test it"}]}
    description = next(t.description for t in MCP_TOOL_REGISTRY if t.key == "save_goals")
    assert "lines and jobs only add, never remove or reset" in description


@pytest.mark.asyncio
async def test_save_goals_sends_agents_and_what_each_step_waits_for_and_touches(api):
    create = api.post(f"{BASE}/goals").mock(
        return_value=Response(201, json={"items": [{"displayId": "#arc-20", "title": "Module"}]})
    )
    change = api.patch(f"{BASE}/goals/{GOAL}").mock(
        return_value=Response(200, json={"displayId": "#arc-12", "title": "Sign in"})
    )
    # Titles, numbers and UUIDs of steps go as given: the API resolves them.
    jobs = [
        {"title": "API", "touches": ["api"]},
        {"title": "Web", "after": ["API", "#arc-13", OTHER], "touches": ["web"]},
    ]

    await save_goals(
        SaveGoalsInput(
            project="arc",
            items=[
                {"title": "Module", "agents": 2, "jobs": jobs},
                {"id": "#arc-12", "agents": None, "jobs": [{"title": "Web", "after": []}]},
            ],
        )
    )

    assert _sent(create)["items"][0] == {"title": "Module", "agents": 2, "jobs": jobs, "addedBy": "ai"}
    assert _sent(change) == {"agents": None, "jobs": [{"title": "Web", "after": []}]}
    assert not [c for c in api.calls if c.request.url.params.get("identifier") == "#arc-13"]


@pytest.mark.parametrize("agents", [0, 101])
def test_agents_is_from_1_to_100(agents):
    with pytest.raises(ValueError, match="agents"):
        SaveGoalsInput(project="arc", items=[{"title": "A", "agents": agents}])


@pytest.mark.asyncio
async def test_sort_backlog_suggests_a_group(api):
    route = api.post(f"{BASE}/goals/sort").mock(return_value=Response(201, json={"tips": 1}))
    tip = {"kind": "group", "ask": "One module?", "why": "Same part", "parts": ["News"]}

    await sort_backlog(
        SortBacklogInput(project="arc", items=[], tips=[{**tip, "goal_ids": ["#arc-12", "#arc-13"]}])
    )

    assert _sent(route)["tips"] == [{**tip, "goalIds": [GOAL, OTHER]}]


@pytest.mark.asyncio
async def test_get_goal_and_start_goals_pass_agents_models_and_waits_through(api):
    extra = {"agents": 3, "agentModels": {"codex": {"model": "gpt-6.3-astra", "effort": "medium"}}}
    jobs = [{"title": "Web", "waitsFor": ["#arc-14"], "touches": ["web"]}]
    _goal_read(api, **extra, jobs=jobs)
    api.post(f"{BASE}/goals/start").mock(
        return_value=Response(200, json={**extra, "goals": [{"number": "#arc-12", "jobs": jobs}]})
    )

    goal = json.loads(await get_goal(GetGoalInput(goal_id="#arc-12")))
    with caller_scope("s1", "Codex"):
        started = json.loads(await start_goals(StartGoalsInput(project="arc")))

    assert goal == {**extra, "jobs": jobs}
    assert started == {**extra, "goals": [{"number": "#arc-12", "jobs": jobs}]}


@pytest.mark.asyncio
async def test_take_job_says_which_steps_the_free_ones_wait_for(api):
    _goal_read(api, limits=[])
    api.post(f"{BASE}/goals/{GOAL}/take").mock(
        return_value=Response(200, json={"none": "step_waits", "for": ["#arc-14"]})
    )

    answer = json.loads(await take_job(TakeJobInput(goal_id="#arc-12")))

    assert answer["none"] == "step_waits" and answer["for"] == ["#arc-14"]
    assert "wait for the steps in `for`" in answer["why"] and "wait for them" in answer["why"]


def test_a_new_goal_needs_a_title():
    with pytest.raises(ValueError, match="needs a title"):
        SaveGoalsInput(project="arc", items=[{"stage": "ready"}])


@pytest.mark.asyncio
async def test_save_systems_changes_by_name_and_creates_the_rest(api):
    change = api.patch(f"{BASE}/systems/{WEB}").mock(return_value=Response(200, json={}))
    create = api.post(f"{BASE}/systems").mock(return_value=Response(201, json={"id": OTHER}))

    result = await save_systems(
        SaveSystemsInput(
            project="arc",
            systems=[{"name": "web", "about": "Site", "features": [{"name": "Search", "shared": True}]}],
        )
    )

    assert _sent(change) == {"name": "web", "about": "Site"}
    assert _sent(create) == {"name": "Search", "shared": True, "parentId": WEB}
    assert json.loads(result) == [
        {"id": WEB, "name": "web", "features": [{"id": OTHER, "name": "Search"}]}
    ]


JOB = "66666666-6666-6666-6666-666666666666"
RUN = "77777777-7777-7777-7777-777777777777"
TAKEN = {
    "run_id": RUN,
    "job": {"id": JOB, "title": "Build", "steps": ["Read", "Write", "Prove"], "stepAt": None},
    "lines": [{"id": "l1", "text": "Works", "done": False}],
    "rules": [{"text": "No passwords"}],
    "notes": [],
}


def _goal_read(api, **goal):
    api.get(f"{BASE}/goals/{GOAL}").mock(return_value=Response(200, json=goal))


@pytest.mark.asyncio
async def test_take_job_sends_the_mcp_caller_and_answers_the_work(api):
    _goal_read(api, limits=["Do not deploy"])
    route = api.post(f"{BASE}/goals/{GOAL}/take").mock(return_value=Response(200, json=TAKEN))

    with caller_scope("session-1", "claude-code"):
        answer = json.loads(await take_job(TakeJobInput(goal_id="#arc-12", agent_label="helper 1")))

    assert _sent(route) == {
        "mcp_session_id": "session-1", "agent_name": "claude-code", "agent_label": "helper 1",
    }
    assert answer == {**TAKEN, "limits": ["Do not deploy"]}


@pytest.mark.asyncio
@pytest.mark.parametrize("check", [False, True])
async def test_take_job_passes_the_signal_key_on_with_the_run_id(api, check):
    _goal_read(api, limits=[])
    taken = {**TAKEN, "check": check, "run_id": RUN, "signal": "signal-key"}
    api.post(f"{BASE}/goals/{GOAL}/take").mock(return_value=Response(200, json=taken))

    answer = json.loads(await take_job(TakeJobInput(goal_id="#arc-12", check=check)))

    assert (answer["run_id"], answer["signal"]) == (RUN, "signal-key")


@pytest.mark.asyncio
async def test_take_job_with_a_note_says_where_to_continue_and_keeps_three_notes(api):
    _goal_read(api, limits=[])
    notes = [{"id": str(n), "createdAt": f"2026-01-0{n}", "kind": "handoff"} for n in (4, 2, 1, 3)]
    api.post(f"{BASE}/goals/{GOAL}/take").mock(
        return_value=Response(200, json={**TAKEN, "job": {**TAKEN["job"], "stepAt": 1}, "notes": notes})
    )

    answer = json.loads(await take_job(TakeJobInput(goal_id="#arc-12")))

    assert answer["continue"].startswith("Continue from step 2.")
    assert [n["id"] for n in answer["notes"]] == ["2", "3", "4"]


@pytest.mark.asyncio
async def test_take_job_for_the_second_check_tells_what_to_report(api):
    _goal_read(api, limits=[])
    route = api.post(f"{BASE}/goals/{GOAL}/take").mock(
        return_value=Response(200, json={"check": True, "run_id": RUN, "lines": [], "rules": [], "notes": []})
    )

    answer = json.loads(await take_job(TakeJobInput(goal_id="#arc-12", check=True)))

    assert _sent(route)["check"] is True
    assert answer["job_id"] == GOAL and "report_job" in answer["do"]


@pytest.mark.asyncio
async def test_take_job_with_nothing_to_take_says_why_and_what_to_do(api):
    _goal_read(api, limits=[])
    api.post(f"{BASE}/goals/{GOAL}/take").mock(
        return_value=Response(200, json={"none": "all_held", "holder": "codex"})
    )

    answer = json.loads(await take_job(TakeJobInput(goal_id="#arc-12")))

    assert answer["none"] == "all_held" and answer["holder"] == "codex"
    assert "run_id" not in answer and "signal" not in answer
    assert "Take another goal, or stop." in answer["why"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "reason, next_step",
    [
        ("stopped", "Take another goal, or stop."),
        ("rule_held", "Take another goal, or wait."),
        ("not_ready", "Take another goal, or stop."),
        ("done", "Omit job_id"),
        ("needs_check", "check=true"),
        ("not_built", "without check"),
    ],
)
async def test_take_job_tells_the_next_step_for_each_api_reason(api, reason, next_step):
    _goal_read(api, limits=[])
    api.post(f"{BASE}/goals/{GOAL}/take").mock(return_value=Response(200, json={"none": reason}))

    answer = json.loads(await take_job(TakeJobInput(goal_id="#arc-12")))

    assert next_step in answer["why"]
    assert "There is nothing to take" not in answer["why"]


@pytest.mark.asyncio
async def test_report_job_sends_the_report(api):
    route = api.post(f"{BASE}/goals/{GOAL}/report").mock(return_value=Response(204))

    await report_job(
        ReportJobInput(
            goal_id="#arc-12", job_id=JOB, run_id=RUN, state="working", step="Write", step_at=1,
            proof={"line_id": "l1", "text": "Test passes"},
            note={"done": "Read", "next": "Write"},
        )
    )

    assert _sent(route) == {
        "job_id": JOB, "run_id": RUN, "state": "working", "step": "Write", "step_at": 1,
        "proof": {"line_id": "l1", "text": "Test passes"},
        "note": {"done": "Read", "next": "Write"},
    }


@pytest.mark.parametrize(
    "state,message",
    [("done", "Done needs a proof"), ("stuck", "Stuck needs a reason")],
)
def test_report_job_refuses_done_without_proof_and_stuck_without_reason(state, message):
    with pytest.raises(ValueError, match=message):
        ReportJobInput(goal_id="#arc-12", job_id=JOB, run_id=RUN, state=state)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("action", "extra", "path"),
    [
        ("preview", {}, "goals/import/preview"),
        ("run", {}, "goals/import"),
        ("undo", {"import_id": GOAL}, f"goals/import/{GOAL}/undo"),
    ],
)
async def test_import_goals_calls_the_route_of_the_action(api, action, extra, path):
    route = api.post(f"{BASE}/{path}").mock(return_value=Response(200, json={"cards": 3}))
    result = await import_goals(ImportGoalsInput(project="arc", action=action, **extra))
    assert route.called and json.loads(result) == {"cards": 3}


def test_import_goals_is_on_demand_and_undo_names_the_import():
    assert "import_goals" in ON_DEMAND_KEYS
    with pytest.raises(ValueError, match="import_id"):
        ImportGoalsInput(project="arc", action="undo")


@pytest.mark.asyncio
async def test_start_goals_takes_a_batch_by_its_id(api):
    batch = "66666666-6666-6666-6666-666666666666"
    route = api.post(f"http://api.test/goals/batches/{batch}/take").mock(
        return_value=Response(200, json={"batch_id": batch, "goals": [{"number": "#arc-12"}]})
    )
    with caller_scope("s1", "Claude Code"):
        out = json.loads(await start_goals(StartGoalsInput(batch_id=batch)))
    assert out["goals"] == [{"number": "#arc-12"}]
    assert _sent(route) == {"mcp_session_id": "s1", "agent_name": "Claude Code"}


@pytest.mark.asyncio
async def test_start_goals_says_why_a_batch_is_not_given_twice(api):
    batch = "66666666-6666-6666-6666-666666666666"
    route = api.post(f"http://api.test/goals/batches/{batch}/take").mock(
        return_value=Response(200, json={"none": "taken", "holder": "Codex (wes)", "goals": []})
    )
    with caller_scope("s1", "Claude Code"):
        out = json.loads(await start_goals(StartGoalsInput(batch_id=batch, project="arc")))
    assert out["holder"] == "Codex (wes)" and "take_job" in out["why"]
    assert _sent(route)["project_id"] == PROJECT


@pytest.mark.asyncio
async def test_start_goals_without_a_batch_sends_numbers_system_and_kind(api):
    route = api.post(f"{BASE}/goals/start").mock(return_value=Response(200, json={"none": "nothing_ready"}))
    with caller_scope("s1", "Codex"):
        out = json.loads(
            await start_goals(StartGoalsInput(project="arc", goal_ids=["#arc-12"], system="Login", kind="bug"))
        )
        await start_goals(StartGoalsInput())  # the last board
    assert out["why"] == "No goal is ready to start."
    assert _sent(route) == {
        "mcp_session_id": "s1", "agent_name": "Codex", "goal_ids": [GOAL], "system_id": LOGIN, "kind": "bug",
    }
    assert _sent(route, 1) == {"mcp_session_id": "s1", "agent_name": "Codex"}


@pytest.mark.asyncio
async def test_sort_backlog_sends_ids_and_only_suggests(api):
    route = api.post(f"{BASE}/goals/sort").mock(
        return_value=Response(201, json={"suggested": 1, "tips": 1})
    )

    await sort_backlog(
        SortBacklogInput(
            project="arc",
            items=[{"goal_id": "#arc-12", "feature": "login", "size": "small", "place": "next", "why": "Quick"}],
            tips=[{"kind": "same", "goal_ids": ["#arc-12", "#arc-13"], "ask": "Same?", "why": "Twins"}],
        )
    )

    assert _sent(route) == {
        "items": [
            {
                "goalId": GOAL, "systemId": WEB, "featureId": LOGIN,
                "size": "small", "place": "next", "why": "Quick",
            }
        ],
        "tips": [{"kind": "same", "goalIds": [GOAL, OTHER], "ask": "Same?", "why": "Twins"}],
    }
    assert [call.request.method for call in api.calls if call.request.method != "GET"] == ["POST"]


@pytest.mark.asyncio
async def test_ask_person_sends_the_question_as_an_agent(api):
    route = api.post(f"{BASE}/goals/{GOAL}/needs").mock(
        return_value=Response(201, json={"id": OTHER, "kind": "approve", "state": "open"})
    )
    body = {"ask": "Right?", "url": "https://test.local", "checked": [], "build": "b1"}

    with caller_scope("s1", "Claude"):
        result = await ask_person(AskPersonInput(goal_id="#arc-12", kind="approve", body=body))

    assert _sent(route) == {"kind": "approve", "body": body, "agent": "Claude"}
    assert route.calls[0].request.headers["x-arc-source"] == "mcp"
    assert json.loads(result)["state"] == "open"


@pytest.mark.asyncio
async def test_save_goals_passes_the_kind_through(api):
    create = api.post(f"{BASE}/goals").mock(return_value=Response(201, json={"items": []}))

    await save_goals(SaveGoalsInput(project="arc", items=[{"title": "New one", "kind": "rewrite"}]))

    assert _sent(create)["items"][0]["kind"] == "rewrite"


@pytest.mark.asyncio
async def test_list_goals_filters_by_kind_and_leaves_out_no_kind(api):
    base = {"title": "A", "projectId": PROJECT}
    route = api.get("http://api.test/goals").mock(
        return_value=Response(
            200,
            json={
                "items": [
                    {**base, "displayId": "#arc-12", "kind": "upkeep"},
                    {**base, "displayId": "#arc-13", "kind": "goal"},
                    {**base, "displayId": "#arc-14"},
                ]
            },
        )
    )

    rows = json.loads(await list_goals(ListGoalsInput(kind="design")))["goals"]

    assert route.calls[0].request.url.params["kind"] == "design"
    assert [row.get("kind") for row in rows] == ["upkeep", None, None]
    assert all("kind" not in row for row in rows[1:])


@pytest.mark.parametrize(
    "model,extra",
    [
        (ListGoalsInput, {"kind": "chore"}),
        (StartGoalsInput, {"kind": "chore"}),
        (SaveGoalsInput, {"project": "arc", "items": [{"title": "A", "kind": "chore"}]}),
    ],
)
def test_an_unknown_kind_is_refused(model, extra):
    with pytest.raises(ValueError, match="kind"):
        model(**extra)


@pytest.mark.asyncio
async def test_agreement_rules_learned_and_verdicts_are_sent_as_given(api):
    create = api.post(f"{BASE}/goals").mock(
        return_value=Response(201, json=[{"displayId": "#arc-12", "title": "T"}])
    )
    report = api.post(f"{BASE}/goals/{GOAL}/report").mock(return_value=Response(204))
    agreement = [{"text": "Names", "owner": "Api"}, {"text": "Order"}]
    await save_goals(SaveGoalsInput(project="arc", items=[
        {"title": "T", "jobs": [{"title": "Api", "rules": ["BR-A-1"]}], "agreement": agreement}
    ]))
    sent = _sent(create)["items"][0]
    assert sent["agreement"] == agreement and sent["jobs"][0]["rules"] == ["BR-A-1"]

    learned = [{"op": "change", "rule": "BR-A-1", "before": "a", "text": "b", "proof": "c"}]
    checked = [{"id": "n", "ok": False, "why": "no"}]
    await report_job(ReportJobInput(
        goal_id="#arc-12", job_id=JOB, run_id=RUN, state="working", learned=learned, checked=checked
    ))
    body = _sent(report)
    assert body["learned"] == learned and body["checked"] == checked
