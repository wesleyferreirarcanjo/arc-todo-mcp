from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, Field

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
    sourceRefs: list[Ref] = Field(max_length=1000, description="product:recordId, workflow:uuid or task:uuid.")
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
