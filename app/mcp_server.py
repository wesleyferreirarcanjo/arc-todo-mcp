from __future__ import annotations

import contextlib
import json
from typing import Any

import jsonschema
from mcp.server import Server
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from mcp.types import ImageContent, TextContent, Tool
from starlette.applications import Starlette
from starlette.routing import Mount
from pydantic import BaseModel

from app.agent_runs import caller_scope, heartbeat
from app.caller_auth import (
    caller_token_scope,
    get_session_id,
    remember_session_token,
    resolve_caller_token,
)
from app.tool_registry import MCP_TOOL_REGISTRY, ToolDefinition

# Import handlers so @register_tool decorators populate MCP_TOOL_REGISTRY.
import app.tools.cloud  # noqa: F401
import app.tools.design_inspect  # noqa: F401
import app.tools.goals  # noqa: F401
import app.tools.discussions  # noqa: F401
import app.tools.ideas  # noqa: F401
import app.tools.handlers  # noqa: F401
import app.tools.hub  # noqa: F401
import app.tools.metrics  # noqa: F401
import app.tools.observer  # noqa: F401
import app.tools.product  # noqa: F401
import app.tools.workflows  # noqa: F401
import app.tools.generation  # noqa: F401
import app.tools.documentation  # noqa: F401
import app.tools.tutorials  # noqa: F401
import app.tools.design_audit  # noqa: F401

ToolContent = TextContent | ImageContent


def _json_schema(model: type[BaseModel] | None) -> dict[str, Any]:
    if model is None:
        return {"type": "object", "properties": {}, "additionalProperties": False}
    schema = model.model_json_schema()
    schema.setdefault("additionalProperties", False)
    return schema


# Served at /mcp-ops so everyday clients on /mcp do not carry them.
OPS_GROUPS = {"cloud", "metrics", "observer", "hub"}

# Left off the /mcp list to save context. /mcp-ops lists them; /mcp reaches them
# through more_tools.
ON_DEMAND_GROUPS = {"names", "seo", "generation"}
ON_DEMAND_KEYS = {
    "check_design_layout",
    "create_task_bug_flag",
    "download_task_logs",
    "get_organization",
    "get_test_login",
    "get_task_bug_flag",
    "import_goals",
    "list_organization_activity",
    "list_task_logs",
    "publish_skill_inventory",
    "render_design_region",
    "set_caller_auth",
    "update_organization",
    "update_project",
    "update_project_qa_info",
    "workflow_coverage",
    "workflow_coverage_save",
    "workflow_import",
    "workflow_publish",
    "workflow_test_environment_save",
    "workflow_test_environments",
}
# Deletes never go through more_tools: a client's approval prompt must name them.
OPS_ONLY_KEYS = {"delete_task", "delete_project_product_map"}

MORE_TOOLS = "more_tools"


def split_ops_keys(enabled_keys: set[str]) -> tuple[set[str], set[str], set[str]]:
    """Split enabled tool keys into (/mcp listed, /mcp on demand, /mcp-ops listed)."""
    ops = {t.key for t in MCP_TOOL_REGISTRY if t.group in OPS_GROUPS} | OPS_ONLY_KEYS
    on_demand = {t.key for t in MCP_TOOL_REGISTRY if t.group in ON_DEMAND_GROUPS}
    on_demand = (on_demand | ON_DEMAND_KEYS) & enabled_keys
    ops &= enabled_keys
    return enabled_keys - ops - on_demand, on_demand, ops | on_demand


# Texts repeated across dozens of tools, shortened in the advertised schema only.
_SHORT_TEXT = {
    # The field name and type already say these.
    "Organization UUID": None,
    "Project UUID": None,
    "Design page UUID": None,
    "Project diagram UUID": None,
    "Project wireframe UUID": None,
    "Organization UUID; only when task_id is a UUID": None,
    "Project UUID; only when task_id is a UUID": None,
    "Task UUID or friendly ID like arc-1 or #arc-1": (
        "Friendly ID like arc-1, or UUID with organization_id and project_id"
    ),
}


