from __future__ import annotations

from dataclasses import dataclass
from os import getenv
from datetime import timezone
from typing import Annotated, Any, Callable, Coroutine, Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, Field, StringConstraints, field_validator, model_validator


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
    "Arc Todo JWT, only when the client cannot send an Authorization header"
)


class CallerTokenInput(BaseModel):
    arc_todo_token: str | None = Field(
        default=None,
        description=ARC_TODO_TOKEN_DESCRIPTION,
    )


class EmptyInput(CallerTokenInput):
    pass


InventoryId = Annotated[str, StringConstraints(min_length=1, max_length=128, pattern=r"^[\w.:-]+$")]
InventoryMode = Literal["auto", "manual", "agent-only", "off", "missing", "unverified"]


class InventoryAgentModes(BaseModel, extra="forbid"):
    codex: InventoryMode
    claude: InventoryMode
    antigravity: InventoryMode


class InventoryLink(BaseModel, extra="forbid"):
    kind: Literal["skill", "server", "tool"]
    sourceKey: str = Field(min_length=1, max_length=256)

    @model_validator(mode="after")
    def check_key(self):
        if self.kind == "tool" and not any(sep in self.sourceKey[1:-1] for sep in ":/"):
            raise ValueError("Tool key requires a server and tool name")
        return self


class InventoryEntry(InventoryLink):
    name: str = Field(min_length=1, max_length=256)
    provider: str = Field(min_length=1, max_length=256)
    repository: str | None = Field(default=None, max_length=512)
    filePath: str | None = Field(default=None, max_length=512, pattern=r"^[^:/\\][^:\\]*$")
    summary: str = Field(max_length=2048)
    tags: list[Annotated[str, StringConstraints(pattern=r"^[^,]+$", max_length=64)]] = Field(max_length=64)
    usage: str | None = Field(default=None, max_length=4096)
    instructions: str | None = Field(default=None, max_length=32768)
    excerpt: bool | None = Field(default=None, strict=True)
    links: list[InventoryLink] = Field(max_length=128)
    agentModes: InventoryAgentModes
    revision: InventoryId

    @field_validator("filePath")
    @classmethod
    def relative_path(cls, value):
        if value and {"", ".", ".."}.intersection(value.split("/")):
            raise ValueError("Expected a source-relative file")
        return value


class InventoryPartition(BaseModel, extra="forbid"):
    key: InventoryId
    complete: bool = Field(strict=True)
    entries: list[InventoryEntry] = Field(max_length=5000)


class PublishSkillInventoryInput(CallerTokenInput, extra="forbid"):
    schemaVersion: int = Field(strict=True, ge=1, le=1)
    sourceId: InventoryId
    revision: InventoryId
    capturedAt: AwareDatetime
    partitions: list[InventoryPartition] = Field(min_length=1, max_length=128)
    requestId: UUID | None = None

    @model_validator(mode="after")
    def check_size(self):
        if len({p.key for p in self.partitions}) != len(self.partitions):
            raise ValueError("Duplicate inventory partition")
        for partition in self.partitions:
            if len({(e.kind, e.sourceKey) for e in partition.entries}) != len(partition.entries):
                raise ValueError("Duplicate inventory entry")
        if sum(len(p.entries) for p in self.partitions) > 5000:
            raise ValueError("At most 5000 inventory entries")
        if len(self.model_dump_json(exclude_none=True).encode()) > 2 * 1024 * 1024:
            raise ValueError("Snapshot exceeds 2 MiB")
        return self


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
            "summary (ids/flags) | plan (+business+planCode) | qa (+testDescription+checklist+bug fields) | full"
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
            "summary (ids/flags) | plan (+business+planCode) | qa (+testDescription+checklist+bug fields) | full"
        ),
    )


class OptionalTaskScopeInput(CallerTokenInput):
    organization_id: str | None = Field(
        default=None,
        description=(
            "Organization UUID; only when task_id is a UUID"
        ),
    )
    project_id: str | None = Field(
        default=None,
        description=(
            "Project UUID; only when task_id is a UUID"
        ),
    )
    task_id: str = Field(
        description="Task UUID or friendly ID like arc-1 or #arc-1",
    )


VERIFICATION_ENABLED = getenv("ARC_QA_VERIFICATION") == "on"


