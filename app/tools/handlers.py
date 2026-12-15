from __future__ import annotations

import base64
import json
from typing import Any

from mcp.types import ImageContent, TextContent

from app.arc_todo_client import arc_todo_client
from app.board_scope import last_board, remember_board, resolve_board_scope
from app.caller_auth import normalize_caller_token
from app.task_id_resolver import is_uuid, resolve_task_scope
from app.task_include import normalize_include, project_payload
from app.tool_registry import (
    AddOrganizationMemberInput,
    AddTaskCommentInput,
    CreateDesignBoardInput,
    DeleteDesignBoardInput,
    GetDesignBoardInput,
    GetDesignSystemInput,
    ListDesignBoardsInput,
    ListDesignCommentsInput,
    ResolveDesignCommentInput,
    UpdateDesignBoardInput,
    UpsertDesignSystemInput,
    CreateTaskBugFlagInput,
    GetTaskBugFlagInput,
    CreateOrganizationInput,
    CreateOrganizationUserInput,
    CreateProjectDiagramInput,
    CreateProjectInput,
    CreateProjectWireframeInput,
    CreateTaskInput,
    DownloadTaskEvidenceInput,
    DownloadTaskLogInput,
    EmptyInput,
    GetOrganizationInput,
    GetProjectDiagramInput,
    GetProjectInput,
    GetProjectWireframeInput,
    GetTaskInput,
    ListOrganizationActivityInput,
    ListOrganizationMembersInput,
    ListProjectDiagramsInput,
    ListProjectWireframesInput,
    CallerTokenInput,
    GetNameSessionInput,
    UpdateNameSessionInput,
    AddNameCandidatesInput,
    CheckNameCandidateInput,
    RecommendNameCandidateInput,
    ListProjectSeoSitesInput,
    GetSeoSiteInput,
    CreateSeoSiteInput,
    RunSeoAuditInput,
    ListSeoKeywordsInput,
    ListProjectTasksInput,
    ListProjectsInput,
    ListTasksInput,
    MoveTaskInput,
    OptionalTaskScopeInput,
    SetCallerAuthInput,
    UpdateOrganizationInput,
    UpdateProjectInput,
    UpdateProjectDiagramInput,
    UpdateProjectWireframeInput,
    GetProjectQaInfoInput,
    UpdateProjectQaInfoInput,
    UpdateTaskInput,
    register_tool,
)


@register_tool(
    key="check_arc_todo_api_health",
    group="system",
    display_name="Check API health",
    description="Check whether the Arc Todo API is reachable and healthy.",
    sort_order=1,
    input_model=EmptyInput,
)
async def check_arc_todo_api_health(_: EmptyInput) -> str:
    data = await arc_todo_client.request_public("GET", "/health")
    return arc_todo_client.format_result(data)


_enabled_keys: set[str] = set()


def set_enabled_keys(keys: set[str]) -> None:
    global _enabled_keys
    _enabled_keys = keys


@register_tool(
    key="list_enabled_mcp_tools",
    group="system",
    display_name="List enabled MCP tools",
    description="List MCP tools registered by this server at startup.",
    sort_order=2,
    input_model=EmptyInput,
)
async def list_enabled_mcp_tools(_: EmptyInput) -> str:
    return arc_todo_client.format_result(sorted(_enabled_keys))


@register_tool(
    key="set_caller_auth",
    group="system",
    display_name="Set caller auth",
    description=(
        "Prove an Arc Todo JWT via GET /auth/me. Grok/cloud HTTP connectors do "
        "not reuse MCP sessions, so this does not authenticate later tools. "
        "Pass arc_todo_token on every tenant tool call instead."
    ),
    sort_order=3,
    input_model=SetCallerAuthInput,
)
async def set_caller_auth(input: SetCallerAuthInput) -> str:
    if not normalize_caller_token(input.token):
        raise ValueError("token is blank")
    data = await arc_todo_client.request("GET", "/auth/me")
    return arc_todo_client.format_result(
        {
            "ok": True,
            "id": data.get("id") if isinstance(data, dict) else None,
            "username": data.get("username") if isinstance(data, dict) else None,
        }
    )


@register_tool(
    key="list_organizations",
    group="context",
    display_name="List organizations",
    description="List organizations the authenticated user belongs to.",
    sort_order=10,
    input_model=EmptyInput,
)
async def list_organizations(_: EmptyInput) -> str:
    data = await arc_todo_client.request("GET", "/organizations")
    return arc_todo_client.format_result(data)


@register_tool(
    key="get_organization",
    group="context",
    display_name="Get organization",
    description="Fetch one organization by ID.",
    sort_order=11,
    input_model=GetOrganizationInput,
)
async def get_organization(input: GetOrganizationInput) -> str:
    data = await arc_todo_client.request(
        "GET",
        f"/organizations/{input.organization_id}",
    )
    return arc_todo_client.format_result(data)


def _row_name(row: Any) -> str:
    if isinstance(row, dict):
        return str(row.get("name") or "").strip()
    return ""


def _find_named_row(rows: Any, name: str) -> dict[str, Any] | None:
    needle = name.strip()
    if not needle or not isinstance(rows, list):
        return None
    for row in rows:
        if isinstance(row, dict) and _row_name(row) == needle:
            return row
    return None


def _create_organization_body(input: CreateOrganizationInput) -> dict[str, str]:
    body: dict[str, str] = {"name": input.name.strip()}
    if input.slug is not None:
        body["slug"] = input.slug
    if input.color is not None:
        body["color"] = input.color
    return body


def _update_organization_body(input: UpdateOrganizationInput) -> dict[str, str]:
    body: dict[str, str] = {}
    if input.name is not None:
        body["name"] = input.name
    if input.slug is not None:
        body["slug"] = input.slug
    if input.color is not None:
        body["color"] = input.color
    return body


@register_tool(
    key="create_organization",
    group="context",
    display_name="Create organization",
    description=(
        "Create an organization. If the caller already has one with the same "
        "trimmed name, return that row instead of inserting a duplicate."
    ),
    sort_order=15,
    input_model=CreateOrganizationInput,
)
async def create_organization(input: CreateOrganizationInput) -> str:
    existing = await arc_todo_client.request("GET", "/organizations")
    match = _find_named_row(existing, input.name)
    if match is not None:
        return arc_todo_client.format_result(match)
    data = await arc_todo_client.request(
        "POST",
        "/organizations",
        json_body=_create_organization_body(input),
    )
    return arc_todo_client.format_result(data)


