from __future__ import annotations

from base64 import b64encode
from typing import Annotated, Any, Literal
from uuid import UUID

from mcp.types import ImageContent
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.arc_todo_client import ArcTodoApiError, arc_todo_client
from app.board_scope import resolve_board_scope
from app.goal_link import LINK_ERRORS, goal_scope, link_goal
from app.tool_registry import VERIFICATION_ENABLED, CallerTokenInput, register_tool

Ref = Annotated[str, Field(pattern=r"^[A-Za-z0-9_.:/-]{1,200}$")]


class Project(CallerTokenInput):
    model_config = ConfigDict(extra="forbid")
    organization_id: UUID | None = None
    project_id: str = Field(min_length=1, max_length=200, description="UUID or acronym.")

    async def request(self, path, *, body=None, params=None, download=False, method="POST"):
        org, project = await resolve_board_scope(
            arc_todo_client,
            organization_id=str(self.organization_id) if self.organization_id else None,
            project_id=self.project_id,
        )
        if not project or (self.organization_id and org != str(self.organization_id)):
            raise ValueError("Check the project and organization.")
        url = f"/projects/{UUID(project)}/{path}"
        try:
            if download:
                return await arc_todo_client.download(url)
            if body is not None:
                return await arc_todo_client.request(method, url, json_body=body)
            return await arc_todo_client.request("GET", url, params=params)
        except ArcTodoApiError as exc:
            hint = {
                403: "Check project access and run ownership.",
                404: "Unavailable. Check the project and refresh the list.",
                409: "Refresh the revision or pending request before retrying.",
                503: "Service unavailable. Retry with the same request key.",
            }.get(exc.status_code)
            if hint:
                raise ArcTodoApiError(f"{exc} {hint}", exc.status_code) from exc
            raise

    def payload(self, *omit):
        return self.model_dump(mode="json", exclude_none=True, exclude={
            "arc_todo_token", "organization_id", "project_id", *omit
        })


class TestCommit(Project):
    commit: str = Field(pattern=r"^[a-f0-9]{40}$")


class VerificationTask(Project):
    task_id: UUID


class Page(Project):
    cursor: str | None = Field(None, max_length=4096)


class Search(Page):
    query: str | None = Field(None, max_length=200)
    module: str | None = Field(None, max_length=200)
    limit: int = Field(20, ge=1, le=50)


class Revision(Project):
    id: UUID
    revision: int = Field(ge=1)


class Detail(Revision):
    fields: list[Literal[
        "journey", "module", "entry", "steps", "screens", "edges", "personaRefs",
        "environmentRef", "setupRef", "mode", "budgets", "provenance"
    ]] = ["journey", "module", "entry", "mode"]


class Save(Project):
    id: UUID
    baseRevision: int = Field(ge=0)
    draft: dict[str, Any]
    goal_id: str | None = Field(None, max_length=50)


class Recording(Project):
    sourceId: str = Field(pattern=r"^[A-Za-z0-9_.-]{1,512}$")
    revision: int = Field(ge=1)
    sanitizedWorkflowV1: dict[str, Any]


class Goal(BaseModel, extra="forbid"):
    goal: str = Field(min_length=1, max_length=4000)


class Options(BaseModel, extra="forbid"):
    personas: list[Ref] = Field(min_length=1, max_length=50)
    mode: Literal["offline", "assisted"]
    strategy: Literal["strict", "adaptive", "exploratory"]
    browser: Literal["local", "remote"] | None = None
    supervision: Literal["supervised", "autonomous"] | None = None
    budgets: dict[Literal["maxSteps", "timeoutMs", "maxRetries", "maxNoProgress", "maxCost"], int] | None = None
    clef: bool | None = None


class Start(Project):
    selection: Literal["all"] | Annotated[list[UUID], Field(min_length=1)] | Goal
    environment: Ref
    options: Options
    requestId: Ref
    goal_id: str | None = Field(None, max_length=50)
    line_id: str | None = Field(None, max_length=36)


class Answer(Project):
    id: UUID
    seq: int = Field(ge=0)
    answer: str = Field(min_length=1, max_length=200)


class Run(Project):
    runId: UUID