class VerificationInput(BaseModel):
    if VERIFICATION_ENABLED:
        verification_plan_version: Literal[1] | None = None
    else:
        @model_validator(mode="before")
        @classmethod
        def reject_verification(cls, data):
            if isinstance(data, dict) and {"verification_plan_version", "verification_outcomes"}.intersection(data):
                raise ValueError("Verification disabled")
            return data


class ReviewIntent(BaseModel, extra="forbid"):
    mode: Literal["observe", "interact", "explore", "none"]
    prompt: str | None = Field(default=None, max_length=500, description="One short product question, no instructions or answers.")
    maxSteps: int | None = Field(default=None, strict=True, gt=0)

    @model_validator(mode="after")
    def check_intent(self):
        if (self.mode == "explore") != (self.maxSteps is not None):
            raise ValueError("Only exploration needs a step limit")
        if self.mode == "none":
            if self.prompt is not None:
                raise ValueError("No question for technical checks")
        elif not self.prompt or not self.prompt.strip().endswith("?") or self.prompt.count("?") != 1:
            raise ValueError("Ask one product question")
        return self


class VerificationOutcome(BaseModel, extra="forbid"):
    key: str
    expected: str
    forbidden: str
    manual: str
    reviewIntent: ReviewIntent | None = None


class VerificationWriteInput(VerificationInput):
    if VERIFICATION_ENABLED:
        verification_outcomes: list[VerificationOutcome] | None = Field(
            default=None, description="v1 draft. Each has stable key, expected, forbidden, manual."
        )


