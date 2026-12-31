"""Links what a tool has just saved to the goal it was made for."""

from __future__ import annotations

import httpx

from app.arc_todo_client import ArcTodoApiError, arc_todo_client
from app.task_id_resolver import resolve_task_scope

LINK_ERRORS = (ArcTodoApiError, ValueError, httpx.HTTPError)


async def goal_scope(goal_id: str) -> tuple[str, str, str]:
    """(organization, project, goal UUID) for a number like #arc-12."""
    found = await resolve_task_scope(arc_todo_client, goal_id)
    org_id, project_id = found.get("organization_id"), found.get("project_id")
    if not org_id or not project_id:
        raise ValueError("Pass the goal number, like #arc-12, instead of its UUID.")
    return org_id, project_id, found["task_id"]


async def link_goal(goal_id: str | None, kind: str, ref_id: str) -> dict[str, str]:
    """Nothing when linked. The save stays when linking fails, and the answer says so."""
    if not goal_id:
        return {}
    try:
        org_id, project_id, goal = await goal_scope(goal_id)
        await arc_todo_client.request(
            "POST",
            f"/organizations/{org_id}/projects/{project_id}/goals/{goal}/links",
            json_body={"kind": kind, "refId": ref_id},
        )
    except LINK_ERRORS as exc:
        return {"link_failed": f"Saved, but not linked to goal {goal_id}: {exc}"}
    return {}