class Inspect(Run):
    seq: int | None = Field(None, ge=1)
    fields: list[Literal[
        "stepId", "branchId", "persona", "action", "outcome", "status", "errors",
        "before", "after", "diagnosis", "evaluation", "usage", "screenId", "at"
    ]] = ["stepId", "branchId", "status", "outcome"]


class Evidence(Run):
    ref: UUID


class Branch(Run):
    branchId: UUID


class Replay(Branch):
    requestId: Ref
    clef: bool = False


class Impact(Revision):
    environmentRef: Ref
    buildRef: Ref | None = None


class Change(BaseModel, extra="forbid"):
    ref: str = Field(min_length=1, max_length=512)
    fingerprint: str | None = Field(max_length=256)


class RecordImpact(Project):
    sourceRevision: Ref
    repository: Ref
    changedRefs: list[Change] = Field(min_length=1, max_length=500)
    stage: Literal["development", "deployment", "rollback"]
    environmentRef: Ref
    buildRef: Ref | None = None
    requestId: Ref


class Recommend(Project):
    impactId: UUID


def workflow(name, order, model, description, *, verification=False):
    if verification and not VERIFICATION_ENABLED:
        return lambda handler: handler
    return register_tool(
        key="workflow_" + name, group="qa", display_name="Workflow " + name.replace("_", " "),
        sort_order=250 + order, input_model=model, description=description, default_enabled=not verification,
    )


def pick(data, fields):
    return {key: data[key] for key in fields if key in data}


result = arc_todo_client.format_result


@workflow("tests", 19, TestCommit, "List reviewed project journeys at a full Git commit without importing them.", verification=True)
async def workflow_tests(input: TestCommit):
    rows = await input.request("workflows/tests", params=input.payload())
    return result([pick(row, ("journeyId", "intent")) for row in rows])


@workflow("export_preview", 30, Revision, "Preview a portable workflow revision without changing Git or publication.", verification=True)
async def workflow_export_preview(input: Revision):
    row = await input.request(f"workflows/{input.id}/revisions/{input.revision}/export-preview")
    return result(pick(row, ("version", "projectId", "workflowId", "revision", "draft")))


@workflow("verification_capabilities", 18, VerificationTask, "Read verification permissions for a project task without starting a check.", verification=True)
async def workflow_verification_capabilities(input: VerificationTask):
    data = await input.request(f"qa-runs/verification/{input.task_id}")
    return result(pick(data, ("mode", "version", "repository", "guidedReview", "legacyFallback",
                              "canTransition", "epoch", "eligibility", "stopped")))


@workflow("list", 0, Search, "Search project workflow summaries. Use revisionId to run, workflowId and revision to read.")
async def workflow_list(input: Search):
    data = await input.request("workflows", params=input.payload())
    keys = ("workflowId", "revisionId", "revision", "publishedRevision", "name", "module",
            "changed", "lastResult", "lastRunId")
    return result({"summaries": [pick(s, keys) for s in data["summaries"]], "nextCursor": data.get("nextCursor")})


@workflow("get", 1, Detail, "Read selected draft fields of one immutable workflow revision.")
async def workflow_get(input: Detail):
    row = await input.request(f"workflows/{input.id}/revisions/{input.revision}")
    return result({**pick(row, ("id", "workflowId", "revision")), "draft": pick(row["draft"], input.fields)})


@workflow("save", 2, Save, "Save a complete draft once per workflow id and baseRevision. Use a fresh UUID and 0 to create.")
async def workflow_save(input: Save):
    row = await input.request(f"workflows/{input.id}/revisions", body=input.payload("id", "goal_id"))
    link = await link_goal(input.goal_id, "workflow", str(input.id))
    return result({**pick(row, ("id", "workflowId", "revision")), **link})


@workflow("import", 3, Recording, "Import a sanitized extension recording once per source and revision for review.")
async def workflow_import(input: Recording):
    return result(await input.request("workflows/import", body=input.payload()))