def _slim_schema(node: Any) -> Any:
    """Drop noise from an advertised schema: titles, null defaults, minimum lengths,
    additionalProperties on true or false, and long forms of repeated texts.

    An optional field also loses its null branch, unless its description mentions
    null (there null is a real value). Calls are validated against the full schema,
    so a client that still sends null keeps working.
    """
    if isinstance(node, list):
        return [_slim_schema(item) for item in node]
    if not isinstance(node, dict):
        return node
    slim: dict[str, Any] = {}
    for key, value in node.items():
        if key == "title" or (key == "default" and value is None):
            continue
        if key in ("minLength", "minItems") and isinstance(value, int):
            continue
        # True is the JSON Schema default; False is still enforced on every call.
        if key == "additionalProperties" and isinstance(value, bool):
            continue
        if key == "description" and isinstance(value, str) and value in _SHORT_TEXT:
            if _SHORT_TEXT[value]:
                slim[key] = _SHORT_TEXT[value]
            continue
        if key in ("properties", "$defs"):
            slim[key] = {name: _slim_schema(child) for name, child in value.items()}
        elif key in ("default", "enum", "const", "examples"):
            slim[key] = value
        else:
            slim[key] = _slim_schema(value)
    optional = "default" in node and node["default"] is None
    if optional and "anyOf" in slim and "null" not in node.get("description", ""):
        branches = [b for b in slim.pop("anyOf") if b != {"type": "null"}]
        slim = {**branches[0], **slim} if len(branches) == 1 else {"anyOf": branches, **slim}
    return slim


def advertised_schema(
    model: type[BaseModel] | None, *, authenticated: bool = False
) -> dict[str, Any]:
    """Schema sent to clients; arc_todo_token is hidden when a header carries the JWT."""
    schema = _slim_schema(_json_schema(model))
    if authenticated:
        schema["properties"].pop("arc_todo_token", None)
    return schema


def _more_tools(on_demand: set[str], *, authenticated: bool = False) -> Tool:
    properties: dict[str, Any] = {
        "name": {"type": "string", "enum": sorted(on_demand)},
        "arguments": {
            "type": "object",
            "description": "Input for that tool. Omit to read its description and schema.",
        },
    }
    if not authenticated:
        properties["arc_todo_token"] = {"type": "string", "description": "Arc Todo JWT"}
    return Tool(
        name=MORE_TOOLS,
        description=(
            "Describe or run a less common Arc Todo tool: naming sessions, SEO sites and "
            "audits, generation jobs, task logs, bug flags, organization and project settings, project QA info, "
            "design layout checks and region images, workflow import, caller auth."
        ),
        inputSchema={"type": "object", "properties": properties, "required": ["name"]},
    )


def _request_headers(server: Server) -> dict[str, str] | None:
    try:
        request = server.request_context.request
    except LookupError:
        return None
    if request is None:
        return None
    return request.headers


def _caller_token_from_request(
    server: Server,
    *,
    tool_name: str | None = None,
    arguments: dict[str, Any] | None = None,
) -> str | None:
    return resolve_caller_token(
        _request_headers(server),
        tool_name=tool_name,
        arguments=arguments,
    )


def _agent_name(server: Server) -> str:
    try:
        info = server.request_context.session.client_params.clientInfo
        return (info.name or "").strip() or "Agent"
    except (LookupError, AttributeError):
        return "Agent"


def _as_tool_content(result: Any) -> list[ToolContent]:
    if isinstance(result, list):
        return result
    return [TextContent(type="text", text=result)]