class GetTaskInput(OptionalTaskScopeInput, VerificationInput):
    include: str = Field(
        default="plan",
        description=(
            "summary (ids/flags) | plan (+business+planCode) | qa (+testDescription+checklist+bug fields) | full"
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


ReviewText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]


class ReviewCheckpoint(BaseModel, extra="forbid"):
    id: ReviewText
    preparation: ReviewText
    stoppingPoint: ReviewText
    humanDecision: ReviewText
    acceptanceCriteria: ReviewText
    continuation: ReviewText

    @field_validator("*")
    @classmethod
    def plain_text(cls, value: str) -> str:
        if any(marker in value.lower() for marker in ("://", "www.", "javascript:", "data:", "<", ">")) or any(ord(c) < 32 for c in value):
            raise ValueError("Use plain text without links or markup")
        return value


class TaskReviewWorkflow(BaseModel, extra="forbid"):
    workflowId: Literal["manual", "fictional-inbox"]
    revision: Literal["manual-v1", "postinfinito-inbox-v1"]
    steps: list[ReviewCheckpoint] = Field(min_length=1, max_length=10)

    @model_validator(mode="after")
    def registered_steps(self):
        manual = self.workflowId == "manual"
        expected = [f"step-{i+1}" for i in range(len(self.steps))] if manual else ["priority", "discovery"]
        if self.revision != ("manual-v1" if manual else "postinfinito-inbox-v1") or [s.id for s in self.steps] != expected:
            raise ValueError("Use the registered revision and ordered checkpoint IDs")
        return self


class TaskMetadata(BaseModel, extra="allow"):
    reviewWorkflow: TaskReviewWorkflow | None = Field(
        default=None, description="Optional display-only plan. Use manual/manual-v1 with step-1 through step-10, "
        "or fictional-inbox/postinfinito-inbox-v1 with priority then discovery in the configured project. "
        "Never include actions or URLs. Omit to preserve, null to clear. A plan grants no browser access. "
        "All serialized task metadata combined must fit 16,384 UTF-16 code units.",
    )


class CreateTaskInput(CallerTokenInput, VerificationWriteInput):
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
    metadata: TaskMetadata | None = Field(
        default=None,
        description=(
            "Structured metadata. For coding tasks: repositoryUrl, branch, commits, "
            "pullRequestUrl, deploymentUrl, implementationNotes"
        ),
    )
    include: str = Field(
        default="ack",
        description=(
            "Response shape: ack | summary | plan | qa | full. Default ack "
            "(id/title/status only)."
        ),
    )


class UpdateTaskInput(OptionalTaskScopeInput, VerificationWriteInput):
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
    metadata: TaskMetadata | None = Field(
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
    re_report: bool | None = Field(
        default=None,
        description=(
            "Set true with is_bug=true to report a task that is already a bug "
            "again; records a 'reported again' history row."
        ),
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
    goal_id: str | None = Field(default=None, max_length=50)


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


class ProjectWireframeScopeInput(ListProjectWireframesInput):
    wireframe_id: str = Field(description="Project wireframe UUID")


class GetProjectWireframeInput(ProjectWireframeScopeInput):
    include: Literal["outline", "slice"] | None = Field(
        default=None,
        description=(
            "outline: title, revision, length, screen ids and block names. "
            "slice: a bounded excerpt. Omit for the full HTML document."
        ),
    )
    q: str | None = Field(
        default=None,
        min_length=1,
        max_length=512,
        description="slice only: literal text to find",
    )
    start: int | None = Field(
        default=None,
        ge=0,
        description="slice only: offset to read or search from (the previous next)",
    )
    limit: int | None = Field(
        default=None,
        ge=1,
        le=4096,
        description="slice only: excerpt size in characters (default 1200)",
    )

    @model_validator(mode="after")
    def _slice_options(self):
        extras = (self.q, self.start, self.limit)
        if self.include != "slice" and any(v is not None for v in extras):
            raise ValueError("q, start and limit require include=slice")
        return self


class CreateProjectWireframeInput(ListProjectWireframesInput):
    title: str = Field(description="Wireframe title (required, non-empty)")
    html: str | None = Field(
        default=None,
        description="Optional HTML document (inline CSS/JS; may contain several #page- sections). Omitted → two-screen starter.",
    )
    goal_id: str | None = Field(default=None, max_length=50)


class WireframeEdit(BaseModel):
    before: str = Field(
        min_length=1, description="Literal text that occurs exactly once in the HTML"
    )
    after: str = Field(description="Replacement text")


class UpdateProjectWireframeInput(ProjectWireframeScopeInput):
    title: str | None = Field(default=None, description="New wireframe title")
    html: str | None = Field(
        default=None,
        description="HTML document (inline CSS/JS; may contain several #page- sections)",
    )
    base_revision: str | None = Field(
        default=None,
        pattern=r"^[0-9a-f]{64}$",
        description="Revision from an outline or slice read; required with edits",
    )
    edits: list[WireframeEdit] | None = Field(
        default=None,
        min_length=1,
        max_length=50,
        description="Small replacements applied all-or-nothing. Cannot be sent with html.",
    )

    @model_validator(mode="after")
    def _edit_shape(self):
        if self.edits is not None and (self.html is not None or not self.base_revision):
            raise ValueError("edits require base_revision and cannot be sent with html")
        return self


class DesignProjectInput(CallerTokenInput):
    organization_id: str = Field(description="Organization UUID")
    project_id: str = Field(description="Project UUID")

    @field_validator("organization_id", "project_id")
    @classmethod
    def _scope_uuid(cls, value: str) -> str:
        return str(UUID(value))


class ListDesignComponentsInput(DesignProjectInput):
    include: Literal["summary"] | None = Field(
        default=None,
        description="summary: ids, paths, names and change stamps of active components, without trees",
    )
    ids: list[str] | None = Field(
        default=None,
        min_length=1,
        max_length=50,
        description="Return only these components, with their trees",
    )

    @model_validator(mode="after")
    def _one_projection(self):
        if self.include and self.ids:
            raise ValueError("use include or ids, not both")
        return self


class CreateDesignInput(DesignProjectInput):
    title: str | None = Field(
        default=None, description="Design title (defaults to the project name)"
    )


class DesignPageInput(DesignProjectInput):
    page_id: str = Field(description="Design page UUID")


DesignName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
DesignIds = Annotated[list[UUID], Field(min_length=1)]


class DesignPageMembership(DesignProjectInput, extra="forbid"):
    folder_id: UUID | None = None
    tag_ids: list[UUID] | None = None
    task_ids: list[UUID] | None = None


class CreateDesignPageInput(DesignPageMembership):
    name: DesignName = Field(description="Page name, e.g. Pricing")


class ListDesignPagesInput(DesignPageMembership):
    q: str | None = None
    updated_from: AwareDatetime | None = Field(None, description="Inclusive UTC timestamp")
    updated_before: AwareDatetime | None = Field(None, description="Exclusive UTC timestamp")
    has_open_comments: bool | None = None
    review_status: Literal["none", "approved", "changes_requested", "changed_since_approval"] | None = Field(
        None,
        description=(
            "Review state a person set on the page. changed_since_approval = approved, then edited. "
            "Read only: no tool sets review status."
        ),
    )

    @field_validator("updated_from", "updated_before")
    @classmethod
    def _utc(cls, value):
        return value.astimezone(timezone.utc) if value else None

    @model_validator(mode="after")
    def _valid_filters(self):
        if self.updated_from and self.updated_before and self.updated_from >= self.updated_before:
            raise ValueError("updated_from must precede updated_before")
        if self.tag_ids == [] or self.task_ids == []:
            raise ValueError("omit empty tag or task filters")
        return self


class UpdateDesignOrganizationInput(DesignProjectInput, extra="forbid"):
    action: Literal[
        "create_folder", "rename_folder", "move_folder", "delete_folder",
        "create_tag", "update_tag", "delete_tag", "organize_pages",
    ]
    name: DesignName | None = None
    folder_id: UUID | None = Field(None, description="null = root when organizing pages")
    parent_id: UUID | None = Field(None, description="null = root")
    before_folder_id: UUID | None = Field(None, description="null = last")
    tag_id: UUID | None = None
    color: str | None = Field(None, pattern="^#[0-9a-fA-F]{6}$")
    page_ids: DesignIds | None = None
    before_page_id: UUID | None = Field(None, description="null = last")
    add_tag_ids: DesignIds | None = None
    remove_tag_ids: DesignIds | None = None
    add_task_ids: DesignIds | None = None
    remove_task_ids: DesignIds | None = None

    @model_validator(mode="after")
    def _valid_operands(self):
        required, optional = {
            "create_folder": ({"name"}, {"parent_id"}),
            "rename_folder": ({"folder_id", "name"}, set()),
            "move_folder": ({"folder_id", "parent_id"}, {"before_folder_id"}),
            "delete_folder": ({"folder_id"}, set()),
            "create_tag": ({"name", "color"}, set()),
            "update_tag": ({"tag_id"}, {"name", "color"}),
            "delete_tag": ({"tag_id"}, set()),
            "organize_pages": ({"page_ids"}, {
                "folder_id", "before_page_id", "add_tag_ids", "remove_tag_ids",
                "add_task_ids", "remove_task_ids",
            }),
        }[self.action]
        fields = self.model_fields_set - DesignProjectInput.model_fields.keys() - {"action"}
        if missing := required - fields:
            raise ValueError(f"{self.action} requires {sorted(missing)}")
        if extra := fields - required - optional:
            raise ValueError(f"{self.action} does not accept {sorted(extra)}")
        if self.action in ("organize_pages", "update_tag") and not fields & optional:
            raise ValueError("provide at least one change")
        nullable = {"parent_id", "before_folder_id", "before_page_id"}
        if self.action == "organize_pages":
            nullable.add("folder_id")
        for key in fields - nullable:
            value = getattr(self, key)
            if value is None:
                raise ValueError(f"{key} cannot be null")
            if isinstance(value, list) and len(value) != len(set(value)):
                raise ValueError(f"{key} contains duplicate IDs")
        if self.action == "move_folder" and self.folder_id in (self.parent_id, self.before_folder_id):
            raise ValueError("a folder cannot move into or before itself")
        if self.before_page_id in (self.page_ids or []):
            raise ValueError("before_page_id must be outside the selection")
        if set(self.add_tag_ids or []) & set(self.remove_tag_ids or []):
            raise ValueError("cannot add and remove the same tag")
        if set(self.add_task_ids or []) & set(self.remove_task_ids or []):
            raise ValueError("cannot add and remove the same task")
        return self


class RenameDesignPageInput(DesignPageInput):
    name: str = Field(description="New page name")


class ApplyDesignOpsInput(DesignPageInput):
    base_version: int = Field(
        ge=1, description="The page version you read; a stale value is rejected with a conflict"
    )
    ops: list[dict[str, Any]] = Field(
        min_length=1,
        description=(
            "Ordered operations, applied all-or-nothing: "
            "{op:'add', parent_id: id|null, index?, node}, {op:'update', id, patch}, "
            "{op:'move', id, parent_id: id|null, index}, {op:'delete', id}."
        ),
    )
    agent_name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)] | None = Field(
        None, description="Your agent product name, e.g. Claude Code. Shown to reviewers as a label."
    )
    task_ref: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)] | None = Field(
        None, description="The Arc Todo task id you are working on, e.g. #arc-1055."
    )