@register_tool(
    key="update_organization",
    group="context",
    display_name="Update organization",
    description="Update an organization name, slug, or color. Admin-only.",
    sort_order=15,
    input_model=UpdateOrganizationInput,
)
async def update_organization(input: UpdateOrganizationInput) -> str:
    data = await arc_todo_client.request(
        "PATCH",
        f"/organizations/{input.organization_id}",
        json_body=_update_organization_body(input),
    )
    return arc_todo_client.format_result(data)


@register_tool(
    key="delete_organization",
    group="context",
    display_name="Delete organization",
    description=(
        "Delete an organization. This will remove the organization and its "
        "projects."
    ),
    sort_order=15,
    input_model=GetOrganizationInput,
)
async def delete_organization(input: GetOrganizationInput) -> str:
    await arc_todo_client.request(
        "DELETE",
        f"/organizations/{input.organization_id}",
    )
    return '{"deleted": true}'


@register_tool(
    key="list_organization_members",
    group="context",
    display_name="List organization members",
    description="List login members of an organization with roles.",
    sort_order=12,
    input_model=ListOrganizationMembersInput,
)
async def list_organization_members(input: ListOrganizationMembersInput) -> str:
    data = await arc_todo_client.request(
        "GET",
        f"/organizations/{input.organization_id}/members",
    )
    return arc_todo_client.format_result(data)


@register_tool(
    key="create_organization_user",
    group="context",
    display_name="Create organization user",
    description="Create a login user and add them to an organization.",
    sort_order=13,
    input_model=CreateOrganizationUserInput,
)
async def create_organization_user(input: CreateOrganizationUserInput) -> str:
    body: dict[str, str] = {
        "username": input.username,
        "password": input.password,
    }
    if input.role:
        body["role"] = input.role
    data = await arc_todo_client.request(
        "POST",
        f"/organizations/{input.organization_id}/users",
        json_body=body,
    )
    return arc_todo_client.format_result(data)


@register_tool(
    key="add_organization_member",
    group="context",
    display_name="Add organization member",
    description="Add an existing login user to an organization by username.",
    sort_order=14,
    input_model=AddOrganizationMemberInput,
)
async def add_organization_member(input: AddOrganizationMemberInput) -> str:
    body: dict[str, str] = {"username": input.username}
    if input.role:
        body["role"] = input.role
    data = await arc_todo_client.request(
        "POST",
        f"/organizations/{input.organization_id}/members",
        json_body=body,
    )
    return arc_todo_client.format_result(data)


@register_tool(
    key="list_organization_activity",
    group="activity",
    display_name="List organization activity",
    description="List recent user activity for an organization.",
    sort_order=30,
    input_model=ListOrganizationActivityInput,
)
async def list_organization_activity(input: ListOrganizationActivityInput) -> str:
    params: dict[str, str | int] = {}
    if input.user_id:
        params["userId"] = input.user_id
    if input.limit is not None:
        params["limit"] = input.limit
    if input.offset is not None:
        params["offset"] = input.offset
    data = await arc_todo_client.request(
        "GET",
        f"/organizations/{input.organization_id}/activity",
        params=params or None,
    )
    return arc_todo_client.format_result(data)


@register_tool(
    key="list_projects",
    group="context",
    display_name="List projects",
    description="List projects in an organization.",
    sort_order=16,
    input_model=ListProjectsInput,
)
async def list_projects(input: ListProjectsInput) -> str:
    data = await arc_todo_client.request(
        "GET",
        f"/organizations/{input.organization_id}/projects",
    )
    return arc_todo_client.format_result(data)


def _project_body(input: CreateProjectInput) -> dict[str, str]:
    body: dict[str, str] = {"name": input.name.strip()}
    if input.description is not None:
        body["description"] = input.description
    if input.color is not None:
        body["color"] = input.color
    return body


def _update_project_body(input: UpdateProjectInput) -> dict[str, str]:
    body: dict[str, str] = {}
    if input.name is not None:
        body["name"] = input.name
    if input.description is not None:
        body["description"] = input.description
    if input.color is not None:
        body["color"] = input.color
    return body


@register_tool(
    key="create_project",
    group="context",
    display_name="Create project",
    description=(
        "Create a project in an organization. If the caller already has one "
        "with the same trimmed name in that organization, return that row "
        "instead of inserting a duplicate."
    ),
    sort_order=17,
    input_model=CreateProjectInput,
)
async def create_project(input: CreateProjectInput) -> str:
    existing = await arc_todo_client.request(
        "GET",
        f"/organizations/{input.organization_id}/projects",
    )
    match = _find_named_row(existing, input.name)
    if match is not None:
        return arc_todo_client.format_result(match)
    data = await arc_todo_client.request(
        "POST",
        f"/organizations/{input.organization_id}/projects",
        json_body=_project_body(input),
    )
    return arc_todo_client.format_result(data)


@register_tool(
    key="get_project",
    group="context",
    display_name="Get project",
    description="Fetch one project by organization and project ID.",
    sort_order=18,
    input_model=GetProjectInput,
)
async def get_project(input: GetProjectInput) -> str:
    data = await arc_todo_client.request(
        "GET",
        f"/organizations/{input.organization_id}/projects/{input.project_id}",
    )
    return arc_todo_client.format_result(data)


@register_tool(
    key="update_project",
    group="context",
    display_name="Update project",
    description="Update a project name, description, or color. Admin-only.",
    sort_order=19,
    input_model=UpdateProjectInput,
)
async def update_project(input: UpdateProjectInput) -> str:
    data = await arc_todo_client.request(
        "PATCH",
        f"/organizations/{input.organization_id}/projects/{input.project_id}",
        json_body=_update_project_body(input),
    )
    return arc_todo_client.format_result(data)


@register_tool(
    key="delete_project",
    group="context",
    display_name="Delete project",
    description=(
        "Delete a project from an organization. This will remove the project "
        "and its tasks."
    ),
    sort_order=19,
    input_model=GetProjectInput,
)
async def delete_project(input: GetProjectInput) -> str:
    await arc_todo_client.request(
        "DELETE",
        f"/organizations/{input.organization_id}/projects/{input.project_id}",
    )
    return '{"deleted": true}'


