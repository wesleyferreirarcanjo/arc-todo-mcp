from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Coroutine, Literal

from pydantic import BaseModel, Field, field_validator


@dataclass(frozen=True)
class ToolDefinition:
    key: str
    group: str
    display_name: str
    description: str
    default_enabled: bool
    sort_order: int
    input_model: type[BaseModel] | None
    handler: Callable[..., Coroutine[Any, Any, Any]]


MCP_TOOL_REGISTRY: list[ToolDefinition] = []


def register_tool(
    *,
    key: str,
    group: str,
    display_name: str,
    description: str,
    default_enabled: bool = True,
    sort_order: int = 0,
    input_model: type[BaseModel] | None = None,
) -> Callable[[Callable[..., Coroutine[Any, Any, Any]]], Callable[..., Coroutine[Any, Any, Any]]]:
    def decorator(
        handler: Callable[..., Coroutine[Any, Any, Any]],
    ) -> Callable[..., Coroutine[Any, Any, Any]]:
        MCP_TOOL_REGISTRY.append(
            ToolDefinition(
                key=key,
                group=group,
                display_name=display_name,
                description=description,
                default_enabled=default_enabled,
                sort_order=sort_order,
                input_model=input_model,
                handler=handler,
            )
        )
        return handler

    return decorator


def registry_entry_dict(tool: ToolDefinition) -> dict[str, Any]:
    return {
        "key": tool.key,
        "group": tool.group,
        "displayName": tool.display_name,
        "description": tool.description,
        "defaultEnabled": tool.default_enabled,
        "sortOrder": tool.sort_order,
    }


ARC_TODO_TOKEN_DESCRIPTION = (
    "Optional Arc Todo JWT when the HTTP connector drops Authorization "
    "(Grok/cloud). Same value as the arc_todo_token secret; Bearer prefix "
    "optional. Omit when mcp.json already sends Authorization."
)


class CallerTokenInput(BaseModel):
    arc_todo_token: str | None = Field(
        default=None,
        description=ARC_TODO_TOKEN_DESCRIPTION,
    )


class EmptyInput(CallerTokenInput):
    pass


class SetCallerAuthInput(CallerTokenInput):
    token: str = Field(
        description=(
            "Arc Todo JWT from the web app (localStorage arc_todo_token) or the "
            "arc_todo_token secret. Bearer prefix optional. Proves GET /auth/me; "
            "Grok must still pass arc_todo_token on each later tenant call."
        )
    )


class OrganizationIdInput(CallerTokenInput):
    organization_id: str = Field(description="Organization UUID")


class GetOrganizationInput(CallerTokenInput):
    organization_id: str = Field(description="Organization UUID")


class CreateOrganizationInput(CallerTokenInput):
    name: str = Field(description="Organization name")
    slug: str | None = Field(
        default=None,
        description="Optional lowercase slug with hyphens",
    )
    color: str | None = Field(
        default=None,
        description="Optional hex color (e.g. #737373)",
    )


class UpdateOrganizationInput(CallerTokenInput):
    organization_id: str = Field(description="Organization UUID")
    name: str | None = Field(default=None, description="Organization name")
    slug: str | None = Field(
        default=None,
        description="Optional lowercase slug with hyphens",
    )
    color: str | None = Field(
        default=None,
        description="Optional hex color (e.g. #737373)",
    )


class ListOrganizationMembersInput(CallerTokenInput):
    organization_id: str = Field(description="Organization UUID")


class CreateOrganizationUserInput(CallerTokenInput):
    organization_id: str = Field(description="Organization UUID")
    username: str
    password: str = Field(min_length=6)
    role: str | None = Field(
        default=None,
        description="owner | admin | member",
    )


class AddOrganizationMemberInput(CallerTokenInput):
    organization_id: str = Field(description="Organization UUID")
    username: str
    role: str | None = Field(
        default=None,
        description="owner | admin | member",
    )


class ListOrganizationActivityInput(CallerTokenInput):
    organization_id: str = Field(description="Organization UUID")
    user_id: str | None = Field(default=None, description="Filter by actor user UUID")
    limit: int | None = Field(default=None, ge=1, le=100)
    offset: int | None = Field(default=None, ge=0)


class ListProjectsInput(CallerTokenInput):
    organization_id: str = Field(description="Organization UUID")