class UploadDesignImageInput(DesignProjectInput):
    filename: str = Field(description="File name, e.g. hero.png")
    mime: str = Field(description="image/png, image/jpeg, image/webp or image/gif")
    data_base64: str = Field(description="Image bytes, base64 encoded (20 MB max)")


class UploadDesignFontInput(DesignProjectInput):
    family: str = Field(description="CSS font family name, e.g. Fraunces")
    weight: str = Field(default="400", description="One weight, or a variable font's range, e.g. 100 900")
    style: Literal["normal", "italic"] = Field(default="normal", description="Font style")
    unicode_range: str | None = Field(
        default=None, description="CSS unicode-range when the file covers part of the alphabet"
    )
    data_base64: str = Field(description="Font file bytes, base64 encoded (about 1.4 MB max)")


class ListDesignCommentsInput(DesignProjectInput):
    page_id: str | None = Field(default=None, description="Only comments on this page")
    status: Literal["open", "resolved"] = Field(
        default="open", description="Thread status filter (default open)"
    )


class ReplyDesignCommentInput(DesignProjectInput):
    comment_id: str = Field(description="Design comment UUID (first comment of the thread)")
    body: str = Field(description="Reply text")


class ResolveDesignCommentInput(DesignProjectInput):
    comment_id: str = Field(description="Design comment UUID (first comment of the thread)")
    note: str = Field(description="Reply posted on the thread before it is resolved (required)")

    @field_validator("note")
    @classmethod
    def _note_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("note must not be blank")
        return value


