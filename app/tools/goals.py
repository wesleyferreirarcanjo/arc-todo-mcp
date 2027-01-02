from __future__ import annotations

from typing import Any

from mcp.types import TextContent

from app.agent_runs import mcp_caller, report_messages
from app.arc_todo_client import arc_todo_client
from app.board_scope import last_board, remember_board, resolve_board_scope
from app.task_id_resolver import is_uuid, resolve_task_scope
from app.tool_registry import (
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
    register_tool,
)

OLD_TEXT_LIMIT = 4000
STEP_TEXT_LIMIT = 300
OLD_TEXT_NOTE = '\n[cut: get_task(include="full") has the rest]'


def _rows(data: Any) -> list[dict[str, Any]]:
    if isinstance(data, dict):
        return data.get("items") or []
    return data or []


def _cut(texts: dict[str, Any] | None, limit: int) -> None:
    for key, value in (texts or {}).items():
        if isinstance(value, str) and len(value) > limit:
            texts[key] = value[:limit] + OLD_TEXT_NOTE


def _project_path(org_id: str, project_id: str) -> str:
    return f"/organizations/{org_id}/projects/{project_id}"


async def _scope(project: str) -> tuple[str, str]:
    return await resolve_board_scope(arc_todo_client, project=project)


async def _goal_scope(goal_id: str, fallback: tuple[str, str] | None) -> tuple[str, str, str]:
    """(organization, project, goal UUID) for a number like #arc-12 or a UUID."""
    found = await resolve_task_scope(arc_todo_client, goal_id)
    org_id, project_id = found.get("organization_id"), found.get("project_id")
    if not org_id or not project_id:
        if not fallback:
            raise ValueError("Pass the goal number, like #arc-12, instead of its UUID.")
        org_id, project_id = fallback
    return org_id, project_id, found["task_id"]


async def _systems(org_id: str, project_id: str) -> list[dict[str, Any]]:
    """Flat rows: a system has no parentId, a feature has its system's id."""
    path = f"{_project_path(org_id, project_id)}/systems"
    flat: list[dict[str, Any]] = []
    for row in _rows(await arc_todo_client.request("GET", path)):
        flat.append(row)
        flat += [{**f, "parentId": row["id"]} for f in row.get("features") or []]
    return list({row["id"]: row for row in flat}.values())


def _match(rows: list[dict[str, Any]], value: str, what: str) -> dict[str, Any]:
    wanted = value.strip().casefold()
    found = [r for r in rows if r["id"] == value or r["name"].strip().casefold() == wanted]
    if len(found) == 1:
        return found[0]
    if found:
        ids = ", ".join(r["id"] for r in found)
        raise ValueError(f"More than one {what} is named '{value}'. Pass its id: {ids}")
    names = ", ".join(sorted(r["name"] for r in rows)) or "none yet"
    raise ValueError(f"No {what} named '{value}'. Existing: {names}")


def _place_in_system(body: dict[str, Any], rows: list[dict[str, Any]] | None) -> None:
    """Turn system/feature (name or id) into systemId/featureId."""
    system_id = None
    if "system" in body:
        value = body.pop("system")
        if value and not is_uuid(value):
            value = _match([r for r in rows if not r.get("parentId")], value, "system")["id"]
        system_id = body["systemId"] = value
    if "feature" in body:
        value = body.pop("feature")
        if value and not is_uuid(value):
            features = [
                r for r in rows
                if r.get("parentId") and (not system_id or r["parentId"] == system_id)
            ]
            feature = _match(features, value, "feature")
            value = feature["id"]
            body["systemId"] = feature["parentId"]
        body["featureId"] = value


def _needs_names(*values: str | None) -> bool:
    return any(value and not is_uuid(value) for value in values)