def _task_body(input: CreateTaskInput | UpdateTaskInput) -> dict:
    body: dict = {}
    if isinstance(input, CreateTaskInput):
        body["title"] = input.title
    elif input.title is not None:
        body["title"] = input.title
    if input.description is not None:
        body["description"] = input.description
    if input.business_description is not None:
        body["businessDescription"] = input.business_description
    if input.plan_code_description is not None:
        body["planCodeDescription"] = input.plan_code_description
    if input.test_description is not None:
        body["testDescription"] = input.test_description
    if input.status is not None:
        body["status"] = input.status
    if input.criticity is not None:
        body["criticity"] = input.criticity
    if input.due_date is not None:
        body["dueDate"] = input.due_date
    if input.parent_task_id is not None:
        body["parentTaskId"] = input.parent_task_id
    if input.category is not None:
        body["category"] = input.category
    if input.metadata is not None:
        body["metadata"] = input.metadata
    if input.is_bug is not None:
        body["isBug"] = input.is_bug
    if input.bug_reason is not None:
        body["bugReason"] = input.bug_reason
    if input.qa_checklist_state is not None:
        body["qaChecklistState"] = input.qa_checklist_state
    return body


@register_tool(
    key="list_tasks",
    group="tasks",
    display_name="List tasks",
    description=(
        "List tasks with optional filters. Default include=summary. "
        "Rows omit nested project/organization objects. "
        "Pass q, limit, and parents_only for duplicate checks. "
        "organization_id/project_id UUIDs are optional: use project=ski (acronym) "
        "or a friendly task id on another call in this session."
    ),
    sort_order=20,
    input_model=ListTasksInput,
)
async def list_tasks(input: ListTasksInput) -> str:
    org_id, project_id = await resolve_board_scope(
        arc_todo_client,
        organization_id=input.organization_id,
        project_id=input.project_id,
        project=input.project,
        use_last=True,
        required=False,
    )
    parent_task_id = input.parent_task_id
    if parent_task_id and not is_uuid(parent_task_id):
        parent = await resolve_task_scope(arc_todo_client, parent_task_id)
        parent_task_id = parent["task_id"]
        if not org_id:
            org_id = parent.get("organization_id")
        if not project_id:
            project_id = parent.get("project_id")
    params = _list_filter_params(
        organization_id=org_id,
        project_id=project_id,
        status=input.status,
        criticity=input.criticity,
        parent_task_id=parent_task_id,
        category=input.category,
        is_bug=input.is_bug,
        q=input.q,
        limit=input.limit,
        parents_only=input.parents_only,
    )
    data = await arc_todo_client.request("GET", "/tasks", params=params)
    include = normalize_include(input.include, "summary")
    return arc_todo_client.format_result(
        project_payload(data, include, omit_nested_scope=True)
    )


@register_tool(
    key="list_project_tasks",
    group="tasks",
    display_name="List project tasks",
    description=(
        "List tasks in one project. Leaner than list_tasks (no nested org/project). "
        "Pass project=ski (acronym) or slug; UUIDs optional. "
        "status, q, limit, and parents_only filter the board so duplicate checks "
        "do not pull every status."
    ),
    sort_order=21,
    input_model=ListProjectTasksInput,
)
async def list_project_tasks(input: ListProjectTasksInput) -> str:
    org_id, project_id = await resolve_board_scope(
        arc_todo_client,
        organization_id=input.organization_id,
        project_id=input.project_id,
        project=input.project,
        use_last=True,
        required=True,
    )
    params = _list_filter_params(
        status=input.status,
        q=input.q,
        limit=input.limit,
        parents_only=input.parents_only,
    )
    data = await arc_todo_client.request(
        "GET",
        f"/organizations/{org_id}/projects/{project_id}/tasks",
        params=params,
    )
    include = normalize_include(input.include, "summary")
    return arc_todo_client.format_result(
        project_payload(data, include, omit_nested_scope=True)
    )


@register_tool(
    key="get_task",
    group="tasks",
    display_name="Get task",
    description=(
        "Fetch one task. Default include=plan (business + plan/code, no QA essay). "
        "Friendly IDs like #arc-1 do not need organization_id/project_id. "
        "include: summary | plan | qa | full."
    ),
    sort_order=22,
    input_model=GetTaskInput,
)
async def get_task(input: GetTaskInput) -> str:
    org_id, project_id, task_id = await _resolve_task_path(input)
    data = await arc_todo_client.request(
        "GET",
        f"/organizations/{org_id}/projects/{project_id}/tasks/{task_id}",
    )
    include = normalize_include(input.include, "plan")
    return arc_todo_client.format_result(project_payload(data, include))


@register_tool(
    key="create_task",
    group="tasks",
    display_name="Create task",
    description="Create a task in a project. Pass project=ski (acronym) or skill (slug) instead of UUIDs. Optional parent_task_id creates a direct subtask.",
    sort_order=23,
    input_model=CreateTaskInput,
)
async def create_task(input: CreateTaskInput) -> str:
    org_id, project_id = await resolve_board_scope(
        arc_todo_client,
        organization_id=input.organization_id,
        project_id=input.project_id,
        project=input.project,
        parent_task_id=input.parent_task_id,
        use_last=False,
        required=True,
    )
    body = _task_body(input)
    if input.parent_task_id and not is_uuid(input.parent_task_id):
        parent = await resolve_task_scope(arc_todo_client, input.parent_task_id)
        body["parentTaskId"] = parent["task_id"]
    data = await arc_todo_client.request(
        "POST",
        f"/organizations/{org_id}/projects/{project_id}/tasks",
        json_body=body,
    )
    include = normalize_include(input.include, "ack")
    return arc_todo_client.format_result(
        project_payload(data, include, omit_nested_scope=True)
    )


@register_tool(
    key="move_task",
    group="tasks",
    display_name="Move task",
    description=(
        "Change only a task's board status. Prefer this over update_task for column moves. "
        "Friendly IDs like #arc-1 do not need organization_id/project_id. "
        "Response is a short ack (id/title/status)."
    ),
    sort_order=24,
    input_model=MoveTaskInput,
)
async def move_task(input: MoveTaskInput) -> str:
    org_id, project_id, task_id = await _resolve_task_path(input)
    data = await arc_todo_client.request(
        "PATCH",
        f"/organizations/{org_id}/projects/{project_id}/tasks/{task_id}",
        json_body={"status": input.status},
    )
    return arc_todo_client.format_result(
        project_payload(data, "ack", omit_nested_scope=True)
    )