class SaveDesignVersionInput(DesignPageInput):
    name: str = Field(description="Version name, e.g. Before agent")


class PairDesignReviewInput(DesignProjectInput):
    code: str = Field(
        min_length=8,
        max_length=20,
        description="Single-use code the designer shows under Review > Connect agent (e.g. ABCD-EF23)",
    )
    agent_name: str = Field(
        min_length=1, max_length=80, description="Name the designer sees while paired, e.g. Claude Code"
    )


class DesignReviewSessionInput(DesignProjectInput):
    session_id: str = Field(description="Review session id returned by pair_design_review")


class GetDesignReviewRequestsInput(DesignReviewSessionInput):
    after: int = Field(
        default=0, ge=0, description="Return requests and events with seq greater than this (the last cursor you got)"
    )
    wait: int = Field(
        default=0,
        ge=0,
        le=20,
        description="Seconds to hold the call when nothing is new; returns as soon as a request or outcome arrives",
    )


class ProposeDesignReviewInput(DesignReviewSessionInput):
    label: str = Field(min_length=1, max_length=80, description="Short name the designer sees, e.g. Bolder title")
    base_version: int = Field(ge=1, description="page.version from the request you are answering")
    ops: list[dict[str, Any]] = Field(
        min_length=1,
        description=(
            "Proposed operations, same shapes as apply_design_ops. Copy content may be targeted as "
            "'copyId/innerKey' with override fields only (fill, stroke, opacity, visible, image, text). "
            "Nothing is saved until the designer accepts."
        ),
    )
    request_id: str | None = Field(default=None, description="request_id this proposal answers")
    page_id: str | None = Field(
        default=None, description="Page this proposal changes; defaults to the page of request_id"
    )
    proposal_id: str | None = Field(
        default=None, description="Your own UUID for this proposal; resending the same id is ignored"
    )


class SetDesignReviewStatusInput(DesignReviewSessionInput):
    state: Literal["working", "idle"] = Field(description="working while you handle a request, idle when done")
    message: str | None = Field(
        default=None,
        max_length=280,
        description="Short line the designer sees, e.g. Reading the board or a question that needs an answer",
    )
    request_id: str | None = Field(default=None, description="request_id you are working on")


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