class CreateProjectInput(CallerTokenInput):
    organization_id: str = Field(description="Organization UUID")
    name: str
    description: str | None = None
    color: str | None = Field(
        default=None,
        description="Optional hex color (e.g. #8778a3)",
    )


class GetProjectInput(CallerTokenInput):
    organization_id: str = Field(description="Organization UUID")
    project_id: str = Field(description="Project UUID")


class UpdateProjectInput(CallerTokenInput):
    organization_id: str = Field(description="Organization UUID")
    project_id: str = Field(description="Project UUID")
    name: str | None = Field(default=None, description="Project name")
    description: str | None = Field(default=None, description="Project description")
    color: str | None = Field(
        default=None,
        description="Optional hex color (e.g. #8778a3)",
    )


class ListTasksInput(CallerTokenInput):
    organization_id: str | None = Field(
        default=None,
        description="Organization UUID or slug. Omit to use the last board from this MCP session.",
    )
    project_id: str | None = Field(
        default=None,
        description="Project UUID, acronym (ski), slug, or name. Omit to use the last board.",
    )
    project: str | None = Field(
        default=None,
        description="Project acronym, slug, or name (e.g. ski, skill, cursor).",
    )
    status: str | None = Field(
        default=None,
        description="todo | in_progress | dev_test | qa_test | done",
    )
    criticity: str | None = Field(
        default=None,
        description="low | medium | high | critical",
    )
    parent_task_id: str | None = Field(
        default=None,
        description="Filter by parent task UUID or friendly ID",
    )
    category: str | None = Field(
        default=None,
        description="coding | meeting | design | marketing | other",
    )
    is_bug: bool | None = Field(
        default=None,
        description="Filter tasks flagged as bugs",
    )
    q: str | None = Field(
        default=None,
        description="Case-insensitive title substring. Use this for duplicate checks instead of listing the whole board.",
    )
    limit: int | None = Field(
        default=None,
        ge=1,
        le=200,
        description="Max rows to return (1-200).",
    )
    parents_only: bool | None = Field(
        default=None,
        description="If true, return only parent tasks (parentTaskId is null).",
    )
    include: str = Field(
        default="summary",
        description=(
            "summary | plan | qa | full. Default summary. "
            "summary=ids/flags/subtask stubs; plan=+business+planCode; "
            "qa=+testDescription+checklist+bug fields; full=all except duplicate description. "
            "List rows never nest project/organization objects."
        ),
    )


class ProjectTaskScopeInput(CallerTokenInput):
    organization_id: str
    project_id: str


class ListProjectTasksInput(CallerTokenInput):
    organization_id: str | None = Field(
        default=None,
        description="Organization UUID or slug. Optional when project is an acronym/slug or after get_task in this session.",
    )
    project_id: str | None = Field(
        default=None,
        description="Project UUID, acronym, slug, or name.",
    )
    project: str | None = Field(
        default=None,
        description="Project acronym, slug, or name (e.g. ski, skill, cursor).",
    )
    status: str | None = Field(
        default=None,
        description="todo | in_progress | dev_test | qa_test | done. Omit to include every status.",
    )
    q: str | None = Field(
        default=None,
        description="Case-insensitive title substring for duplicate checks.",
    )
    limit: int | None = Field(
        default=None,
        ge=1,
        le=200,
        description="Max rows to return (1-200).",
    )
    parents_only: bool | None = Field(
        default=None,
        description="If true, return only parent tasks (parentTaskId is null).",
    )
    include: str = Field(
        default="summary",
        description=(
            "summary | plan | qa | full. Default summary. "
            "summary=ids/flags/subtask stubs; plan=+business+planCode; "
            "qa=+testDescription+checklist+bug fields; full=all except duplicate description."
        ),
    )


class OptionalTaskScopeInput(CallerTokenInput):
    organization_id: str | None = Field(
        default=None,
        description=(
            "Organization UUID. Required when task_id is a UUID; "
            "omit for friendly IDs like arc-1 or #arc-1."
        ),
    )
    project_id: str | None = Field(
        default=None,
        description=(
            "Project UUID. Required when task_id is a UUID; "
            "omit for friendly IDs like arc-1 or #arc-1."
        ),
    )
    task_id: str = Field(
        description="Task UUID or friendly ID like arc-1 or #arc-1",
    )


class GetTaskInput(OptionalTaskScopeInput):
    include: str = Field(
        default="plan",
        description=(
            "summary | plan | qa | full. Default plan (business + plan/code, no QA essay). "
            "summary=ids/flags/subtask stubs; qa=+testDescription+checklist+bug fields; "
            "full=all except duplicate description."
        ),
    )


