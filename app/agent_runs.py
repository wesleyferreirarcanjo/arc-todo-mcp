"""Agent-run heartbeat: tells arc-todo-api an agent is working and picks up
Stop/Redirect messages the user queued for it (BR-AGENT-01, BR-AGENT-03)."""

from __future__ import annotations

import contextlib
import logging
from collections.abc import Iterator, Mapping
from contextvars import ContextVar
from typing import Any

from mcp.types import TextContent

from app.arc_todo_client import arc_todo_client
from app.board_scope import last_board
from app.caller_auth import get_caller_token

logger = logging.getLogger(__name__)

SKIP_TOOLS = frozenset(
    {"check_arc_todo_api_health", "list_enabled_mcp_tools", "set_caller_auth"}
)
HEARTBEAT_TIMEOUT_S = 5.0
MESSAGE_PREFIX = "[Arc Todo · message from the user]"
# The API's words (agent-runs.util.ts); a report answer sends a stop without them.
STOP_TEXT = "The user asked you to stop. Finish no further steps and reply to the user."


_caller: ContextVar[tuple[str | None, str]] = ContextVar("mcp_caller", default=(None, "Agent"))


@contextlib.contextmanager
def caller_scope(session_id: str | None, agent_name: str) -> Iterator[None]:
    """Lets a handler know which MCP session and agent called it."""
    token = _caller.set((session_id, agent_name))
    try:
        yield
    finally:
        _caller.reset(token)


def mcp_caller() -> dict[str, str]:
    """Who is calling, as the API's run fields. The agent never types them."""
    session_id, agent_name = _caller.get()
    return {"mcp_session_id": session_id or f"agent:{agent_name}", "agent_name": agent_name}


def _text(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    stripped = value.strip()
    return stripped or None


def refs_from_arguments(arguments: Mapping[str, Any] | None) -> dict[str, str]:
    """Project, task and design page refs an agent named in one tool call."""
    args = arguments or {}
    candidates = {
        "organization_id": _text(args.get("organization_id")),
        "project": _text(args.get("project")) or _text(args.get("project_id")),
        "task_id": _text(args.get("task_id"))
        or _text(args.get("goal_id"))
        or _text(args.get("task_ref")),
        "page_id": _text(args.get("page_id")),
    }
    return {key: value for key, value in candidates.items() if value}


def format_message(message: Mapping[str, Any]) -> TextContent:
    if message.get("kind") == "stop":
        body = f"STOP: {message.get('text', '')}"
    else:
        body = f"REDIRECT: {message.get('text', '')}"
    return TextContent(type="text", text=f"{MESSAGE_PREFIX} {body}")


def report_messages(messages: list[Mapping[str, Any]]) -> list[TextContent]:
    """The messages of a report answer ({id, kind, body?}), each id once."""
    unique = {message["id"]: message for message in messages}
    return [
        format_message(
            {"kind": m["kind"], "text": STOP_TEXT if m["kind"] == "stop" else m.get("body", "")}
        )
        for m in unique.values()
    ]


async def heartbeat(
    *,
    tool: str,
    arguments: Mapping[str, Any] | None,
    session_id: str | None,
    agent_name: str,
) -> list[TextContent]:
    """Never raises: a heartbeat failure must not fail the agent's tool call."""
    if tool in SKIP_TOOLS or not get_caller_token():
        return []
    refs = refs_from_arguments(arguments)
    if not ({"project", "task_id", "page_id"} & refs.keys()):
        remembered = last_board()
        if remembered:
            refs["organization_id"], refs["project"] = remembered
    try:
        data = await arc_todo_client.request(
            "POST",
            "/agent-runs/heartbeat",
            json_body={
                "mcp_session_id": session_id or f"agent:{agent_name}",  # as mcp_caller()
                "agent_name": agent_name,
                "tool": tool,
                **refs,
            },
            extra_headers={"X-Arc-Source": "mcp"},
            timeout=HEARTBEAT_TIMEOUT_S,
        )
    except Exception:
        logger.warning("agent-run heartbeat failed for tool %s", tool, exc_info=True)
        return []
    messages = (data or {}).get("messages") or []
    return [format_message(message) for message in messages]