class QaEnvironmentInput(BaseModel, extra="forbid"):
    name: str = Field(description="Environment name")
    url: str = Field(description="http or https URL")
    kind: Literal["test", "live"] | None = Field(
        default=None,
        description=(
            "test or live. Only test addresses keep a password. Omit to keep it while name "
            "and URL are unchanged; a new or changed address is live."
        ),
    )
    notes: str | None = Field(default=None, description="Optional notes")


class QaUserInput(BaseModel, extra="forbid"):
    label: str = Field(description="Role or label for the tester account")
    email: str | None = Field(default=None, description="Optional email")
    how_to_sign_in: str | None = Field(
        default=None,
        description="How to sign in, in words. Maps to howToSignIn. Do not send a password.",
    )
    notes: str | None = Field(default=None, description="Optional notes")


class QaFakeInput(BaseModel, extra="forbid"):
    service: str = Field(description="Outside service that has a fake version")
    url: str = Field(description="http or https address of the fake")
    covers: str = Field(default="", description="What the fake covers")
    reset_url: str | None = Field(
        default=None, description="http or https address that resets it. Maps to resetUrl."
    )


class GetTestLoginInput(CallerTokenInput):
    project: str = Field(description="Project acronym, slug or name")
    environment: str = Field(description="Test address name, exactly as in project QA info")
    label: str = Field(description="Test login label, exactly as in project QA info")


class UpdateProjectQaInfoInput(GetProjectQaInfoInput, extra="forbid"):
    environments: list[QaEnvironmentInput] | None = Field(
        default=None,
        description="Replace the environments list. Omit to keep the current list.",
    )
    fakes: list[QaFakeInput] | None = Field(
        default=None,
        description="Replace the fake outside services list. Omit to keep the current list.",
    )
    users: list[QaUserInput] | None = Field(
        default=None,
        description="Replace the test-users list. Omit to keep the current list.",
    )
    notes: str | None = Field(
        default=None,
        description="Free-text navigation and conventions. Empty string clears. Omit to keep current.",
    )


GoalStage = Literal["backlog", "discuss", "ready", "running", "done"]
GoalPlace = Literal["new", "next", "later", "dropped"]
GoalKind = Literal["goal", "bug"]
GOAL_PROJECT_DESCRIPTION = "Project acronym, slug, or name (e.g. arc)."


class ListGoalsInput(CallerTokenInput):
    project: str | None = Field(default=None, description="Project acronym, slug, or name. Omit for all.")
    stage: GoalStage | None = None
    place: GoalPlace | None = None
    system: str | None = Field(default=None, description="System name or id; a name needs project.")
    kind: GoalKind | None = None
    q: str | None = Field(default=None, description="Search text or full goal number.")
    limit: int = Field(default=50, ge=1, le=200)


class GetGoalInput(CallerTokenInput):
    goal_id: str = Field(description="Goal number like #arc-12, or UUID.")


class GoalJobItem(BaseModel, extra="forbid"):
    title: str
    steps: list[str] | None = None


class GoalItem(BaseModel, extra="forbid"):
    id: str | None = Field(default=None, description="Number or UUID of the goal to change.")
    title: str | None = Field(default=None, description="Required for a new goal.")
    objective: str | None = None
    kind: GoalKind | None = None
    system: str | None = Field(default=None, description="System name or id.")
    feature: str | None = Field(default=None, description="Feature name or id.")
    place: GoalPlace | None = None
    size: Literal["small", "medium", "large"] | None = None
    stage: GoalStage | None = None
    lines: list[str] | None = Field(default=None, description='"Done when" lines.')
    limits: list[str] | None = None
    jobs: list[GoalJobItem] | None = None
    after: list[str] | None = Field(default=None, description="Numbers of goals it waits for.")
    touches: list[str] | None = None

    @model_validator(mode="after")
    def new_goal_has_title(self):
        if not self.id and not self.title:
            raise ValueError("A new goal needs a title.")
        return self


class SaveGoalsInput(CallerTokenInput):
    project: str = Field(description=GOAL_PROJECT_DESCRIPTION)
    items: list[GoalItem] = Field(min_length=1, max_length=50)