class AddTaskCommentInput(OptionalTaskScopeInput):
    body: str = Field(description="Comment text to post on the task")


class GetTaskBugFlagInput(OptionalTaskScopeInput):
    pass


class CreateTaskBugFlagInput(OptionalTaskScopeInput):
    primary: str = Field(
        description="REAL_DEFECT | INSUFFICIENT_EVIDENCE",
    )
    secondary: list[str] | None = Field(
        default=None,
        description=(
            "Optional tags: regression, not_deployed, missing_evidence, "
            "missing_repro. Repeat tags are stored once."
        ),
    )
    motivo: str = Field(
        description="Why this classification. Required. Not shown to members.",
    )
    evidence: str | None = Field(
        default=None,
        description=(
            "What evidence was reviewed (filenames, timestamps, checklist). "
            "Use a short note like 'sem evidência' when none exists."
        ),
    )
    task_score: int = Field(
        ge=1,
        le=10,
        description="1-10 rating of the task itself (clarity, completeness of the ticket).",
    )
    flag_score: int = Field(
        ge=1,
        le=10,
        description="1-10 rating of this bug report (evidence, repro, how well it was filed).",
    )


class DownloadTaskEvidenceInput(OptionalTaskScopeInput):
    evidence_id: str = Field(description="Task evidence (image/video) UUID")


class DownloadTaskLogInput(OptionalTaskScopeInput):
    log_id: str = Field(description="Task session log UUID")


class MoveTaskInput(OptionalTaskScopeInput):
    status: str = Field(
        description="todo | in_progress | dev_test | qa_test | done",
    )


class CreateTaskInput(CallerTokenInput):
    organization_id: str | None = Field(
        default=None,
        description="Organization UUID or slug. Optional when project is an acronym/slug.",
    )
    project_id: str | None = Field(
        default=None,
        description="Project UUID. Prefer `project` with an acronym or slug.",
    )
    project: str | None = Field(
        default=None,
        description="Project acronym, slug, or name (e.g. ski, skill, cursor). Preferred over UUIDs.",
    )
    title: str
    description: str | None = None
    business_description: str | None = Field(
        default=None,
        description="Business intent, scope, and acceptance criteria",
    )
    plan_code_description: str | None = Field(
        default=None,
        description="Technical execution plan for agents or developers",
    )
    test_description: str | None = Field(
        default=None,
        description="Verification steps for Dev Test, QA Test, and final checks",
    )
    status: str = "todo"
    criticity: str = "medium"
    due_date: str | None = None
    parent_task_id: str | None = Field(
        default=None,
        description="Parent task UUID or friendly ID for one-level subtasks",
    )
    category: str = Field(
        default="other",
        description="coding | meeting | design | marketing | other",
    )
    metadata: dict[str, Any] | None = Field(
        default=None,
        description=(
            "Structured metadata. For coding tasks: repositoryUrl, branch, commits, "
            "pullRequestUrl, deploymentUrl, implementationNotes"
        ),
    )
    is_bug: bool | None = Field(
        default=None,
        description=(
            "Report or solve a bug. true = mark as open bug (requires bug_reason, "
            "moves status to todo); false = mark bug solved."
        ),
    )
    bug_reason: str | None = Field(
        default=None,
        description="Required non-blank reason when reporting a bug (is_bug=true)",
    )
    qa_checklist_state: dict[str, Any] | None = Field(
        default=None,
        description=(
            "QA checklist state: checkedItemIds, buggedItemIds, buggedItemNotes"
        ),
    )
    include: str = Field(
        default="ack",
        description=(
            "Response shape: ack | summary | plan | qa | full. Default ack "
            "(id/title/status only)."
        ),
    )