@workflow("start", 4, Start, "Start revision IDs, explicit all published workflows, or an assisted goal. Reuse requestId only for retries.")
async def workflow_start(input: Start):
    selection = input.payload()["selection"]
    body = selection if isinstance(selection, dict) else {"revisionRefs": selection}
    body.update(input.options.model_dump(exclude_none=True), environmentRef=input.environment, requestId=input.requestId)
    failed = None
    if input.goal_id:
        try:
            body["goalId"] = (await goal_scope(input.goal_id))[2]
            if input.line_id:
                body["lineId"] = input.line_id
        except LINK_ERRORS as exc:
            failed = str(exc)
    elif input.line_id:
        failed = "Pass goal_id with line_id."
    data = await input.request("qa-runs", body=body)
    failed = data.pop("linkError", failed)
    if failed:
        data["link_failed"] = f"Started, but not linked to the goal: {failed}"
    return result(data)


@workflow("pending", 5, Page, "Resume pending decisions with the returned cursor. Restart without cursor for a new poll.")
async def workflow_pending(input: Page):
    return result(await input.request("qa-runs/decisions", params=input.payload()))


@workflow("answer", 6, Answer, "Send one allowed action for a pending requestId and seq. Refresh pending on stale.")
async def workflow_answer(input: Answer):
    return result(await input.request(f"qa-runs/decisions/{input.id}/answer",
                                      body={"seq": input.seq, "response": {"action": input.answer}}))


@workflow("inspect", 7, Inspect, "Inspect run state and latest event or a specific seq. Request before or after for frame handles.")
async def workflow_inspect(input: Inspect):
    data = await input.request(f"qa-runs/{input.runId}/snapshot")
    events = data["events"]
    seq = input.seq or data["lastSeq"]
    event = next((e for e in reversed(events) if e["seq"] == seq), None)
    if input.seq and not event:
        raise ValueError("Sequence unavailable. Refresh the run without seq.")
    info = pick(data, ("lastSeq", "reload"))
    info["state"] = pick(data.get("state") or {}, (
        "runId", "revisionId", "build", "strategy", "mode", "cost", "branches"
    ))
    if event:
        info["event"] = pick(event, ["seq", *input.fields])
    return result(info)


@workflow("evidence", 8, Evidence, "Fetch one masked PNG by run and frame UUID from an event or decision.")
async def workflow_evidence(input: Evidence):
    data, mime, _ = await input.request(f"qa-runs/{input.runId}/artifacts/{input.ref}", download=True)
    if mime.split(";")[0] != "image/png" or not data.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("Masked frame unavailable. Refresh the run.")
    return [ImageContent(type="image", mimeType="image/png", data=b64encode(data).decode())]


@workflow("learn", 9, Branch, "Learn the deterministic path once for a completed run branch. Returns readiness and blockers.")
async def workflow_learn(input: Branch):
    return result(await input.request(f"qa-runs/{input.runId}/learn", body=input.payload("runId")))


@workflow("replay", 10, Replay, "Verify a learned branch offline. Reuse requestId only for retries.")
async def workflow_replay(input: Replay):
    return result(await input.request(f"qa-runs/{input.runId}/replay", body=input.payload("runId")))


@workflow("export", 11, Branch, "Download a deterministic workflow spec for a learned branch without running it.")
async def workflow_export(input: Branch):
    data, _, _ = await input.request(f"qa-runs/{input.runId}/export/{input.branchId}", download=True)
    return data.decode()


@workflow("impact", 12, Impact, "Read changes and uncovered steps for a workflow revision and environment.")
async def workflow_impact(input: Impact):
    return result(await input.request(f"workflows/{input.id}/revisions/{input.revision}/impact",
                                      params=input.payload("id", "revision")))


@workflow("impact_save", 13, RecordImpact, "Record a source change, deployment or rollback. A null fingerprint marks deletion.")
async def workflow_impact_save(input: RecordImpact):
    body = input.payload()
    body["changedRefs"] = [change.model_dump() for change in input.changedRefs]
    return result(await input.request("workflows/impact", body=body))


@workflow("recommend", 14, Recommend, "Read an optional impact recommendation without saving a draft or starting a run.")
async def workflow_recommend(input: Recommend):
    return result(await input.request(f"workflows/impact/{input.impactId}/recommend"))


class Publish(Project):
    id: UUID
    revision: int = Field(ge=1)