@register_tool(
    key="list_goals",
    group="goals",
    display_name="List goals",
    description="List goals of one project or all, as short rows. Read one with get_goal.",
    sort_order=35,
    input_model=ListGoalsInput,
)
async def list_goals(input: ListGoalsInput) -> str:
    params: dict[str, Any] = {
        key: value
        for key, value in (
            ("stage", input.stage),
            ("place", input.place),
            ("kind", input.kind),
            ("q", input.q),
            ("limit", input.limit),
        )
        if value
    }
    scope = await _scope(input.project) if input.project else None
    systems: dict[str, str] = {}
    if scope:
        params["projectId"] = scope[1]
    if input.system:
        if is_uuid(input.system):
            params["systemId"] = input.system
        elif not scope:
            raise ValueError("Pass project with a system name.")
        else:
            rows = [r for r in await _systems(*scope) if not r.get("parentId")]
            params["systemId"] = _match(rows, input.system, "system")["id"]

    data = await arc_todo_client.request("GET", "/goals", params=params)
    goals = _rows(data)

    wanted = {g["projectId"] for g in goals if g.get("systemId")}
    if wanted:
        if scope:
            orgs = {scope[1]: scope[0]}
        else:
            summary = _rows(await arc_todo_client.request("GET", "/goals/summary"))
            orgs = {p["projectId"]: p["organizationId"] for p in summary}
        for project_id in wanted & orgs.keys():
            for row in await _systems(orgs[project_id], project_id):
                systems[row["id"]] = row["name"]

    result: dict[str, Any] = {"goals": []}
    for goal in goals:
        need = goal.get("need")
        row = {
            "number": goal["displayId"],
            "title": goal["title"],
            "stage": goal.get("stage"),
            "place": goal.get("place"),
            "size": goal.get("size"),
            "kind": goal.get("kind") if goal.get("kind") != "goal" else None,
            "system": systems.get(goal.get("systemId"), goal.get("systemId")),
            "need": {"kind": need["kind"], "question": need["question"]} if need else None,
            "waitsFor": goal.get("waitsFor"),
        }
        result["goals"].append({k: v for k, v in row.items() if v})
    if isinstance(data, dict) and data.get("next"):
        result["more"] = True
    return arc_todo_client.format_result(result)


@register_tool(
    key="get_goal",
    group="goals",
    display_name="Get goal",
    description="Read one full goal: done-when lines, limits, steps (jobs), agents, needs and notes.",
    sort_order=36,
    input_model=GetGoalInput,
)
async def get_goal(input: GetGoalInput) -> str:
    org_id, project_id, goal_id = await _goal_scope(input.goal_id, last_board())
    remember_board(org_id, project_id)
    goal = await arc_todo_client.request(
        "GET", f"{_project_path(org_id, project_id)}/goals/{goal_id}"
    )
    _cut(goal.get("old"), OLD_TEXT_LIMIT)
    # A step that was a card keeps its texts; take_job gives the agent that builds it all of them.
    for job in goal.get("jobs") or []:
        _cut(job.get("card"), STEP_TEXT_LIMIT)
    if goal.get("systemId") or goal.get("featureId"):
        names = {r["id"]: r["name"] for r in await _systems(org_id, project_id)}
        goal["system"] = names.get(goal.get("systemId"))
        goal["feature"] = names.get(goal.get("featureId"))
    return arc_todo_client.format_result(goal)


@register_tool(
    key="save_goals",
    group="goals",
    display_name="Save goals",
    description=(
        "Create goals, or change those with an id: fields replace, lines and jobs only add, never remove or reset. "
        "A goal is one whole module; its jobs are the steps, side by side unless `after` orders them. "
        "`agents` work at once. An existing job title updates only its after/touches/rules."
    ),
    sort_order=37,
    input_model=SaveGoalsInput,
)
async def save_goals(input: SaveGoalsInput) -> str:
    org_id, project_id = await _scope(input.project)
    cache: dict[str, list[dict[str, Any]]] = {}
    creates: list[tuple[int, dict[str, Any]]] = []
    changes: list[tuple[int, str, dict[str, Any]]] = []

    # Resolve every name and number before the first write, so a typo saves nothing.
    for index, item in enumerate(input.items):
        body = item.model_dump(exclude_unset=True)
        goal_id = body.pop("id", None)
        goal_org, goal_project = org_id, project_id
        if goal_id:
            goal_org, goal_project, goal_id = await _goal_scope(goal_id, (org_id, project_id))
        if _needs_names(body.get("system"), body.get("feature")) and goal_project not in cache:
            cache[goal_project] = await _systems(goal_org, goal_project)
        _place_in_system(body, cache.get(goal_project))
        if body.get("after"):
            body["after"] = [
                (await resolve_task_scope(arc_todo_client, other))["task_id"]
                for other in body["after"]
            ]
        if goal_id:
            changes.append((index, f"{_project_path(goal_org, goal_project)}/goals/{goal_id}", body))
        else:
            # Only the server says so, on create: the agent cannot choose who added a goal.
            creates.append((index, {**body, "addedBy": "ai"}))

    # Changes first: repeating them after a failed create is harmless, the reverse is not.
    saved: dict[int, dict[str, Any]] = {}
    for index, path, body in changes:
        saved[index] = await arc_todo_client.request("PATCH", path, json_body=body)
    if creates:
        data = await arc_todo_client.request(
            "POST",
            f"{_project_path(org_id, project_id)}/goals",
            json_body={"items": [body for _, body in creates]},
        )
        saved.update(zip((index for index, _ in creates), _rows(data)))
    return arc_todo_client.format_result(
        [
            {"number": goal["displayId"], "title": goal["title"]}
            for _, goal in sorted(saved.items())
        ]
    )