class UpdateTaskInput(OptionalTaskScopeInput):
    title: str | None = None
    description: str | None = None
    business_description: str | None = Field(
        default=None,
        description="Business intent, scope, and acceptance criteria",
    )
    plan_code_description: str | None = Field(
        default=None,
        description="Technical execution plan for agents or developers",
    )
    test_description: str | None = Field(
        default=None,
        description="Verification steps for Dev Test, QA Test, and final checks",
    )
    status: str | None = None
    criticity: str | None = None
    due_date: str | None = None
    parent_task_id: str | None = Field(
        default=None,
        description="Parent task UUID or friendly ID; null detaches subtask",
    )
    category: str | None = Field(
        default=None,
        description="coding | meeting | design | marketing | other",
    )
    metadata: dict[str, Any] | None = Field(
        default=None,
        description=(
            "Structured metadata. For coding tasks: repositoryUrl, branch, commits, "
            "pullRequestUrl, deploymentUrl, implementationNotes"
        ),
    )
    is_bug: bool | None = Field(
        default=None,
        description=(
            "Report or solve a bug. true = mark as open bug (requires bug_reason, "
            "moves status to todo); false = mark bug solved."
        ),
    )
    bug_reason: str | None = Field(
        default=None,
        description="Required non-blank reason when reporting a bug (is_bug=true)",
    )
    qa_checklist_state: dict[str, Any] | None = Field(
        default=None,
        description=(
            "QA checklist state: checkedItemIds, buggedItemIds, buggedItemNotes"
        ),
    )
    include: str = Field(
        default="ack",
        description=(
            "Response shape: ack | summary | plan | qa | full. Default ack "
            "(id/title/status only). Do not use this tool to only change status — use move_task."
        ),
    )


class ListProjectDiagramsInput(CallerTokenInput):
    organization_id: str = Field(description="Organization UUID")
    project_id: str = Field(description="Project UUID")


class GetProjectDiagramInput(ListProjectDiagramsInput):
    diagram_id: str = Field(description="Project diagram UUID")


class CreateProjectDiagramInput(ListProjectDiagramsInput):
    title: str = Field(description="Diagram title (required, non-empty)")
    scene_json: dict[str, Any] | None = Field(
        default=None,
        description="Optional Excalidraw scene JSON (elements, appState, files)",
    )
    thumbnail: str | None = Field(
        default=None,
        description="Optional base64 data-URL thumbnail for list cards",
    )


class UpdateProjectDiagramInput(GetProjectDiagramInput):
    title: str | None = Field(default=None, description="New diagram title")
    scene_json: dict[str, Any] | None = Field(
        default=None,
        description="Excalidraw scene JSON (elements, appState, files)",
    )
    thumbnail: str | None = Field(
        default=None,
        description="Optional base64 data-URL thumbnail for list cards",
    )


class ListProjectWireframesInput(CallerTokenInput):
    organization_id: str = Field(description="Organization UUID")
    project_id: str = Field(description="Project UUID")


class GetProjectWireframeInput(ListProjectWireframesInput):
    wireframe_id: str = Field(description="Project wireframe UUID")


class CreateProjectWireframeInput(ListProjectWireframesInput):
    title: str = Field(description="Wireframe title (required, non-empty)")
    html: str | None = Field(
        default=None,
        description="Optional HTML document (inline CSS/JS; may contain several #page- sections). Omitted → two-screen starter.",
    )


class UpdateProjectWireframeInput(GetProjectWireframeInput):
    title: str | None = Field(default=None, description="New wireframe title")
    html: str | None = Field(
        default=None,
        description="HTML document (inline CSS/JS; may contain several #page- sections)",
    )


class GetDesignSystemInput(CallerTokenInput):
    organization_id: str = Field(description="Organization UUID")
    project_id: str = Field(description="Project UUID")


class UpsertDesignSystemInput(GetDesignSystemInput):
    title: str | None = Field(
        default=None, description="Design system title (defaults to the project name on create)"
    )
    breakpoints: list[int] | None = Field(
        default=None,
        description="1-8 viewport widths in px, each 240-3840 (default 375/768/1280/1440)",
    )
    tokens_css: str | None = Field(
        default=None, description="Shared token CSS (custom properties) injected into every board"
    )
    base_css: str | None = Field(
        default=None, description="Shared base CSS injected into every board"
    )


class ListDesignBoardsInput(GetDesignSystemInput):
    kind: Literal["component", "page"] | None = Field(
        default=None, description="Only return boards of this kind"
    )


class GetDesignBoardInput(GetDesignSystemInput):
    board_id: str = Field(description="Design board UUID")


class DeleteDesignBoardInput(GetDesignBoardInput):
    pass


class CreateDesignBoardInput(GetDesignSystemInput):
    kind: Literal["component", "page"] = Field(description="Board kind")
    name: str = Field(description="Board display name")
    slug: str = Field(description="Unique slug, ^[a-z0-9-]{1,64}$")
    html: str | None = Field(default=None, description="Board HTML")
    sort_order: int | None = Field(default=None, description="Sort order")
    status: Literal["live", "planned"] | None = Field(
        default=None, description="Required for pages (live|planned); omit for components"
    )
    task_id: str | None = Field(default=None, description="Optional linked Arc Todo task UUID")


