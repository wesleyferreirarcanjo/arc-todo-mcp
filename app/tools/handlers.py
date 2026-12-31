from __future__ import annotations

import base64
import json
from typing import Any

from mcp.types import ImageContent, TextContent

from app.arc_todo_client import arc_todo_client
from app.board_scope import last_board, remember_board, resolve_board_scope
from app.caller_auth import normalize_caller_token, require_caller_token
from app.goal_link import link_goal
from app.task_id_resolver import is_uuid, resolve_task_scope
from app.task_include import normalize_include, project_payload
from app.tool_registry import (
    VERIFICATION_ENABLED,
    AddTaskCommentInput,
    ApplyDesignOpsInput,
    CreateDesignInput,
    CreateDesignPageInput,
    DesignPageInput,
    DesignProjectInput,
    ListDesignPagesInput,
    UpdateDesignOrganizationInput,
    ReplyDesignCommentInput,
    RenameDesignPageInput,
    SaveDesignVersionInput,
    PairDesignReviewInput,
    DesignReviewSessionInput,
    GetDesignReviewRequestsInput,
    ProposeDesignReviewInput,
    SetDesignReviewStatusInput,
    UploadDesignFontInput,
    UploadDesignImageInput,
    ListDesignCommentsInput,
    ResolveDesignCommentInput,
    CreateTaskBugFlagInput,
    GetTaskBugFlagInput,
    CreateOrganizationInput,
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
    ListProjectDiagramsInput,
    ListDesignComponentsInput,
    ListProjectWireframesInput,
    ProjectWireframeScopeInput,
    PublishSkillInventoryInput,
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
    GetTestLoginInput,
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
    key="publish_skill_inventory",
    group="context",
    display_name="Publish private skill inventory",
    description="Save a v1 snapshot of skills, servers and tools for the signed-in user.",
    sort_order=9,
    input_model=PublishSkillInventoryInput,
)
async def publish_skill_inventory(input: PublishSkillInventoryInput) -> str:
    require_caller_token()
    data = await arc_todo_client.request(
        "POST", "/skill-library/snapshots",
        json_body=input.model_dump(mode="json", exclude_none=True, exclude={"arc_todo_token"}),
    )
    return arc_todo_client.format_result(data)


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
    if VERIFICATION_ENABLED and input.verification_plan_version is not None:
        body["verificationPlanVersion"] = input.verification_plan_version
    if VERIFICATION_ENABLED and input.verification_outcomes is not None:
        if input.verification_plan_version is None:
            raise ValueError("verification_outcomes requires verification_plan_version")
        body["verificationOutcomes"] = [item.model_dump(exclude_none=True) for item in input.verification_outcomes]
        if isinstance(input, UpdateTaskInput) and any(item.reviewIntent for item in input.verification_outcomes):
            if input.test_description is not None or input.qa_checklist_state is not None:
                raise ValueError("Draft review separately from legacy checklist changes")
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
        body["metadata"] = input.metadata.model_dump(exclude_unset=True)
    if isinstance(input, UpdateTaskInput):
        if input.is_bug is not None:
            body["isBug"] = input.is_bug
        if input.bug_reason is not None:
            body["bugReason"] = input.bug_reason
        if input.re_report is not None:
            body["reReport"] = input.re_report
        if input.qa_checklist_state is not None:
            body["qaChecklistState"] = input.qa_checklist_state
    return body