@register_tool(
    key="update_task",
    group="tasks",
    display_name="Update task",
    description=(
        "Update task fields (title, descriptions, bug flag, checklist). "
        "Do not use this only to change status — use move_task. "
        "Default response is ack (id/title/status), not the full card."
    ),
    sort_order=25,
    input_model=UpdateTaskInput,
)
async def update_task(input: UpdateTaskInput) -> str:
    org_id, project_id, task_id = await _resolve_task_path(input)
    body = _task_body(input)
    if input.parent_task_id and not is_uuid(input.parent_task_id):
        parent = await resolve_task_scope(arc_todo_client, input.parent_task_id)
        body["parentTaskId"] = parent["task_id"]
    data = await arc_todo_client.request(
        "PATCH",
        f"/organizations/{org_id}/projects/{project_id}/tasks/{task_id}",
        json_body=body,
    )
    include = normalize_include(input.include, "ack")
    return arc_todo_client.format_result(
        project_payload(data, include, omit_nested_scope=True)
    )


@register_tool(
    key="delete_task",
    group="tasks",
    display_name="Delete task",
    description="Delete a task from a project.",
    sort_order=25,
    input_model=OptionalTaskScopeInput,
)
async def delete_task(input: OptionalTaskScopeInput) -> str:
    org_id, project_id, task_id = await _resolve_task_path(input)
    await arc_todo_client.request(
        "DELETE",
        f"/organizations/{org_id}/projects/{project_id}/tasks/{task_id}",
    )
    return '{"deleted":true}'


async def _resolve_task_path(input: OptionalTaskScopeInput) -> tuple[str, str, str]:
    resolved = await resolve_task_scope(arc_todo_client, input.task_id)
    org_id = resolved.get("organization_id") or input.organization_id
    project_id = resolved.get("project_id") or input.project_id
    if not org_id or not project_id:
        remembered = last_board()
        if remembered:
            org_id = org_id or remembered[0]
            project_id = project_id or remembered[1]
    if not org_id or not project_id:
        raise ValueError(
            "organization_id and project_id are required when task_id is a UUID. "
            "For friendly IDs like #arc-1 they can be omitted."
        )
    remember_board(org_id, project_id)
    return org_id, project_id, resolved["task_id"]


def _list_filter_params(
    *,
    organization_id: str | None = None,
    project_id: str | None = None,
    status: str | None = None,
    criticity: str | None = None,
    parent_task_id: str | None = None,
    category: str | None = None,
    is_bug: bool | None = None,
    q: str | None = None,
    limit: int | None = None,
    parents_only: bool | None = None,
) -> dict[str, Any]:
    params: dict[str, Any] = {}
    if organization_id:
        params["organizationId"] = organization_id
    if project_id:
        params["projectId"] = project_id
    if status:
        params["status"] = status
    if criticity:
        params["criticity"] = criticity
    if parent_task_id:
        params["parentTaskId"] = parent_task_id
    if category:
        params["category"] = category
    if is_bug is not None:
        params["isBug"] = "true" if is_bug else "false"
    if q:
        params["q"] = q
    if limit is not None:
        params["limit"] = limit
    if parents_only is not None:
        params["parentsOnly"] = "true" if parents_only else "false"
    return params


@register_tool(
    key="list_task_comments",
    group="tasks",
    display_name="List task comments",
    description=(
        "List comments on a task. Use only when is_bug is true or the user asked. "
        "Supports friendly task IDs."
    ),
    sort_order=26,
    input_model=OptionalTaskScopeInput,
)
async def list_task_comments(input: OptionalTaskScopeInput) -> str:
    org_id, project_id, task_id = await _resolve_task_path(input)
    data = await arc_todo_client.request(
        "GET",
        f"/organizations/{org_id}/projects/{project_id}/tasks/{task_id}/comments",
    )
    return arc_todo_client.format_result(data)


@register_tool(
    key="add_task_comment",
    group="tasks",
    display_name="Add task comment",
    description="Post a comment on a task. Supports friendly task IDs.",
    sort_order=27,
    input_model=AddTaskCommentInput,
)
async def add_task_comment(input: AddTaskCommentInput) -> str:
    org_id, project_id, task_id = await _resolve_task_path(input)
    data = await arc_todo_client.request(
        "POST",
        f"/organizations/{org_id}/projects/{project_id}/tasks/{task_id}/comments",
        json_body={"body": input.body},
    )
    return arc_todo_client.format_result(data)


@register_tool(
    key="list_task_evidence",
    group="tasks",
    display_name="List task evidence",
    description=(
        "List image/video evidence attachments on a task (screenshots/clips). "
        "Console and failed HTTP from bug capture are session logs — use "
        "list_task_logs / download_task_logs. "
        "Use when is_bug is true or the user asked. Supports friendly task IDs."
    ),
    sort_order=28,
    input_model=OptionalTaskScopeInput,
)
async def list_task_evidence(input: OptionalTaskScopeInput) -> str:
    org_id, project_id, task_id = await _resolve_task_path(input)
    data = await arc_todo_client.request(
        "GET",
        f"/organizations/{org_id}/projects/{project_id}/tasks/{task_id}/evidence",
    )
    return arc_todo_client.format_result(data)


@register_tool(
    key="download_task_evidence",
    group="tasks",
    display_name="Download task evidence",
    description=(
        "Download one task evidence file. Images return as MCP image content for vision; "
        "videos return metadata only (viewable: false) with no file bytes. "
        "All files include filename/mime/size metadata (and base64 for other non-images)."
    ),
    sort_order=29,
    input_model=DownloadTaskEvidenceInput,
)
async def download_task_evidence(input: DownloadTaskEvidenceInput) -> list[Any]:
    org_id, project_id, task_id = await _resolve_task_path(input)
    content, mime_type, filename = await arc_todo_client.download(
        f"/organizations/{org_id}/projects/{project_id}/tasks/{task_id}"
        f"/evidence/{input.evidence_id}/download",
    )
    mime = (mime_type or "application/octet-stream").split(";")[0].strip()
    if mime.startswith("video/"):
        meta: dict[str, Any] = {
            "id": input.evidence_id,
            "filename": filename,
            "mimeType": mime,
            "sizeBytes": len(content),
            "viewable": False,
        }
        return [TextContent(type="text", text=arc_todo_client.format_result(meta))]
    b64 = base64.b64encode(content).decode("ascii")
    meta = {
        "id": input.evidence_id,
        "filename": filename,
        "mimeType": mime,
        "sizeBytes": len(content),
    }
    if not mime.startswith("image/"):
        meta["contentBase64"] = b64
    parts: list[Any] = [TextContent(type="text", text=arc_todo_client.format_result(meta))]
    if mime.startswith("image/"):
        parts.append(ImageContent(type="image", data=b64, mimeType=mime))
    return parts


