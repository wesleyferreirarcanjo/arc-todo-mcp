"""Ideas a person decides on. No tool here makes a goal, deletes or restores."""

from __future__ import annotations

from typing import Any, Literal

import httpx
from pydantic import Field

from app.arc_todo_client import ArcTodoApiError, arc_todo_client
from app.board_scope import resolve_board_scope
from app.task_id_resolver import UUID_PATTERN
from app.tool_registry import CallerTokenInput, register_tool

PERSON_ONLY = "Only a person can do this on the Ideas page."
PERSON_ONLY_FIELDS = {"goal", "make_goal", "goal_id", "delete", "deleted", "restore", "state"}
CHANGE_FIELDS = ("title", "summary", "points", "findings", "remove_findings", "blocks")
ITEM_FIELDS = {"id", "base_revision", "turn", "role", "combine", *CHANGE_FIELDS}


class ListIdeasInput(CallerTokenInput):
    project: str


class GetIdeaInput(CallerTokenInput):
    idea_id: str = Field(pattern=UUID_PATTERN.pattern)
    include: Literal["blocks"] | None = None


class SaveIdeasInput(CallerTokenInput):
    project: str
    agent: str = Field(min_length=1, max_length=60, description="Your AI name.")
    items: list[dict[str, Any]] = Field(
        min_length=1,
        max_length=20,
        description=(
            "No id = new idea, id = change. Fields: id, base_revision?, title, summary, "
            "points{for[],against[],open[]} (a given list replaces it), "
            "findings[{id?,text,source_label?,source_url?}], remove_findings[id], "
            "blocks (as in save_discussion), turn (text), role builds|doubts. "
            "Or {combine:[idea ids],title}."
        ),
    )


def _url(idea_id: str) -> str:
    return f"/ideas/{idea_id}"


def _filled(row: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in row.items() if value not in (None, "", [], {})}


async def _base(project: str) -> str:
    org_id, project_id = await resolve_board_scope(arc_todo_client, project=project)
    return f"/organizations/{org_id}/projects/{project_id}/ideas"


@register_tool(
    key="list_ideas",
    group="goals",
    display_name="List ideas",
    description="Open ideas of a project, and refused ones; never suggest those again.",
    sort_order=392,
    input_model=ListIdeasInput,
)
async def list_ideas(input: ListIdeasInput) -> str:
    base = await _base(input.project)
    ideas = await arc_todo_client.request("GET", base)
    refused = await arc_todo_client.request("GET", f"{base}/refused")
    return arc_todo_client.format_result(
        {
            "ideas": [
                _filled({
                    "id": idea["id"],
                    "url": _url(idea["id"]),
                    "title": idea["title"],
                    "summary": idea["summary"],
                    "counts": idea["counts"],
                    "comment_waits": idea.get("comment_waits") or None,
                })
                for idea in ideas["items"]
            ],
            "refused": refused["items"],
        }
    )


@register_tool(
    key="get_idea",
    group="goals",
    display_name="Get idea",
    description=(
        "Read an idea: points, findings, talk, the person's answers and open questions. "
        'include="blocks" adds its page blocks.'
    ),
    sort_order=393,
    input_model=GetIdeaInput,
)
async def get_idea(input: GetIdeaInput) -> str:
    data = await arc_todo_client.request("GET", f"/ideas/{input.idea_id}")
    page = data["page"]
    result = {
        "id": data["id"],
        "url": _url(data["id"]),
        **{key: data.get(key) for key in (
            "project_name", "title", "summary", "state", "revision", "working_agent", "points",
        )},
        "findings": [_filled(finding) for finding in data["findings"]],
        "turns": [
            _filled({key: turn.get(key) for key in ("author_name", "role", "text")})
            for turn in data["turns"]
        ],
        "links": data["links"],
        "originals": data["originals"],
        "combined_into_id": data["combined_into_id"],
        "goal": data["goal"],
        **page["summary"],
    }
    result["points"] = _filled(result["points"])
    if input.include == "blocks":
        result["blocks"] = page["blocks"]
    return arc_todo_client.format_result(_filled(result))


async def _save(base: str, agent: str, item: dict[str, Any], done: dict[str, Any]) -> None:
    """Writes one item. `done` fills as writes succeed, so a later failure still shows them."""
    if PERSON_ONLY_FIELDS & item.keys():
        raise ValueError(PERSON_ONLY)
    if unknown := item.keys() - ITEM_FIELDS:
        raise ValueError(f"Unknown field: {', '.join(sorted(unknown))}.")
    idea_id = item.get("id")
    changes = {key: item[key] for key in CHANGE_FIELDS if item.get(key) is not None}
    turn = {"role": item["role"]} if item.get("role") is not None else {}
    if "combine" in item:
        if item.keys() - {"combine", "title"}:
            raise ValueError("combine takes only title.")
        data = await arc_todo_client.request("POST", f"{base}/combine", json_body={
            "idea_ids": item["combine"], "title": item.get("title"), "agent": agent,
        })
    elif idea_id is None:
        if "base_revision" in item or "remove_findings" in item:
            raise ValueError("base_revision and remove_findings need the id of an idea.")
        if item.get("turn") is not None:
            turn["text"] = item["turn"]
        data = await arc_todo_client.request(
            "POST", base, json_body={**changes, **turn, "agent": agent}
        )
    else:
        # The id goes into the path.
        if not isinstance(idea_id, str) or not UUID_PATTERN.fullmatch(idea_id):
            raise ValueError("id must be the UUID of an idea.")
        if item.get("turn") is None:
            if turn:
                raise ValueError("role needs turn.")
            if not changes:
                raise ValueError("Nothing to change.")
        path = f"{base}/{idea_id}"
        if changes:
            revision = item.get("base_revision")
            if revision is None:
                revision = (await arc_todo_client.request("GET", path))["revision"]
            data = await arc_todo_client.request(
                "PATCH", path, json_body={**changes, "base_revision": revision, "agent": agent}
            )
            done.update(id=data["id"], url=_url(data["id"]), revision=data["revision"])
        if item.get("turn") is None:
            return
        data = await arc_todo_client.request(
            "POST", f"{path}/turns", json_body={"text": item["turn"], **turn, "agent": agent}
        )
    done.update(id=data["id"], url=_url(data["id"]), revision=data["revision"])


@register_tool(
    key="save_ideas",
    group="goals",
    display_name="Save ideas",
    description=(
        "Create, change, talk about or combine ideas. Each item answers {id, url, revision} or "
        "an error; the others are still saved. Only a person makes goals or deletes."
    ),
    sort_order=394,
    input_model=SaveIdeasInput,
)
async def save_ideas(input: SaveIdeasInput) -> str:
    base = await _base(input.project)
    results = []
    for number, item in enumerate(input.items, 1):
        done: dict[str, Any] = {}
        try:
            await _save(base, input.agent, item, done)
        except (ArcTodoApiError, ValueError, httpx.HTTPError) as exc:
            failed = _filled({"item": number, "id": item.get("id"), "title": item.get("title")})
            error = str(exc) or type(exc).__name__
            if done:
                error = f"The idea was changed, but the turn was not added: {error}"
            done = {**failed, **done, "error": error}
        results.append(done)
    return arc_todo_client.format_result({"items": results})