@register_tool(
    key="list_tasks",
    group="tasks",
    display_name="List tasks",
    description=(
        "List tasks across projects with optional filters. For one project use list_project_tasks. Use q, limit and parents_only for duplicate checks."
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
        "List tasks in one project. Use status, q, limit and parents_only to avoid pulling the whole board."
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
    description="Fetch one task.",
    sort_order=22,
    input_model=GetTaskInput,
)
async def get_task(input: GetTaskInput) -> str:
    org_id, project_id, task_id = await _resolve_task_path(input)
    data = await arc_todo_client.request(
        "GET",
        f"/organizations/{org_id}/projects/{project_id}/tasks/{task_id}",
        params={"verificationPlanVersion": 1} if VERIFICATION_ENABLED and input.verification_plan_version else None,
    )
    include = normalize_include(input.include, "plan")
    return arc_todo_client.format_result(project_payload(data, include))


@register_tool(
    key="create_task",
    group="tasks",
    display_name="Create task",
    description="Create a task in a project. Optional parent_task_id creates a direct subtask. For goals use save_goals.",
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
    description="Change only a task's board status. Prefer this over update_task for column moves. For goals use save_goals.",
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
        "Update task fields (title, descriptions, bug flag, checklist). To change only status use move_task."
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
    description="List comments on a task. Use only when is_bug is true or the user asked.",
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
    description="Post a comment on a task.",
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
        "List screenshot/clip evidence on a task. Console and failed HTTP are in list_task_logs. Use when is_bug is true or the user asked."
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
        "Download one evidence file. Images return as viewable image content; videos return metadata only; other files include base64."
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
        "List QA session logs on a task (console warnings/errors and failed HTTP, not screenshots). checklistItemId is set when scoped to a checklist step."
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
        "Download one QA session log: content.capture.events (kind console|network). Get log_id from list_task_logs. For screenshots/clips use download_task_evidence."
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
        "List field-change history of a task (title, description, dueDate, isBug, bugReason). Use only when is_bug is true or the user asked."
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
    description="Get a task's Grok bug-flag dossier; { flag: null } when none. Admin analytics only.",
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
    description="File a Grok bug-report dossier on a task. Stored for admin Analytics only.",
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
    data = {**data, **await link_goal(input.goal_id, "diagram", data["id"])}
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
                    "kind": item.kind,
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
    if input.fakes is not None:
        body["fakes"] = [
            {
                key: value
                for key, value in {
                    "service": item.service,
                    "url": item.url,
                    "covers": item.covers,
                    "resetUrl": item.reset_url,
                }.items()
                if value is not None
            }
            for item in input.fakes
        ]
    if input.notes is not None:
        body["notes"] = input.notes
    data = await arc_todo_client.request(
        "PUT",
        _qa_info_path(input.organization_id, input.project_id),
        json_body=body,
    )
    return arc_todo_client.format_result(data)


@register_tool(
    key="get_test_login",
    group="qa",
    display_name="Get test login",
    description=(
        "Get one saved test login (url, username, password, how to sign in) for a test address. "
        "Every call is recorded. Never copy the password into a card, comment, log or picture."
    ),
    sort_order=82,
    input_model=GetTestLoginInput,
)
async def get_test_login(input: GetTestLoginInput) -> str:
    organization_id, project_id = await resolve_board_scope(
        arc_todo_client, project=input.project
    )
    path = _qa_info_path(organization_id, project_id)
    info = await arc_todo_client.request("GET", path)
    environment, label = input.environment.strip(), input.label.strip()
    logins = info.get("logins") or []
    login = next(
        (i for i in logins if i["environment"] == environment and i["label"] == label),
        None,
    )
    if login is None:
        saved = ", ".join(f"{i['environment']}/{i['label']}" for i in logins) or "none"
        raise ValueError(
            f"No saved test login for {environment}/{label}. Saved (environment/label): {saved}."
        )
    secret = await arc_todo_client.request(
        "POST", f"{path}/logins/{login['id']}/read", json_body={"reason": "agent"}
    )
    how_to_sign_in = next(
        (u.get("howToSignIn") for u in info.get("users") or [] if u.get("label") == label),
        None,
    )
    return arc_todo_client.format_result(
        {
            "url": secret["url"],
            "username": secret["username"],
            "password": secret["password"],
            "how_to_sign_in": how_to_sign_in,
        }
    )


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
    description=(
        "Read a project wireframe. For edits use include=outline, then include=slice "
        "with q; neither returns the HTML document. Without include, returns the full HTML."
    ),
    sort_order=61,
    input_model=GetProjectWireframeInput,
)
async def get_project_wireframe(input: GetProjectWireframeInput) -> str:
    params = {
        k: v
        for k, v in {
            "include": input.include,
            "q": input.q,
            "start": input.start,
            "limit": input.limit,
        }.items()
        if v is not None
    }
    data = await arc_todo_client.request(
        "GET",
        _wireframe_path(
            input.organization_id, input.project_id, input.wireframe_id
        ),
        params=params or None,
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
    data = {**data, **await link_goal(input.goal_id, "wireframe", data["id"])}
    return arc_todo_client.format_result(data)


@register_tool(
    key="update_project_wireframe",
    group="wireframes",
    display_name="Update project wireframe",
    description=(
        "Update a project wireframe. Prefer base_revision + edits for changes: the reply "
        "is only id, revision, changed and length. A conflict means someone saved first: "
        "read again and retry, never overwrite with html."
    ),
    sort_order=63,
    input_model=UpdateProjectWireframeInput,
)
async def update_project_wireframe(input: UpdateProjectWireframeInput) -> str:
    body = {
        k: v
        for k, v in {
            "title": input.title,
            "html": input.html,
            "base_revision": input.base_revision,
            "edits": (
                [edit.model_dump() for edit in input.edits] if input.edits else None
            ),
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
    input_model=ProjectWireframeScopeInput,
)
async def delete_project_wireframe(input: ProjectWireframeScopeInput) -> str:
    await arc_todo_client.request(
        "DELETE",
        _wireframe_path(
            input.organization_id, input.project_id, input.wireframe_id
        ),
    )
    return '{"deleted": true}'


NODE_CONTRACT = (
    "Node contract: a page doc is {schema:1, nodes:[...]}. Every node needs id, type (board, rect, ellipse, text, image, group), name, x, y, w, h, rotation, opacity (0-1), visible, locked, fill ({color:#RRGGBB, opacity}|null), stroke ({color, width, style:solid|dashed}|null) and radius; on add the server fills missing base fields and ids. Only board and group hold children. Text needs text:{content, fontFamily, fontSize, fontWeight, lineHeight, letterSpacing, align, color, autoSize}; image needs image:{assetId, fit, position?}. Optional paint: gradient, boxShadow, blend (mix-blend-mode), filter, backdropFilter, clipPath, matrix [a,b,c,d], isolate. Optional text: italic, decoration {line, color?, style?, thickness?, offset?}, shadow, outline, features, variation, align justify, and runs [{text, ...style}] whose text joined equals content and restyles its parts. Update a field to null to clear it. Fonts: Figtree, Newsreader, System UI, Serif, Monospace, or any family added with upload_design_font. Writes need the page's current version and are rejected as a conflict if a person saved newer; a bad layer changes nothing. "
    "Motion (optional, boards only): motion:[{id, name, trigger:{kind:load|click|hover|focus|press|after, sourceId (layer) or motionId (after)}, "
    "duration ms, delay, stagger, iterations 1-100, direction normal|reverse|alternate, easing (linear|ease|ease-in|ease-out|ease-in-out|"
    "{type:cubic,x1,y1,x2,y2}|{type:spring,stiffness,damping,mass}), presetId?, tracks:[{id, targetId, property opacity|translate|scale|rotate|fill|visible, "
    "keyframes:[{offset 0-1 ascending, value, easing?}]}]}]; translate values are [x, y] px, fill #RRGGBB, visible true|false. Update replaces the whole motion list."
)


def _design_path(organization_id: str, project_id: str) -> str:
    return f"/organizations/{organization_id}/projects/{project_id}/design"


def _design_page_path(organization_id: str, project_id: str, page_id: str) -> str:
    return f"{_design_path(organization_id, project_id)}/pages/{page_id}"


@register_tool(
    key="get_design",
    group="design",
    display_name="Get design",
    description="Fetch the project's Design (stable id and title) or null when none exists.",
    sort_order=200,
    input_model=DesignProjectInput,
)
async def get_design(input: DesignProjectInput) -> str:
    data = await arc_todo_client.request(
        "GET", _design_path(input.organization_id, input.project_id)
    )
    return arc_todo_client.format_result(data)


@register_tool(
    key="create_design",
    group="design",
    display_name="Create design",
    description="Create the project's Design (with its Components page) or rename it; safe to call when it already exists.",
    sort_order=201,
    input_model=CreateDesignInput,
)
async def create_design(input: CreateDesignInput) -> str:
    body = {"title": input.title} if input.title is not None else {}
    data = await arc_todo_client.request(
        "PUT",
        _design_path(input.organization_id, input.project_id),
        json_body=body,
    )
    return arc_todo_client.format_result(data)


def _design_operands(input: DesignProjectInput) -> dict[str, Any]:
    return input.model_dump(mode="json", exclude=set(DesignProjectInput.model_fields), exclude_unset=True)


@register_tool(
    key="get_design_organization",
    group="design",
    display_name="Get design organization",
    description="List project Design folders (id, parent_id, name, sort_order) and tags (id, name, color).",
    sort_order=222,
    input_model=DesignProjectInput,
)
async def get_design_organization(input: DesignProjectInput) -> str:
    data = await arc_todo_client.request(
        "GET", f"{_design_path(input.organization_id, input.project_id)}/organization"
    )
    return arc_todo_client.format_result(data)


@register_tool(
    key="update_design_organization",
    group="design",
    display_name="Update design organization",
    description=(
        "Manage Design folders and tags, and file pages. Deleting a folder promotes its contents. organize_pages changes only the fields you pass for page_ids. Returns folders, tags and pages."
    ),
    sort_order=223,
    input_model=UpdateDesignOrganizationInput,
)
async def update_design_organization(input: UpdateDesignOrganizationInput) -> str:
    data = await arc_todo_client.request(
        "POST", f"{_design_path(input.organization_id, input.project_id)}/organization",
        json_body=_design_operands(input),
    )
    return arc_todo_client.format_result(data)


@register_tool(
    key="list_design_pages",
    group="design",
    display_name="List design pages",
    description=(
        "List page summaries: ids, version, timestamps, memberships, last agent edit and human review state. No filters = complete sync. Search covers page and folder names including descendants; ids within one filter are OR, filters combine with AND."
    ),
    sort_order=202,
    input_model=ListDesignPagesInput,
)
async def list_design_pages(input: ListDesignPagesInput) -> str:
    params = {
        key: ",".join(value) if isinstance(value, list) else value
        for key, value in _design_operands(input).items() if value is not None
    }
    data = await arc_todo_client.request(
        "GET", f"{_design_path(input.organization_id, input.project_id)}/pages", params=params or None
    )
    return arc_todo_client.format_result(data)


@register_tool(
    key="get_design_page",
    group="design",
    display_name="Get design page",
    description=(
        "Fetch one page's full element tree (doc) and version. Large: prefer get_design_outline. Node shape is described in apply_design_ops."
    ),
    sort_order=203,
    input_model=DesignPageInput,
)
async def get_design_page(input: DesignPageInput) -> str:
    data = await arc_todo_client.request(
        "GET",
        _design_page_path(input.organization_id, input.project_id, input.page_id),
    )
    return arc_todo_client.format_result(data)


@register_tool(
    key="create_design_page",
    group="design",
    display_name="Create design page",
    description="Create an empty screen page in the Design; returns its id, version and doc.",
    sort_order=204,
    input_model=CreateDesignPageInput,
)
async def create_design_page(input: CreateDesignPageInput) -> str:
    data = await arc_todo_client.request(
        "POST",
        f"{_design_path(input.organization_id, input.project_id)}/pages",
        json_body=_design_operands(input),
    )
    return arc_todo_client.format_result(data)


@register_tool(
    key="rename_design_page",
    group="design",
    display_name="Rename design page",
    description="Rename a Design page.",
    sort_order=205,
    input_model=RenameDesignPageInput,
)
async def rename_design_page(input: RenameDesignPageInput) -> str:
    data = await arc_todo_client.request(
        "PATCH",
        _design_page_path(input.organization_id, input.project_id, input.page_id),
        json_body={"name": input.name},
    )
    return arc_todo_client.format_result(data)


@register_tool(
    key="apply_design_ops",
    group="design",
    display_name="Apply design operations",
    description=(
        "Add, update, move or delete layers on a page in one all-or-nothing batch; returns the new version and created layer ids. "
        "Pass agent_name (your agent product name) and task_ref (the Arc Todo task id you are working on) so reviewers see who changed the page. "
        + NODE_CONTRACT
    ),
    sort_order=206,
    input_model=ApplyDesignOpsInput,
)
async def apply_design_ops(input: ApplyDesignOpsInput) -> str:
    data = await arc_todo_client.request(
        "POST",
        f"{_design_page_path(input.organization_id, input.project_id, input.page_id)}/ops",
        json_body={
            "base_version": input.base_version,
            "ops": input.ops,
            **{k: v for k in ("agent_name", "task_ref") if (v := getattr(input, k)) is not None},
        },
    )
    return arc_todo_client.format_result(data)


@register_tool(
    key="list_design_components",
    group="design",
    display_name="List design components",
    description="List the Design's components (main component ids and names) to place copies of them with apply_design_ops. Use include=summary to browse, then ids for the trees you need.",
    sort_order=207,
    input_model=ListDesignComponentsInput,
)
async def list_design_components(input: ListDesignComponentsInput) -> str:
    params: dict[str, Any] = {}
    if input.include:
        params["include"] = input.include
    if input.ids:
        params["ids"] = ",".join(input.ids)
    data = await arc_todo_client.request(
        "GET",
        f"{_design_path(input.organization_id, input.project_id)}/components",
        params=params or None,
    )
    if input.ids:
        found = {row["id"] for row in data}
        data = {
            "components": data,
            "missing_ids": [i for i in input.ids if i.lower() not in found],
        }
    return arc_todo_client.format_result(data)


@register_tool(
    key="upload_design_image",
    group="design",
    display_name="Upload design image",
    description="Upload a PNG, JPEG, WebP or GIF (base64, 20 MB max); returns the asset id to use as image.assetId in an image layer.",
    sort_order=208,
    input_model=UploadDesignImageInput,
)
async def upload_design_image(input: UploadDesignImageInput) -> str:
    data = await arc_todo_client.request(
        "POST",
        f"{_design_path(input.organization_id, input.project_id)}/assets/base64",
        json_body={
            "filename": input.filename,
            "mime": input.mime,
            "data_base64": input.data_base64,
        },
    )
    return arc_todo_client.format_result(data)


@register_tool(
    key="upload_design_font",
    group="design",
    display_name="Upload design font",
    description="Upload one font file of the project (WOFF2, WOFF, TTF or OTF, base64, about 1.4 MB max) so text layers can use its family name as fontFamily. Send each weight, style or alphabet file once; an identical face is reused.",
    sort_order=208,
    input_model=UploadDesignFontInput,
)
async def upload_design_font(input: UploadDesignFontInput) -> str:
    body = {
        "family": input.family,
        "weight": input.weight,
        "style": input.style,
        "data_base64": input.data_base64,
    }
    if input.unicode_range is not None:
        body["unicode_range"] = input.unicode_range
    data = await arc_todo_client.request(
        "POST",
        f"{_design_path(input.organization_id, input.project_id)}/fonts",
        json_body=body,
    )
    return arc_todo_client.format_result(data)


@register_tool(
    key="list_design_comments",
    group="design",
    display_name="List design comments",
    description="List pinned comment threads (board, position, body, replies); defaults to open ones, optionally for one page.",
    sort_order=209,
    input_model=ListDesignCommentsInput,
)
async def list_design_comments(input: ListDesignCommentsInput) -> str:
    params = {"status": input.status}
    if input.page_id is not None:
        params["pageId"] = input.page_id
    data = await arc_todo_client.request(
        "GET",
        f"{_design_path(input.organization_id, input.project_id)}/comments",
        params=params,
    )
    return arc_todo_client.format_result(data)


@register_tool(
    key="reply_design_comment",
    group="design",
    display_name="Reply to design comment",
    description="Reply on a comment thread.",
    sort_order=210,
    input_model=ReplyDesignCommentInput,
)
async def reply_design_comment(input: ReplyDesignCommentInput) -> str:
    data = await arc_todo_client.request(
        "POST",
        f"{_design_path(input.organization_id, input.project_id)}/comments/{input.comment_id}/replies",
        json_body={"body": input.body},
    )
    return arc_todo_client.format_result(data)


@register_tool(
    key="resolve_design_comment",
    group="design",
    display_name="Resolve design comment",
    description="Resolve a comment thread: posts the required note as a reply, then marks the thread resolved.",
    sort_order=211,
    input_model=ResolveDesignCommentInput,
)
async def resolve_design_comment(input: ResolveDesignCommentInput) -> str:
    base = f"{_design_path(input.organization_id, input.project_id)}/comments/{input.comment_id}"
    await arc_todo_client.request("POST", f"{base}/replies", json_body={"body": input.note})
    data = await arc_todo_client.request(
        "PATCH", base, json_body={"status": "resolved"}
    )
    return arc_todo_client.format_result(data)


@register_tool(
    key="save_design_version",
    group="design",
    display_name="Save design version",
    description="Save a named version of a page's current content in its History (call before a large rewrite).",
    sort_order=212,
    input_model=SaveDesignVersionInput,
)
async def save_design_version(input: SaveDesignVersionInput) -> str:
    data = await arc_todo_client.request(
        "POST",
        f"{_design_page_path(input.organization_id, input.project_id, input.page_id)}/versions",
        json_body={"name": input.name, "auto": False},
    )
    return arc_todo_client.format_result(data)


def _design_review_session_path(org: str, project: str, session_id: str) -> str:
    return f"{_design_path(org, project)}/review/sessions/{session_id}"


@register_tool(
    key="pair_design_review",
    group="design",
    display_name="Pair with design review",
    description=(
        "Join a designer's Review session with the single-use code from the Design editor. Covers every page of the design. Then wait with get_design_review_requests(wait=20) and answer with propose_design_review."
    ),
    sort_order=213,
    input_model=PairDesignReviewInput,
)
async def pair_design_review(input: PairDesignReviewInput) -> str:
    data = await arc_todo_client.request(
        "POST",
        f"{_design_path(input.organization_id, input.project_id)}/review/pair",
        json_body={"code": input.code, "agent_name": input.agent_name},
    )
    return arc_todo_client.format_result(data)


@register_tool(
    key="get_design_review_requests",
    group="design",
    display_name="Get design review requests",
    description=(
        "Pull the designer's requests (page, version, pinned layers, notes) and events saying which proposals were accepted or rejected. Pass after=<last cursor>. wait=<1-20> holds the call until something arrives; do not poll in a loop. 410 = designer disconnected."
    ),
    sort_order=214,
    input_model=GetDesignReviewRequestsInput,
)
async def get_design_review_requests(input: GetDesignReviewRequestsInput) -> str:
    data = await arc_todo_client.request(
        "GET",
        f"{_design_review_session_path(input.organization_id, input.project_id, input.session_id)}/requests",
        # The client timeout (60s) stays well above the 20s maximum wait.
        params={"after": input.after, "wait": input.wait},
    )
    return arc_todo_client.format_result(data)


@register_tool(
    key="propose_design_review",
    group="design",
    display_name="Propose design change",
    description=(
        "Send a temporary proposal to the paired designer, on page_id or else the page of request_id. Validated but never saved; the designer previews and accepts it. A stale base_version is a conflict. Nodes follow the apply_design_ops contract."
    ),
    sort_order=215,
    input_model=ProposeDesignReviewInput,
)
async def propose_design_review(input: ProposeDesignReviewInput) -> str:
    body: dict[str, Any] = {"label": input.label, "base_version": input.base_version, "ops": input.ops}
    if input.request_id is not None:
        body["request_id"] = input.request_id
    if input.page_id is not None:
        body["page_id"] = input.page_id
    if input.proposal_id is not None:
        body["proposal_id"] = input.proposal_id
    data = await arc_todo_client.request(
        "POST",
        f"{_design_review_session_path(input.organization_id, input.project_id, input.session_id)}/proposals",
        json_body=body,
    )
    return arc_todo_client.format_result(data)


@register_tool(
    key="set_design_review_status",
    group="design",
    display_name="Set design review status",
    description=(
        "Tell the paired designer your state: working while you handle a request, idle when done, with an optional message such as progress or a question for them."
    ),
    sort_order=217,
    input_model=SetDesignReviewStatusInput,
)
async def set_design_review_status(input: SetDesignReviewStatusInput) -> str:
    body: dict[str, Any] = {"state": input.state}
    if input.message is not None:
        body["message"] = input.message
    if input.request_id is not None:
        body["request_id"] = input.request_id
    data = await arc_todo_client.request(
        "POST",
        f"{_design_review_session_path(input.organization_id, input.project_id, input.session_id)}/status",
        json_body=body,
    )
    return arc_todo_client.format_result(data)


@register_tool(
    key="disconnect_design_review",
    group="design",
    display_name="Disconnect design review",
    description="Leave a paired review session. Pending requests are dropped and later proposals are refused.",
    sort_order=216,
    input_model=DesignReviewSessionInput,
)
async def disconnect_design_review(input: DesignReviewSessionInput) -> str:
    data = await arc_todo_client.request(
        "DELETE",
        _design_review_session_path(input.organization_id, input.project_id, input.session_id),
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