def build_mcp_server(
    enabled_keys: set[str],
    name: str = "arc-todo",
    on_demand: set[str] | None = None,
) -> tuple[Server, StreamableHTTPSessionManager]:
    from app.tools.handlers import set_enabled_keys

    on_demand = on_demand or set()
    enabled_keys = enabled_keys | on_demand

    if "list_enabled_mcp_tools" in enabled_keys:
        set_enabled_keys(enabled_keys)

    enabled_tools: dict[str, ToolDefinition] = {
        tool.key: tool
        for tool in sorted(MCP_TOOL_REGISTRY, key=lambda t: t.sort_order)
        if tool.key in enabled_keys
    }

    call_schemas = {key: _json_schema(t.input_model) for key, t in enabled_tools.items()}

    server = Server(name)

    if "generation_asset" in enabled_tools:
        @server.list_resources()
        async def list_generation_resources():
            # Advertise resources/read without enumerating private handles.
            return []

        @server.read_resource()
        async def read_generation_resource(uri):
            token = _caller_token_from_request(server, tool_name="generation_asset")
            if not token:
                raise ValueError("Caller authentication required.")
            with caller_token_scope(token):
                return await app.tools.generation.read_asset(str(uri))

    @server.list_tools()
    async def list_tools() -> list[Tool]:
        authenticated = _caller_token_from_request(server) is not None
        listed = [
            Tool(
                name=tool.key,
                description=tool.description,
                inputSchema=advertised_schema(
                    tool.input_model, authenticated=authenticated
                ),
            )
            for tool in enabled_tools.values()
            if tool.key not in on_demand
        ]
        if on_demand:
            listed.append(_more_tools(on_demand, authenticated=authenticated))
        return listed

    # The SDK would validate against the last advertised list, which varies per caller.
    @server.call_tool(validate_input=False)
    async def call_tool(name: str, arguments: dict[str, Any]) -> list[ToolContent]:
        arguments = dict(arguments or {})
        if name == MORE_TOOLS and on_demand:
            outer, name = arguments, str(arguments.get("name") or "")
            if name not in on_demand:
                raise ValueError(f"more_tools has no '{name}'. Use one of: {', '.join(sorted(on_demand))}")
            inner = outer.get("arguments")
            if inner is None:
                tool = enabled_tools[name]
                schema = advertised_schema(tool.input_model, authenticated=True)
                text = json.dumps({"name": name, "description": tool.description, "arguments": schema})
                return [TextContent(type="text", text=text)]
            if not isinstance(inner, dict):
                raise ValueError("Input validation error: arguments must be an object")
            arguments = dict(inner)
            if outer.get("arc_todo_token"):
                arguments.setdefault("arc_todo_token", outer["arc_todo_token"])

        tool = enabled_tools.get(name)
        if tool is None:
            raise ValueError(f"Tool '{name}' is not enabled")

        try:
            jsonschema.validate(instance=arguments, schema=call_schemas[name])
        except jsonschema.ValidationError as exc:
            raise ValueError(f"Input validation error: {exc.message}") from exc
        token = _caller_token_from_request(
            server, tool_name=name, arguments=arguments
        )
        session_id = get_session_id(_request_headers(server))
        agent_name = _agent_name(server)
        with caller_token_scope(token):
            if tool.input_model is None:
                result = await tool.handler(None)
            else:
                validated = tool.input_model.model_validate(arguments)
                with caller_scope(session_id, agent_name):
                    result = await tool.handler(validated)
            messages = await heartbeat(
                tool=name,
                arguments=arguments,
                session_id=session_id,
                agent_name=agent_name,
            )
        remember_session_token(session_id, token)

        content = _as_tool_content(result)
        # A report answer may already carry a message the heartbeat brings too.
        return content + [message for message in messages if message not in content]

    session_manager = StreamableHTTPSessionManager(server)
    return server, session_manager


def build_mcp_asgi_app(session_manager: StreamableHTTPSessionManager) -> Starlette:
    from mcp.server.fastmcp.server import StreamableHTTPASGIApp

    return Starlette(routes=[Mount("/", app=StreamableHTTPASGIApp(session_manager))])


@contextlib.asynccontextmanager
async def mcp_lifespan(session_manager: StreamableHTTPSessionManager):
    async with session_manager.run():
        yield
