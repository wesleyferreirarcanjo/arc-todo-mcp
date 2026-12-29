import re
from typing import Annotated, Literal
from uuid import UUID

from mcp.server.lowlevel.helper_types import ReadResourceContents
from pydantic import BaseModel, Field

from app.arc_todo_client import arc_todo_client

from app.tool_registry import register_tool
from app.tools.workflows import Project, result

Key = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")]
Ref = Annotated[str, Field(pattern=r"^[a-z]+:[A-Za-z0-9_.-]{1,128}$")]
Cursor = Annotated[str, Field(pattern=r"^[0-9]{1,4}$")]


class Options(BaseModel, extra="forbid"):
    modelPolicy: Key | None = None
    locale: Key | None = None
    persona: Key | None = None
    theme: Key | None = None
    renderer: Key | None = None
    ruleVersion: Key | None = None


class Unit(BaseModel, extra="forbid"):
    unitId: Key
    outputContract: Key
    dependsOn: list[Key] | None = Field(None, max_length=100)
    inputRefs: list[Ref] | None = None
    options: Options | None = None
    approval: Key | None = Field(None, description="Use pending to request approval, then the approved fingerprint.")
    effectKey: Key | None = Field(None, description="Stable external effect key. Reconcile before retrying.")
    estimatedTokens: int | None = Field(None, ge=0, le=10**9)


class Scope(BaseModel, extra="forbid"):
    units: list[Unit] = Field(min_length=1, max_length=1000)


class Graph(Project):
    product: Key
    scope: Scope
    sourceRefs: list[Ref] = Field(max_length=1000, description="product:recordId, workflow:uuid, task:uuid, source:uuid or asset:uuid.")
    options: Options | None = None


class Plan(Graph):
    cursor: Cursor | None = None


class Start(Graph):
    requestId: Key
    planDigest: str = Field(pattern=r"^[a-f0-9]{64}$")


class Job(Project):
    jobId: UUID


class Status(Job):
    fields: list[Literal["units", "resultRefs", "usage"]] | None = None
    cursor: Cursor | None = None


class Mutation(Job):
    requestId: Key


class Claim(Mutation):
    unitId: Key
    workerId: Key


class Resume(Mutation):
    expectedRevision: int = Field(ge=1)
    reconciledKeys: list[Key] | None = Field(None, description="Keys confirmed to have had no external effect.")


class Usage(BaseModel, extra="forbid"):
    estimatedTokens: int | None = Field(None, ge=0)
    reportedTokens: int | None = Field(None, ge=0)
    durationMs: int | None = Field(None, ge=0)
    cacheHits: int | None = Field(None, ge=0)


class Checkpoint(Mutation):
    unitId: Key
    lease: UUID
    expectedRevision: int = Field(ge=1)
    state: Literal["succeeded", "failed", "blocked"]
    resultRefs: list[Ref] = Field(max_length=32)
    usage: Usage | None = None
    decision: Literal["approved", "rejected", "pending"] | None = None


def generation(name, order, model, description):
    async def handle(input):
        return result(await input.request("generation/" + name, body=input.payload()))

    register_tool(key="generation_" + name, group="generation", display_name="Generation " + name,
                  sort_order=270 + order, input_model=model, description=description)(handle)


generation("plan", 0, Plan, "Preview reuse and estimates without starting work. Use only identifiers and references.")
generation("start", 1, Start, "Confirm a preview with identical graph and digest. Reuse requestId only for retries.")
generation("status", 2, Status, "Page through your job, pending decisions, ready work and usage.")
generation("claim", 3, Claim, "Lease one ready unit. Use its unitRevision for checkpoint.")
generation("checkpoint", 4, Checkpoint, "Finish a leased unit with verified result references and optional usage.")
generation("cancel", 5, Mutation, "Stop a job and invalidate outstanding leases.")
generation("resume", 6, Resume, "Recheck sources and resume unfinished work at the current job revision.")


class SourceScope(BaseModel, extra="forbid"):
    kind: Literal["product", "workflow", "diagram", "design", "capture", "code", "okf", "saved", "asset"]
    product: Key | None = None
    runId: UUID | None = None
    target: Literal["web", "desktop", "mobile"] = "web"
    ids: list[Key] | None = Field(None, max_length=10)


class Sources(Project):
    jobId: UUID | None = None
    scope: SourceScope
    fields: list[Literal["body", "excerpt", "capture"]] | None = None
    cursor: str | None = Field(None, max_length=200)


class Source(BaseModel, extra="forbid"):
    kind: Literal["code", "okf", "diagram", "design", "workflow", "capture"]
    verification: Literal["verified", "missing"]
    id: UUID | None = None
    locator: str | None = Field(None, max_length=240)
    excerpt: str | None = Field(None, max_length=2048)
    revision: Key | None = None
    contentHash: str | None = Field(None, pattern=r"^[a-f0-9]{64}$")
    runId: UUID | None = None
    branchId: str | None = Field(None, max_length=200)
    clipRef: Ref | None = None


class SourceSave(Mutation):
    unitId: Key
    lease: UUID
    records: list[Source] = Field(min_length=1, max_length=20)


class FileMetadata(BaseModel, extra="forbid"):
    runId: UUID | None = None
    purpose: Literal["narration", "diagram", "screenshot", "pdf", "video"] | None = None
    mime: str | None = Field(None, max_length=64)
    size: int | None = Field(None, ge=12, le=32 * 1024 * 1024)
    sha256: str | None = Field(None, pattern=r"^[a-f0-9]{64}$")
    consent: bool | None = None
    sanitized: bool | None = None
    complete: bool | None = None
    masked: bool | None = None
    sourceRefs: list[Ref] | None = Field(None, max_length=100)


class Asset(Job):
    operation: Literal["prepare", "finalize", "inspect", "fetch", "bind"]
    ref: Ref | None = None
    unitId: Key | None = None
    lease: UUID | None = None
    requestId: Key | None = None
    metadata: FileMetadata | None = None
    transfer: Literal["host", "resource"] | None = Field(
        None, description="Host uploads multipart file to transferPath with caller JWT. Read downloads via MCP resource or host GET.")


generation("sources", 7, Sources, "List maps, then scope by product and named ids. Use capture with runId for actual visits and gaps.")
generation("source_save", 8, SourceSave, "Save verified source digests or explicit missing files. Only non-secret excerpts and repo-relative paths.")


@register_tool(key="generation_asset", group="generation", display_name="Generation asset", sort_order=279,
               input_model=Asset, description="Bind a leased unit to a runId for consented recording. Prepare and finalize private uploads or inspect and fetch approved assets. Never pass file bytes.")
async def asset(input: Asset):
    if (input.operation == "prepare" and input.transfer != "host") or (input.operation == "fetch" and not input.transfer):
        return result({"gap": "private-transfer-unavailable"})
    response = await input.request("generation/asset", body=input.payload("transfer"))
    if input.operation == "fetch" and input.transfer == "resource":
        response["uri"] = "arc-generation://private" + response.pop("transferPath")
    return result(response)


async def read_asset(uri: str):
    match = re.fullmatch(r"arc-generation://private/projects/([a-f0-9-]{36})/generation/transfer/([a-f0-9-]{36})", uri)
    if not match:
        raise ValueError("Invalid private generation resource.")
    project, transfer = map(UUID, match.groups())
    data, mime, _ = await arc_todo_client.download(f"/projects/{project}/generation/transfer/{transfer}")
    return [ReadResourceContents(content=data, mime_type=mime)]
