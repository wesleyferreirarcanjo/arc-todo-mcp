from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

from app.goal_link import link_goal
from app.tool_registry import register_tool
from app.tools.generation import Key, Mutation, Ref
from app.tools.workflows import Project, result


class Library(Project):
    product: Key | None = None
    locale: Key | None = None
    cursor: str | None = Field(None, pattern=r"^\d{1,6}$")


class Voice(BaseModel, extra="forbid"):
    provider: str = Field(max_length=128)
    model: str = Field(max_length=128)
    version: str = Field(max_length=128)
    voice: str = Field(max_length=128)
    delivery: str = Field(max_length=128)
    pronunciation: str | None = Field(None, max_length=256)
    consent: bool = Field(description="Confirm voice, provider, cost and transfer approval first.")


class Point(BaseModel, extra="forbid"):
    x: float = Field(ge=0, le=1)
    y: float = Field(ge=0, le=1)


class Focus(Point):
    atMs: int = Field(ge=0, le=30000)


class Node(Point):
    id: str = Field(max_length=128)


class Scene(BaseModel, extra="forbid"):
    id: Key
    chapterId: Key | None = None
    script: str = Field(min_length=1, max_length=120, description="One localized sentence, also used for timed captions.")
    sourceRefs: list[Ref] = Field(min_length=1, max_length=10)
    visualRef: Ref = Field(description="Approved footage asset or diagram asset linked to a verified diagram source.")
    startMs: int = Field(ge=0, le=30000)
    endMs: int = Field(ge=250, le=30000, description="Cut idle waits. For diagrams start at zero and allow at least 1s per node.")
    pauseMs: int | None = Field(None, ge=0, le=30000)
    redacted: bool | None = None
    focus: Focus | None = Field(None, description="Clip action time and normalized target.")
    nodes: list[Node] | None = Field(None, min_length=1, max_length=12, description="Ordered diagram request path with normalized targets.")
    voice: Voice | None = None
    audioRef: Ref | None = Field(None, description="Private narration asset. Omit to reuse exact approved speech or wait.")


class Generate(Mutation):
    unitId: Key
    lease: UUID
    baseRevision: int = Field(ge=0)
    lesson: str = Field(pattern=r"^(architecture|intro|setup|administration|(?:workflow|technical)\.[\w.-]+)$", max_length=128)
    title: str = Field(max_length=128)
    brand: str = Field(max_length=40)
    locale: Key
    scenes: list[Scene] = Field(min_length=1, max_length=24)
    goal_id: str | None = Field(None, max_length=50)


class Revision(Project):
    tutorialId: UUID
    revision: int = Field(ge=1)


class Get(Revision):
    sceneIds: list[Key] | None = Field(None, max_length=24)
    fields: list[Literal["script", "voice", "visual", "sources"]] | None = None
    cursor: str | None = Field(None, pattern=r"^\d{1,6}$")


class Render(Revision):
    format: Literal["webm", "mp4"]
    requestId: Key


class Retake(Revision):
    sceneId: Key
    script: str = Field(min_length=1, max_length=120)
    requestId: Key


def tutorial(name, order, model, description):
    async def handle(input):
        data = await input.request("generation/tutorials/" + name, body=input.payload("goal_id"))
        goal_id = getattr(input, "goal_id", None)
        if goal_id and data.get("tutorialId"):
            data = {**data, **await link_goal(goal_id, "video", f"tutorial-{data['tutorialId']}")}
        return result(data)

    register_tool(key="tutorial_" + name, group="generation", display_name="Tutorial " + name,
                  sort_order=330 + order, input_model=model, description=description)(handle)


tutorial("list", 0, Library, "List your latest tutorial revisions and source freshness by product and language.")
tutorial("generate", 1, Generate, "Save one lesson on a generation lease. Use workflow.<journey> or architecture for stack, data and deployment. Ask before changing voice, provider, model or cost. Never send media bytes.")
tutorial("get", 2, Get, "Preview scenes and render references. Fetch private assets with generation_asset using the returned jobId.")
tutorial("render", 3, Render, "Render in a visible signed-in project tab. Use generation_status, generation_cancel or generation_resume on the returned jobId.")
tutorial("retake", 4, Retake, "Revise one caption and script. Only this scene awaits new narration.")