class UpdateDesignBoardInput(GetDesignBoardInput):
    name: str | None = Field(default=None, description="New display name")
    slug: str | None = Field(default=None, description="New slug, ^[a-z0-9-]{1,64}$")
    html: str | None = Field(
        default=None, description="New board HTML (the previous version is kept in History)"
    )
    sort_order: int | None = Field(default=None, description="New sort order")
    status: Literal["live", "planned"] | None = Field(
        default=None, description="New status (pages only)"
    )
    task_id: str | None = Field(default=None, description="Linked Arc Todo task UUID")


class ListDesignCommentsInput(GetDesignSystemInput):
    board_id: str | None = Field(default=None, description="Only comments on this board")
    status: Literal["open", "resolved"] = Field(
        default="open", description="Comment status filter (default open)"
    )


class ResolveDesignCommentInput(GetDesignSystemInput):
    comment_id: str = Field(description="Design comment UUID")
    resolution_note: str = Field(description="Reply shown on the resolved comment (required)")

    @field_validator("resolution_note")
    @classmethod
    def _note_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("resolution_note must not be blank")
        return value


class GetNameSessionInput(CallerTokenInput):
    name_session_id: str = Field(description="Name session UUID")


class UpdateNameSessionInput(GetNameSessionInput):
    title: str | None = Field(default=None, description="New session title")
    naming_goal: str | None = Field(default=None, description="Naming goal")
    product_description: dict[str, Any] | None = Field(
        default=None,
        description="Product-description canvas JSON",
    )


class NameCandidateItemInput(BaseModel):
    name: str = Field(description="Candidate name")
    family: str | None = Field(default=None, description="Optional name family")
    lane: str | None = Field(default=None, description="Optional lane id")
    rationale: str | None = Field(default=None, description="Optional rationale")


class AddNameCandidatesInput(GetNameSessionInput):
    candidates: list[NameCandidateItemInput] = Field(
        description="Candidates to add (max 20)",
        min_length=1,
        max_length=20,
    )


class CheckNameCandidateInput(GetNameSessionInput):
    candidate_id: str = Field(description="Candidate UUID in the session")


class RecommendNameCandidateInput(CheckNameCandidateInput):
    decision_note: str = Field(
        description="Why this name is recommended. Required when evidence is unresolved.",
    )


class ListProjectSeoSitesInput(CallerTokenInput):
    organization_id: str = Field(description="Organization UUID")
    project_id: str = Field(description="Project UUID")


class GetSeoSiteInput(ListProjectSeoSitesInput):
    site_id: str = Field(description="SEO site UUID")


class CreateSeoSiteInput(ListProjectSeoSitesInput):
    hostname: str = Field(description="Public site hostname or URL, e.g. example.com")
    title: str | None = Field(
        default=None,
        description="Optional display title. Omitted defaults to the hostname.",
    )


class RunSeoAuditInput(GetSeoSiteInput):
    pass


class ListSeoKeywordsInput(GetSeoSiteInput):
    pass


class GetProjectQaInfoInput(CallerTokenInput):
    organization_id: str = Field(description="Organization UUID")
    project_id: str = Field(description="Project UUID")


class QaEnvironmentInput(BaseModel):
    name: str = Field(description="Environment name")
    url: str = Field(description="http or https URL")
    notes: str | None = Field(default=None, description="Optional notes")


class QaUserInput(BaseModel):
    label: str = Field(description="Role or label for the tester account")
    email: str | None = Field(default=None, description="Optional email")
    how_to_sign_in: str | None = Field(
        default=None,
        description="How to sign in, in words. Maps to howToSignIn. Do not send a password.",
    )
    notes: str | None = Field(default=None, description="Optional notes")


class UpdateProjectQaInfoInput(GetProjectQaInfoInput):
    environments: list[QaEnvironmentInput] | None = Field(
        default=None,
        description="Replace the environments list. Omit to keep the current list.",
    )
    users: list[QaUserInput] | None = Field(
        default=None,
        description="Replace the test-users list. Omit to keep the current list.",
    )
    notes: str | None = Field(
        default=None,
        description="Free-text navigation and conventions. Empty string clears. Omit to keep current.",
    )