@register_tool(
    key="list_task_logs",
    group="tasks",
    display_name="List task logs",
    description=(
        "List QA session log JSON files on a task (console warn/error and "
        "failed HTTP from extension bug capture; not screenshots). "
        "Metadata includes checklistItemId when scoped to a checklist step. "
        "Use download_task_logs for capture.events. "
        "Supports friendly task IDs. Pass arc_todo_token on Grok HTTP calls."
    ),
    sort_order=30,
    input_model=OptionalTaskScopeInput,
)
async def list_task_logs(input: OptionalTaskScopeInput) -> str:
    org_id, project_id, task_id = await _resolve_task_path(input)
    data = await arc_todo_client.request(
        "GET",
        f"/organizations/{org_id}/projects/{project_id}/tasks/{task_id}/logs",
    )
    return arc_todo_client.format_result(data)


@register_tool(
    key="download_task_logs",
    group="tasks",
    display_name="Download task logs",
    description=(
        "Download one QA session log. Returns JSON with content.capture.events "
        "(kind console|network: level/message/stack or method/status/url). "
        "Call list_task_logs first for log_id. Not image evidence — use "
        "download_task_evidence for screenshots/clips. "
        "Supports friendly task IDs. Pass arc_todo_token on Grok HTTP calls."
    ),
    sort_order=31,
    input_model=DownloadTaskLogInput,
)
async def download_task_logs(input: DownloadTaskLogInput) -> list[Any]:
    org_id, project_id, task_id = await _resolve_task_path(input)
    content, mime_type, filename = await arc_todo_client.download(
        f"/organizations/{org_id}/projects/{project_id}/tasks/{task_id}"
        f"/logs/{input.log_id}/download",
    )
    mime = (mime_type or "application/json").split(";")[0].strip()
    meta: dict[str, Any] = {
        "id": input.log_id,
        "filename": filename,
        "mimeType": mime,
        "sizeBytes": len(content),
    }
    try:
        meta["content"] = json.loads(content.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        meta["contentBase64"] = base64.b64encode(content).decode("ascii")
    return [TextContent(type="text", text=arc_todo_client.format_result(meta))]


@register_tool(
    key="list_task_history",
    group="tasks",
    display_name="List task history",
    description=(
        "List field-change history for a task (title, description, dueDate, isBug, bugReason). "
        "Use only when is_bug is true or the user asked. Supports friendly task IDs."
    ),
    sort_order=32,
    input_model=OptionalTaskScopeInput,
)
async def list_task_history(input: OptionalTaskScopeInput) -> str:
    org_id, project_id, task_id = await _resolve_task_path(input)
    data = await arc_todo_client.request(
        "GET",
        f"/organizations/{org_id}/projects/{project_id}/tasks/{task_id}/history",
    )
    return arc_todo_client.format_result(data)


@register_tool(
    key="get_task_bug_flag",
    group="tasks",
    display_name="Get task bug flag",
    description=(
        "Check whether a Grok bug-flag dossier already exists for this task. "
        "Returns { flag: null } when none. Admin analytics only; never shown on the board. "
        "Friendly IDs like #arc-296 work. Pass arc_todo_token on Grok HTTP calls."
    ),
    sort_order=33,
    input_model=GetTaskBugFlagInput,
)
async def get_task_bug_flag(input: GetTaskBugFlagInput) -> str:
    _, _, task_id = await _resolve_task_path(input)
    data = await arc_todo_client.request(
        "GET",
        f"/analytics/bug-flags/task/{task_id}",
    )
    return arc_todo_client.format_result(data)


@register_tool(
    key="create_task_bug_flag",
    group="tasks",
    display_name="Create task bug flag",
    description=(
        "File a Grok bug-report dossier on a task (primary REAL_DEFECT | "
        "INSUFFICIENT_EVIDENCE; secondary regression, not_deployed, missing_evidence, "
        "missing_repro; motivo; evidence; task_score 1-10; flag_score 1-10). "
        "Stored for admin Analytics only. "
        "Friendly IDs like #arc-296. Pass arc_todo_token on Grok HTTP calls."
    ),
    sort_order=34,
    input_model=CreateTaskBugFlagInput,
)
async def create_task_bug_flag(input: CreateTaskBugFlagInput) -> str:
    _, _, task_id = await _resolve_task_path(input)
    body: dict[str, Any] = {
        "taskId": task_id,
        "primary": input.primary,
        "motivo": input.motivo,
        "taskScore": input.task_score,
        "flagScore": input.flag_score,
    }
    if input.secondary is not None:
        body["secondary"] = input.secondary
    if input.evidence is not None:
        body["evidence"] = input.evidence
    data = await arc_todo_client.request(
        "POST",
        "/analytics/bug-flags",
        json_body=body,
    )
    return arc_todo_client.format_result(data)


def _diagrams_collection_path(organization_id: str, project_id: str) -> str:
    return f"/organizations/{organization_id}/projects/{project_id}/diagrams"


def _diagram_path(organization_id: str, project_id: str, diagram_id: str) -> str:
    return f"{_diagrams_collection_path(organization_id, project_id)}/{diagram_id}"


@register_tool(
    key="list_project_diagrams",
    group="diagrams",
    display_name="List project diagrams",
    description="List Excalidraw diagrams for a project (id, title, thumbnail, timestamps).",
    sort_order=50,
    input_model=ListProjectDiagramsInput,
)
async def list_project_diagrams(input: ListProjectDiagramsInput) -> str:
    data = await arc_todo_client.request(
        "GET",
        _diagrams_collection_path(input.organization_id, input.project_id),
    )
    return arc_todo_client.format_result(data)


@register_tool(
    key="get_project_diagram",
    group="diagrams",
    display_name="Get project diagram",
    description="Fetch one project diagram including Excalidraw scene_json.",
    sort_order=51,
    input_model=GetProjectDiagramInput,
)
async def get_project_diagram(input: GetProjectDiagramInput) -> str:
    data = await arc_todo_client.request(
        "GET",
        _diagram_path(input.organization_id, input.project_id, input.diagram_id),
    )
    return arc_todo_client.format_result(data)


@register_tool(
    key="create_project_diagram",
    group="diagrams",
    display_name="Create project diagram",
    description="Create a project Excalidraw diagram with a title and optional scene_json.",
    sort_order=52,
    input_model=CreateProjectDiagramInput,
)
async def create_project_diagram(input: CreateProjectDiagramInput) -> str:
    body: dict[str, Any] = {"title": input.title}
    if input.scene_json is not None:
        body["sceneJson"] = input.scene_json
    if input.thumbnail is not None:
        body["thumbnail"] = input.thumbnail
    data = await arc_todo_client.request(
        "POST",
        _diagrams_collection_path(input.organization_id, input.project_id),
        json_body=body,
    )
    return arc_todo_client.format_result(data)


@register_tool(
    key="update_project_diagram",
    group="diagrams",
    display_name="Update project diagram",
    description="Update a project diagram title and/or Excalidraw scene_json.",
    sort_order=53,
    input_model=UpdateProjectDiagramInput,
)
async def update_project_diagram(input: UpdateProjectDiagramInput) -> str:
    body = {
        k: v
        for k, v in {
            "title": input.title,
            "sceneJson": input.scene_json,
            "thumbnail": input.thumbnail,
        }.items()
        if v is not None
    }
    data = await arc_todo_client.request(
        "PATCH",
        _diagram_path(input.organization_id, input.project_id, input.diagram_id),
        json_body=body,
    )
    return arc_todo_client.format_result(data)


@register_tool(
    key="delete_project_diagram",
    group="diagrams",
    display_name="Delete project diagram",
    description="Delete a project Excalidraw diagram.",
    sort_order=54,
    input_model=GetProjectDiagramInput,
)
async def delete_project_diagram(input: GetProjectDiagramInput) -> str:
    await arc_todo_client.request(
        "DELETE",
        _diagram_path(input.organization_id, input.project_id, input.diagram_id),
    )
    return '{"deleted": true}'


def _qa_info_path(organization_id: str, project_id: str) -> str:
    return f"/organizations/{organization_id}/projects/{project_id}/qa-info"


@register_tool(
    key="get_project_qa_info",
    group="qa",
    display_name="Get project QA info",
    description="Fetch the project QA info profile (environments, test users, notes). Empty when none is saved yet.",
    sort_order=80,
    input_model=GetProjectQaInfoInput,
)
async def get_project_qa_info(input: GetProjectQaInfoInput) -> str:
    data = await arc_todo_client.request(
        "GET",
        _qa_info_path(input.organization_id, input.project_id),
    )
    return arc_todo_client.format_result(data)


@register_tool(
    key="update_project_qa_info",
    group="qa",
    display_name="Update project QA info",
    description="Create or replace the project QA info profile. Omit a field to keep the current value. No password field.",
    sort_order=81,
    input_model=UpdateProjectQaInfoInput,
)
async def update_project_qa_info(input: UpdateProjectQaInfoInput) -> str:
    body: dict[str, Any] = {}
    if input.environments is not None:
        body["environments"] = [
            {
                key: value
                for key, value in {
                    "name": item.name,
                    "url": item.url,
                    "notes": item.notes,
                }.items()
                if value is not None
            }
            for item in input.environments
        ]
    if input.users is not None:
        body["users"] = [
            {
                key: value
                for key, value in {
                    "label": item.label,
                    "email": item.email,
                    "howToSignIn": item.how_to_sign_in,
                    "notes": item.notes,
                }.items()
                if value is not None
            }
            for item in input.users
        ]
    if input.notes is not None:
        body["notes"] = input.notes
    data = await arc_todo_client.request(
        "PUT",
        _qa_info_path(input.organization_id, input.project_id),
        json_body=body,
    )
    return arc_todo_client.format_result(data)


def _wireframes_collection_path(organization_id: str, project_id: str) -> str:
    return f"/organizations/{organization_id}/projects/{project_id}/wireframes"


def _wireframe_path(
    organization_id: str, project_id: str, wireframe_id: str
) -> str:
    return f"{_wireframes_collection_path(organization_id, project_id)}/{wireframe_id}"


@register_tool(
    key="list_project_wireframes",
    group="wireframes",
    display_name="List project wireframes",
    description="List HTML wireframe prototypes for a project (id, title, timestamps; omits html).",
    sort_order=60,
    input_model=ListProjectWireframesInput,
)
async def list_project_wireframes(input: ListProjectWireframesInput) -> str:
    data = await arc_todo_client.request(
        "GET",
        _wireframes_collection_path(input.organization_id, input.project_id),
    )
    return arc_todo_client.format_result(data)


@register_tool(
    key="get_project_wireframe",
    group="wireframes",
    display_name="Get project wireframe",
    description="Fetch one project wireframe including the HTML document.",
    sort_order=61,
    input_model=GetProjectWireframeInput,
)
async def get_project_wireframe(input: GetProjectWireframeInput) -> str:
    data = await arc_todo_client.request(
        "GET",
        _wireframe_path(
            input.organization_id, input.project_id, input.wireframe_id
        ),
    )
    return arc_todo_client.format_result(data)


@register_tool(
    key="create_project_wireframe",
    group="wireframes",
    display_name="Create project wireframe",
    description="Create a project HTML wireframe with a title and optional html document.",
    sort_order=62,
    input_model=CreateProjectWireframeInput,
)
async def create_project_wireframe(input: CreateProjectWireframeInput) -> str:
    body: dict[str, Any] = {"title": input.title}
    if input.html is not None:
        body["html"] = input.html
    data = await arc_todo_client.request(
        "POST",
        _wireframes_collection_path(input.organization_id, input.project_id),
        json_body=body,
    )
    return arc_todo_client.format_result(data)


@register_tool(
    key="update_project_wireframe",
    group="wireframes",
    display_name="Update project wireframe",
    description="Update a project wireframe title and/or HTML document.",
    sort_order=63,
    input_model=UpdateProjectWireframeInput,
)
async def update_project_wireframe(input: UpdateProjectWireframeInput) -> str:
    body = {
        k: v
        for k, v in {
            "title": input.title,
            "html": input.html,
        }.items()
        if v is not None
    }
    data = await arc_todo_client.request(
        "PATCH",
        _wireframe_path(
            input.organization_id, input.project_id, input.wireframe_id
        ),
        json_body=body,
    )
    return arc_todo_client.format_result(data)


@register_tool(
    key="delete_project_wireframe",
    group="wireframes",
    display_name="Delete project wireframe",
    description="Delete a project HTML wireframe.",
    sort_order=64,
    input_model=GetProjectWireframeInput,
)
async def delete_project_wireframe(input: GetProjectWireframeInput) -> str:
    await arc_todo_client.request(
        "DELETE",
        _wireframe_path(
            input.organization_id, input.project_id, input.wireframe_id
        ),
    )
    return '{"deleted": true}'


def _design_system_path(organization_id: str, project_id: str) -> str:
    return f"/organizations/{organization_id}/projects/{project_id}/design-system"


def _design_board_path(organization_id: str, project_id: str, board_id: str) -> str:
    return f"{_design_system_path(organization_id, project_id)}/boards/{board_id}"


def _only_set(values: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in values.items() if v is not None}


@register_tool(
    key="get_design_system",
    group="design_system",
    display_name="Get design system",
    description="Fetch the project's Design system (title, breakpoints, tokens_css, base_css) or null when none exists.",
    sort_order=200,
    input_model=GetDesignSystemInput,
)
async def get_design_system(input: GetDesignSystemInput) -> str:
    data = await arc_todo_client.request(
        "GET", _design_system_path(input.organization_id, input.project_id)
    )
    return arc_todo_client.format_result(data)


@register_tool(
    key="upsert_design_system",
    group="design_system",
    display_name="Upsert design system",
    description="Create or update the project's Design system: title, breakpoints (1-8 widths, 240-3840), shared tokens_css and base_css.",
    sort_order=201,
    input_model=UpsertDesignSystemInput,
)
async def upsert_design_system(input: UpsertDesignSystemInput) -> str:
    body = _only_set(
        {
            "title": input.title,
            "breakpoints": input.breakpoints,
            "tokens_css": input.tokens_css,
            "base_css": input.base_css,
        }
    )
    data = await arc_todo_client.request(
        "PUT",
        _design_system_path(input.organization_id, input.project_id),
        json_body=body,
    )
    return arc_todo_client.format_result(data)


@register_tool(
    key="list_design_boards",
    group="design_system",
    display_name="List design boards",
    description="List component and page boards of the Design system (omits html); optional kind filter.",
    sort_order=202,
    input_model=ListDesignBoardsInput,
)
async def list_design_boards(input: ListDesignBoardsInput) -> str:
    data = await arc_todo_client.request(
        "GET", f"{_design_system_path(input.organization_id, input.project_id)}/boards"
    )
    if input.kind is not None and isinstance(data, list):
        data = [b for b in data if b.get("kind") == input.kind]
    return arc_todo_client.format_result(data)


@register_tool(
    key="get_design_board",
    group="design_system",
    display_name="Get design board",
    description="Fetch one design board including its html. Component boards hold <template data-variant=\"...\">; pages use <arc-c name=\"<slug>\" variant=\"...\"></arc-c> and link with href=\"#page-<slug>\".",
    sort_order=203,
    input_model=GetDesignBoardInput,
)
async def get_design_board(input: GetDesignBoardInput) -> str:
    data = await arc_todo_client.request(
        "GET",
        _design_board_path(input.organization_id, input.project_id, input.board_id),
    )
    return arc_todo_client.format_result(data)


@register_tool(
    key="create_design_board",
    group="design_system",
    display_name="Create design board",
    description="Create a component or page board. Components hold <template data-variant=\"...\"> blocks; pages reference them with <arc-c name=\"<slug>\" variant=\"...\"></arc-c> and link with href=\"#page-<slug>\". Pages need status live|planned.",
    sort_order=204,
    input_model=CreateDesignBoardInput,
)
async def create_design_board(input: CreateDesignBoardInput) -> str:
    body = _only_set(
        {
            "kind": input.kind,
            "name": input.name,
            "slug": input.slug,
            "html": input.html,
            "sort_order": input.sort_order,
            "status": input.status,
            "task_id": input.task_id,
        }
    )
    data = await arc_todo_client.request(
        "POST",
        f"{_design_system_path(input.organization_id, input.project_id)}/boards",
        json_body=body,
    )
    return arc_todo_client.format_result(data)


@register_tool(
    key="update_design_board",
    group="design_system",
    display_name="Update design board",
    description="Update a design board (only provided fields are sent). Updating html keeps the previous version in History. Markup: <template data-variant> in components, <arc-c name variant> and href=\"#page-<slug>\" in pages.",
    sort_order=205,
    input_model=UpdateDesignBoardInput,
)
async def update_design_board(input: UpdateDesignBoardInput) -> str:
    body = _only_set(
        {
            "name": input.name,
            "slug": input.slug,
            "html": input.html,
            "sort_order": input.sort_order,
            "status": input.status,
            "task_id": input.task_id,
        }
    )
    data = await arc_todo_client.request(
        "PATCH",
        _design_board_path(input.organization_id, input.project_id, input.board_id),
        json_body=body,
    )
    return arc_todo_client.format_result(data)


@register_tool(
    key="delete_design_board",
    group="design_system",
    display_name="Delete design board",
    description="Delete a design board with its history and comments.",
    sort_order=206,
    input_model=DeleteDesignBoardInput,
)
async def delete_design_board(input: DeleteDesignBoardInput) -> str:
    await arc_todo_client.request(
        "DELETE",
        _design_board_path(input.organization_id, input.project_id, input.board_id),
    )
    return '{"deleted": true}'


@register_tool(
    key="list_design_comments",
    group="design_system",
    display_name="List design comments",
    description="List pinned design comments (board, breakpoint, position, body); defaults to open ones, optionally for one board.",
    sort_order=207,
    input_model=ListDesignCommentsInput,
)
async def list_design_comments(input: ListDesignCommentsInput) -> str:
    params = _only_set({"boardId": input.board_id, "status": input.status})
    data = await arc_todo_client.request(
        "GET",
        f"{_design_system_path(input.organization_id, input.project_id)}/comments",
        params=params,
    )
    return arc_todo_client.format_result(data)


@register_tool(
    key="resolve_design_comment",
    group="design_system",
    display_name="Resolve design comment",
    description="Resolve a pinned design comment with a required reply (resolution_note) shown on the comment.",
    sort_order=208,
    input_model=ResolveDesignCommentInput,
)
async def resolve_design_comment(input: ResolveDesignCommentInput) -> str:
    data = await arc_todo_client.request(
        "PATCH",
        f"{_design_system_path(input.organization_id, input.project_id)}/comments/{input.comment_id}",
        json_body={"status": "resolved", "resolution_note": input.resolution_note},
    )
    return arc_todo_client.format_result(data)


def _name_sessions_collection_path() -> str:
    return "/name-sessions"


def _name_session_path(name_session_id: str) -> str:
    return f"{_name_sessions_collection_path()}/{name_session_id}"


@register_tool(
    key="list_project_name_sessions",
    group="names",
    display_name="List project name sessions",
    description="List naming sessions (id, title, recommendedName, candidateCount, timestamps; omits bulky candidates). Not scoped to a project.",
    sort_order=70,
    input_model=CallerTokenInput,
)
async def list_project_name_sessions(_input: CallerTokenInput) -> str:
    data = await arc_todo_client.request(
        "GET",
        _name_sessions_collection_path(),
    )
    return arc_todo_client.format_result(data)


@register_tool(
    key="get_name_session",
    group="names",
    display_name="Get name session",
    description="Fetch one naming session including product description, lanes, candidates, evidence, and recommendation.",
    sort_order=71,
    input_model=GetNameSessionInput,
)
async def get_name_session(input: GetNameSessionInput) -> str:
    data = await arc_todo_client.request(
        "GET",
        _name_session_path(input.name_session_id),
    )
    return arc_todo_client.format_result(data)


@register_tool(
    key="update_name_session",
    group="names",
    display_name="Update name session",
    description="Update naming session title, goal, or product description.",
    sort_order=73,
    input_model=UpdateNameSessionInput,
)
async def update_name_session(input: UpdateNameSessionInput) -> str:
    body = {
        k: v
        for k, v in {
            "title": input.title,
            "namingGoal": input.naming_goal,
            "productDescription": input.product_description,
        }.items()
        if v is not None
    }
    data = await arc_todo_client.request(
        "PATCH",
        _name_session_path(input.name_session_id),
        json_body=body,
    )
    return arc_todo_client.format_result(data)


@register_tool(
    key="add_name_candidates",
    group="names",
    display_name="Add name candidates",
    description="Add up to 20 name candidates to a session. Source is recorded as MCP. Do not claim trademark or legal clearance.",
    sort_order=74,
    input_model=AddNameCandidatesInput,
)
async def add_name_candidates(input: AddNameCandidatesInput) -> str:
    body = {
        "source": "mcp",
        "candidates": [
            {
                k: v
                for k, v in {
                    "name": item.name,
                    "family": item.family,
                    "laneId": item.lane,
                    "rationale": item.rationale,
                }.items()
                if v is not None
            }
            for item in input.candidates
        ],
    }
    data = await arc_todo_client.request(
        "POST",
        f"{_name_session_path(input.name_session_id)}/candidates",
        json_body=body,
    )
    return arc_todo_client.format_result(data)


@register_tool(
    key="check_name_candidate",
    group="names",
    display_name="Check name candidate",
    description="Run DNS/RDAP checks for a candidate. Does not register or buy a domain.",
    sort_order=75,
    input_model=CheckNameCandidateInput,
)
async def check_name_candidate(input: CheckNameCandidateInput) -> str:
    session = await arc_todo_client.request(
        "GET",
        _name_session_path(input.name_session_id),
    )
    candidates = session.get("candidates") if isinstance(session, dict) else None
    name = None
    if isinstance(candidates, list):
        for item in candidates:
            if isinstance(item, dict) and item.get("id") == input.candidate_id:
                name = item.get("name")
                break
    if not name:
        return '{"error": "Candidate not found"}'
    data = await arc_todo_client.request(
        "POST",
        f"{_name_session_path(input.name_session_id)}/check",
        json_body={"name": name},
    )
    return arc_todo_client.format_result(data)


@register_tool(
    key="recommend_name_candidate",
    group="names",
    display_name="Recommend name candidate",
    description="Recommend a candidate with a decision note. Never claim trademark or legal clearance.",
    sort_order=76,
    input_model=RecommendNameCandidateInput,
)
async def recommend_name_candidate(input: RecommendNameCandidateInput) -> str:
    data = await arc_todo_client.request(
        "POST",
        f"{_name_session_path(input.name_session_id)}/recommend",
        json_body={
            "candidateId": input.candidate_id,
            "decisionNote": input.decision_note,
        },
    )
    return arc_todo_client.format_result(data)


def _seo_sites_collection_path(organization_id: str, project_id: str) -> str:
    return f"/organizations/{organization_id}/projects/{project_id}/seo-sites"


def _seo_site_path(organization_id: str, project_id: str, site_id: str) -> str:
    return f"{_seo_sites_collection_path(organization_id, project_id)}/{site_id}"


@register_tool(
    key="list_project_seo_sites",
    group="seo",
    display_name="List project SEO sites",
    description="List SEO sites for a project (hostname, title, gscConnected). Never returns Search Console tokens.",
    sort_order=90,
    input_model=ListProjectSeoSitesInput,
)
async def list_project_seo_sites(input: ListProjectSeoSitesInput) -> str:
    data = await arc_todo_client.request(
        "GET",
        _seo_sites_collection_path(input.organization_id, input.project_id),
    )
    return arc_todo_client.format_result(data)


@register_tool(
    key="get_seo_site",
    group="seo",
    display_name="Get SEO site",
    description="Fetch one project SEO site. Never returns the Search Console refresh token.",
    sort_order=91,
    input_model=GetSeoSiteInput,
)
async def get_seo_site(input: GetSeoSiteInput) -> str:
    data = await arc_todo_client.request(
        "GET",
        _seo_site_path(input.organization_id, input.project_id, input.site_id),
    )
    return arc_todo_client.format_result(data)


@register_tool(
    key="create_seo_site",
    group="seo",
    display_name="Create SEO site",
    description="Create a project SEO site from a public hostname. Empty or private addresses are refused.",
    sort_order=92,
    input_model=CreateSeoSiteInput,
)
async def create_seo_site(input: CreateSeoSiteInput) -> str:
    body: dict[str, Any] = {"hostname": input.hostname}
    if input.title is not None:
        body["title"] = input.title
    data = await arc_todo_client.request(
        "POST",
        _seo_sites_collection_path(input.organization_id, input.project_id),
        json_body=body,
    )
    return arc_todo_client.format_result(data)


@register_tool(
    key="run_seo_audit",
    group="seo",
    display_name="Run SEO audit",
    description="Enqueue a same-host crawl plus homepage Lighthouse for a SEO site. Returns a run id to poll.",
    sort_order=93,
    input_model=RunSeoAuditInput,
)
async def run_seo_audit(input: RunSeoAuditInput) -> str:
    data = await arc_todo_client.request(
        "POST",
        f"{_seo_site_path(input.organization_id, input.project_id, input.site_id)}/audit",
    )
    return arc_todo_client.format_result(data)


@register_tool(
    key="list_seo_keywords",
    group="seo",
    display_name="List SEO keywords",
    description="Fetch Search Console queries and pages for a connected site. Returns the not-connected error when disconnected.",
    sort_order=94,
    input_model=ListSeoKeywordsInput,
)
async def list_seo_keywords(input: ListSeoKeywordsInput) -> str:
    data = await arc_todo_client.request(
        "POST",
        f"{_seo_site_path(input.organization_id, input.project_id, input.site_id)}/keywords",
        json_body={},
    )
    return arc_todo_client.format_result(data)