class GoalFeatureItem(BaseModel, extra="forbid"):
    id: str | None = None
    name: str = Field(min_length=1)
    shared: bool | None = None


class GoalSystemItem(BaseModel, extra="forbid"):
    id: str | None = None
    name: str = Field(min_length=1)
    about: str | None = None
    features: list[GoalFeatureItem] | None = None


class SaveSystemsInput(CallerTokenInput):
    project: str = Field(description=GOAL_PROJECT_DESCRIPTION)
    systems: list[GoalSystemItem] = Field(min_length=1)


class SortItem(BaseModel, extra="forbid"):
    goal_id: str
    system: str | None = None
    feature: str | None = None
    size: Literal["small", "medium", "large"]
    place: Literal["next", "later", "dropped"]
    why: str


class SortTip(BaseModel, extra="forbid"):
    kind: Literal["same", "done", "split", "drop", "first"]
    goal_ids: list[str] = Field(min_length=1, description="same: the first one stays.")
    ask: str = Field(min_length=1)
    why: str
    parts: list[str] | None = Field(default=None, description="split: the new titles.")


class SortBacklogInput(CallerTokenInput):
    project: str = Field(description=GOAL_PROJECT_DESCRIPTION)
    items: list[SortItem] = Field(max_length=1000)
    tips: list[SortTip] | None = None


class TakeJobInput(CallerTokenInput):
    goal_id: str = Field(description="Goal number like #arc-12, or UUID.")
    job_id: str | None = Field(default=None, description="Omit for the next free job.")
    agent_label: str | None = Field(default=None, max_length=60, description="Name each parallel helper.")
    check: bool | None = Field(default=None, description="Take the second check.")


class StartGoalsInput(CallerTokenInput):
    project: str | None = None
    batch_id: str | None = Field(default=None, description="From a pasted text.")
    goal_ids: list[str] | None = Field(default=None, description="Numbers.")
    system: str | None = None
    kind: GoalKind | None = None


class ImportGoalsInput(CallerTokenInput):
    project: str = Field(description="Project acronym, slug or name.")
    action: Literal["preview", "run", "undo"]
    import_id: str | None = Field(default=None, description="From run; needed by undo.")

    @model_validator(mode="after")
    def undo_names_the_import(self):
        if self.action == "undo" and not (self.import_id or "").strip():
            raise ValueError("Undo needs the import_id that run returned.")
        return self


class AskPersonInput(CallerTokenInput):
    goal_id: str = Field(description="Goal number like #arc-12, or UUID.")
    kind: Literal["decide", "approve"]
    body: dict[str, Any] = Field(
        description=(
            "decide: question, why, options[{id,label,good,bad}] (2-4), recommended (id), rule (has {answer}). "
            "approve: ask, url (test site), checked[], build, loginLabel?, steps?."
        )
    )


class GoalProofItem(BaseModel, extra="forbid"):
    line_id: str
    text: str = Field(min_length=1)
    url: str | None = None
    evidenceId: str | None = None


class HandoffNoteItem(BaseModel, extra="forbid"):
    done: str = Field(max_length=1000)
    next: str = Field(max_length=1000)
    decided: str | None = Field(default=None, max_length=1000)
    avoid: str | None = Field(default=None, max_length=1000)
    code: str | None = Field(default=None, max_length=1000)


class ReportJobInput(CallerTokenInput):
    goal_id: str = Field(description="Goal number like #arc-12, or UUID.")
    job_id: str = Field(description="From take_job.")
    run_id: str = Field(description="From take_job.")
    state: Literal["working", "waiting", "needs_you", "stuck", "done"]
    step: str | None = None
    step_at: int | None = Field(default=None, ge=0, description="Current step, from 0.")
    steps: list[str] | None = None
    reason: str | None = None
    proof: GoalProofItem | None = None
    note: HandoffNoteItem | None = None
    commit: str | None = Field(default=None, description="Needed to finish a coding job.")

    @model_validator(mode="after")
    def state_has_its_evidence(self):
        reason = (self.reason or "").strip()
        if self.state == "stuck" and not reason:
            raise ValueError("Stuck needs a reason.")
        if self.state == "done" and not (self.proof or reason):
            raise ValueError("Done needs a proof for a done-when line, or a reason why none fits.")
        return self