@register_tool(
    key="save_systems",
    group="goals",
    display_name="Save systems",
    description="Create or change a project's systems and features. An existing id or name is changed.",
    sort_order=38,
    input_model=SaveSystemsInput,
)
async def save_systems(input: SaveSystemsInput) -> str:
    org_id, project_id = await _scope(input.project)
    path = f"{_project_path(org_id, project_id)}/systems"
    rows = await _systems(org_id, project_id)

    async def save(item: Any, parent_id: str | None) -> dict[str, str]:
        body = item.model_dump(exclude_unset=True, exclude_none=True, exclude={"id", "features"})
        row_id = item.id
        if not row_id:
            name = item.name.strip().casefold()
            row_id = next(
                (
                    r["id"] for r in rows
                    if r.get("parentId") == parent_id and r["name"].strip().casefold() == name
                ),
                None,
            )
        if row_id:
            await arc_todo_client.request("PATCH", f"{path}/{row_id}", json_body=body)
        else:
            if parent_id:
                body["parentId"] = parent_id
            row_id = (await arc_todo_client.request("POST", path, json_body=body))["id"]
            rows.append({"id": row_id, "name": item.name, "parentId": parent_id})
        return {"id": row_id, "name": item.name}

    result = []
    for system in input.systems:
        entry: dict[str, Any] = await save(system, None)
        if system.features:
            entry["features"] = [await save(feature, entry["id"]) for feature in system.features]
        result.append(entry)
    return arc_todo_client.format_result(result)


@register_tool(
    key="sort_backlog",
    group="goals",
    display_name="Sort backlog",
    description="Suggest size, place and system for backlog goals, and tips. Moves nothing.",
    sort_order=41,
    input_model=SortBacklogInput,
)
async def sort_backlog(input: SortBacklogInput) -> str:
    org_id, project_id = await _scope(input.project)

    async def goal_id(value: str) -> str:
        return (await _goal_scope(value, (org_id, project_id)))[2]

    rows = None
    if _needs_names(*(value for item in input.items for value in (item.system, item.feature))):
        rows = await _systems(org_id, project_id)
    items = []
    for item in input.items:
        body = item.model_dump(exclude_none=True)
        _place_in_system(body, rows)
        body["goalId"] = await goal_id(body.pop("goal_id"))
        items.append(body)
    tips = []
    for tip in input.tips or []:
        body = tip.model_dump(exclude_none=True)
        body["goalIds"] = [await goal_id(value) for value in body.pop("goal_ids")]
        tips.append(body)
    data = await arc_todo_client.request(
        "POST",
        f"{_project_path(org_id, project_id)}/goals/sort",
        json_body={"items": items, "tips": tips},
    )
    return arc_todo_client.format_result(data)


_MOVE_ON = "Take another goal, or stop."
NOTHING_TO_TAKE = {
    "all_held": f"Other agents hold every open job. {_MOVE_ON}",
    "waits": f"This goal waits for another goal. {_MOVE_ON}",
    "touches": f"The free steps touch the same files as a held step. {_MOVE_ON}",
    "built_by_you": f"You built part of this goal, so another agent must check it. {_MOVE_ON}",
    "stopped": f"The person stopped this goal, so do not work on it. {_MOVE_ON}",
    "not_ready": f"This goal is not Ready yet, so leave it. {_MOVE_ON}",
    "rule_held": "Another goal, in `for`, is changing a rule the free steps need. Take another goal, or wait.",
    "step_waits": "The free steps wait for the steps in `for`. Take another goal, or wait for them.",
    "done": "This is already done. Omit job_id for an open step, or take another goal.",
    "needs_check": "Every step is done. Call take_job with check=true for the second check.",
    "not_built": "Steps are still open. Call take_job without check.",
}


async def _job_id(value: str) -> str:
    """A step can be named by its number too."""
    if is_uuid(value):
        return value
    return (await resolve_task_scope(arc_todo_client, value))["task_id"]


@register_tool(
    key="take_job",
    group="goals",
    display_name="Take step",
    description="Call before working on a goal: holds one step (or the second check) for you.",
    sort_order=39,
    input_model=TakeJobInput,
)
async def take_job(input: TakeJobInput) -> str:
    org_id, project_id, goal_id = await _goal_scope(input.goal_id, last_board())
    remember_board(org_id, project_id)
    path = f"{_project_path(org_id, project_id)}/goals/{goal_id}"
    # The limits are read first: nothing may fail after a job is held.
    goal = await arc_todo_client.request("GET", path)
    body: dict[str, Any] = {
        **mcp_caller(),
        **input.model_dump(exclude_none=True, include={"agent_label", "check"}),
    }
    if input.job_id:
        body["job_id"] = await _job_id(input.job_id)
    taken = await arc_todo_client.request("POST", f"{path}/take", json_body=body)

    reason = taken.get("none")
    if reason:
        why = NOTHING_TO_TAKE.get(reason, f"There is nothing to take. {_MOVE_ON}")
        return arc_todo_client.format_result({**taken, "why": why})

    taken["limits"] = goal.get("limits") or []
    _cut((taken.get("job") or {}).get("card"), OLD_TEXT_LIMIT)
    notes = sorted(taken.get("notes") or [], key=lambda n: n.get("createdAt") or "")[-3:]
    taken["notes"] = notes
    if taken.get("check"):
        taken["job_id"] = goal_id
        taken["do"] = (
            "Check each line. Send report_job with this job_id, one proof per call, then state done. "
            "A false line: state stuck with a reason."
        )
        if any(note.get("state") == "unchecked" for note in taken.get("learned") or []):
            taken["do"] += " Judge each unchecked note in `learned` with `checked` before done."
    elif notes:
        step_at = (taken.get("job") or {}).get("stepAt")
        where = "Read the last note and continue" if step_at is None else f"Continue from step {step_at + 1}"
        taken["continue"] = f"{where}. Do not redo finished steps."
    return arc_todo_client.format_result(taken)