class ReviewedPage(BaseModel, extra="forbid"):
    path: str = Field(min_length=1, max_length=500, pattern=r"^/[^*]*$")
    mask: list[Annotated[str, Field(min_length=1, max_length=300)]] = Field(
        max_length=50, description="CSS selectors of private text. Use an empty list only after reviewing the page.")


class Grant(BaseModel, extra="forbid"):
    workflowId: UUID
    accountId: str = Field(min_length=1, max_length=100, description="Persona, never a credential")
    operations: list[Literal["navigate", "redirect", "setup", "password", "submit", "create", "update", "delete"]] = Field(min_length=1)
    reviewedPages: list[ReviewedPage] | None = Field(None, max_length=100, description="Pages that images and clips may show")
    film: bool = Field(False, description="Runs film themselves, type sample text and create records. Made-up data only.")


class TestSite(Project):
    __test__ = False
    environmentRef: UUID | None = Field(None, description="Omit to add a test site. Saving replaces its build and all grants.")
    origin: str = Field(pattern=r"^https://[^/\s]+$", max_length=300)
    deployedBuild: str = Field(min_length=1, max_length=200)
    grants: list[Grant] = Field(max_length=300)


@workflow("publish", 15, Publish, "Publish one revision so clips, guides and all-workflow runs use it. Its latest run must have passed. Library owner only.")
async def workflow_publish(input: Publish):
    return result(await input.request(f"workflows/{input.id}/publish", body={"revision": input.revision}))


class Coverage(Project):
    map_id: str | None = Field(None, max_length=63, description="Product map, e.g. cloud. Omit for the totals of every app.")
    all: bool = Field(False, description="Return covered and skipped flows too.")


class Flow(BaseModel, extra="forbid"):
    featureId: str = Field(min_length=1, max_length=80)
    caseId: str = Field("", max_length=80, description="Omit only for a feature without cases.")


class Skip(Flow):
    reason: str | None = Field(
        min_length=1, max_length=300, description="Why no screen shows its outcome; null removes the mark.")


class CoverageSave(Project):
    map_id: str = Field(min_length=1, max_length=63)
    id: UUID | None = Field(None, description="Workflow whose flows are replaced.")
    flows: list[Flow] | None = Field(None, max_length=500, description="Every flow of this map the workflow proves. Empty for none.")
    skip: Skip | None = Field(None, description="Instead of id and flows: a flow that cannot be tested on a screen.")

    @model_validator(mode="after")
    def one_change(self):
        links = self.id is not None and self.flows is not None
        if links == (self.skip is not None) or (self.skip and (self.id or self.flows is not None)):
            raise ValueError("Pass id with flows, or skip alone.")
        return self


@workflow("coverage", 20, Coverage, "Read how many flows each app has and which its workflows cover. With map_id: module counts and the flows not covered.")
async def workflow_coverage(input: Coverage):
    data = await input.request("workflows/coverage", params={"mapId": input.map_id} if input.map_id else None)
    if input.map_id and not input.all:
        for module in data["modules"]:
            for feature in module["features"]:
                feature["flows"] = [f for f in feature["flows"] if f["state"] not in ("passed", "skipped")]
            module["features"] = [f for f in module["features"] if f["flows"]]
    return result(data)


@workflow("coverage_save", 21, CoverageSave, "Replace the flows of one map that a workflow proves, or mark one flow as not testable on a screen. Link a flow only when a step performs it and checks its outcome. Library owner only.")
async def workflow_coverage_save(input: CoverageSave):
    if input.skip:
        path, body = "flow-skips", input.skip.model_dump()
    else:
        path, body = f"{input.id}/flows", {"flows": [flow.model_dump() for flow in input.flows]}
    return result(await input.request(f"workflows/{path}", body={"mapId": input.map_id, **body}, method="PUT"))


@workflow("test_environments", 16, Project, "Read the project's test and production environments: address, build and workflow grants.")
async def workflow_test_environments(input: Project):
    return result(await input.request("workflows/test-environments"))


@workflow("test_environment_save", 17, TestSite, "Add or replace a test site with its build and workflow grants. Never accepts a production address. Library owner only.")
async def workflow_test_environment_save(input: TestSite):
    return result(await input.request("workflows/test-environments", body=input.payload()))