@register_tool(
    key="report_job",
    group="goals",
    display_name="Report step",
    description="Call after each step (not each command), and when waiting, stuck or done.",
    sort_order=40,
    input_model=ReportJobInput,
)
async def report_job(input: ReportJobInput) -> str | list[TextContent]:
    org_id, project_id, goal_id = await _goal_scope(input.goal_id, last_board())
    remember_board(org_id, project_id)
    body = input.model_dump(exclude_none=True, exclude={"goal_id", "arc_todo_token"})
    body["job_id"] = await _job_id(input.job_id)
    data = await arc_todo_client.request(
        "POST", f"{_project_path(org_id, project_id)}/goals/{goal_id}/report", json_body=body
    )
    data = data or {"ok": True}
    messages = report_messages(data.pop("messages", None) or [])
    result = arc_todo_client.format_result(data)
    return [TextContent(type="text", text=result), *messages] if messages else result


@register_tool(
    key="import_goals",
    group="goals",
    display_name="Import goals",
    description=(
        "Turn a project's old cards into goals. preview only reads. run and undo change the board: "
        "call them only after the person saw the preview and agreed."
    ),
    sort_order=49,
    input_model=ImportGoalsInput,
)
async def import_goals(input: ImportGoalsInput) -> str:
    org_id, project_id = await _scope(input.project)
    path = f"{_project_path(org_id, project_id)}/goals/import"
    if input.action == "preview":
        path += "/preview"
    elif input.action == "undo":
        path += f"/{input.import_id}/undo"
    return arc_todo_client.format_result(await arc_todo_client.request("POST", path))


NOT_STARTED = {
    "nothing_ready": "No goal is ready to start.",
    "taken": "This batch was already taken. If you took it, continue each goal with take_job; else stop.",
}


@register_tool(
    key="start_goals",
    group="goals",
    display_name="Start goals",
    description="Start a batch, named goals, or the next one.",
    sort_order=42,
    input_model=StartGoalsInput,
)
async def start_goals(input: StartGoalsInput) -> str:
    scope = await _scope(input.project) if input.project else None
    if input.batch_id:
        if not is_uuid(input.batch_id):
            raise ValueError("Pass the whole batch_id from the pasted text.")
        body: dict[str, Any] = mcp_caller()
        if scope:
            body["project_id"] = scope[1]
        path = f"/goals/batches/{input.batch_id}/take"
    else:
        scope = scope or last_board()
        if not scope:
            raise ValueError("Pass project, like arc.")
        remember_board(*scope)
        body = mcp_caller()
        if input.goal_ids:
            body["goal_ids"] = [await _job_id(value) for value in input.goal_ids]
        if input.system:
            value = input.system
            if not is_uuid(value):
                value = _match(await _systems(*scope), value, "system or feature")["id"]
            body["system_id"] = value
        if input.kind:
            body["kind"] = input.kind
        path = f"{_project_path(*scope)}/goals/start"

    data = await arc_todo_client.request("POST", path, json_body=body)
    if why := NOT_STARTED.get(data.get("none")):
        data["why"] = why
    return arc_todo_client.format_result(data)


@register_tool(
    key="ask_person",
    group="goals",
    display_name="Ask person",
    description="Ask only about money, real customers, data loss, taste or two equal paths.",
    sort_order=43,
    input_model=AskPersonInput,
)
async def ask_person(input: AskPersonInput) -> str:
    org_id, project_id, goal_id = await _goal_scope(input.goal_id, last_board())
    remember_board(org_id, project_id)
    need = await arc_todo_client.request(
        "POST",
        f"{_project_path(org_id, project_id)}/goals/{goal_id}/needs",
        json_body={"kind": input.kind, "body": input.body, "agent": mcp_caller()["agent_name"]},
    )
    return arc_todo_client.format_result(need)
