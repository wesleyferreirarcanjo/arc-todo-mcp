from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, Field

from app.tool_registry import register_tool
from app.tools.generation import Cursor, Key, Ref
from app.tools.workflows import Project, result

Audience = Literal["user", "owner", "developer"]
Locale = Annotated[str, Field(pattern=r"^[a-z]{2,3}(-[A-Z]{2})?$")]


class Topic(BaseModel, extra="forbid"):
    topic: Key
    audience: Audience
    sourceRefs: list[Ref] = Field(default_factory=list, max_length=24)


class Plan(Project):
    product: Key
    audiences: list[Audience] = Field(min_length=1, max_length=3)
    locales: list[Locale] = Field(min_length=1, max_length=8)
    scope: list[Topic] | None = Field(None, min_length=1, max_length=200)


class Edition(Project):
    editionId: Key


class Get(Edition):
    ids: list[Key] | None = Field(None, min_length=1, max_length=20)
    fields: list[Literal["body", "original"]] | None = None
    cursor: Cursor | None = None
    revision: int | None = Field(None, ge=1)


class Figure(BaseModel, extra="forbid"):
    ref: Ref
    caption: str = Field(min_length=1, max_length=400)
    diagramRef: Ref | None = None
    nodeIds: list[str] | None = Field(None, min_length=1, max_length=50)


class Step(BaseModel, extra="forbid"):
    action: str = Field(min_length=1, max_length=500)
    result: str = Field(min_length=1, max_length=1000)
    captureRef: Ref


class Chapter(Topic):
    locale: Locale
    title: str = Field(min_length=1, max_length=160)
    text: str = Field(min_length=1, max_length=50000)
    example: str = Field(min_length=1, max_length=3000)
    assetRefs: list[Ref] = Field(default_factory=list, max_length=12)
    figures: list[Figure] = Field(default_factory=list, max_length=12)
    steps: list[Step] = Field(default_factory=list, max_length=16)


class Generate(Edition):
    jobId: UUID
    unitId: Key
    lease: UUID
    baseRevision: int = Field(ge=0)
    requestId: Key
    chapters: list[Chapter] = Field(min_length=1, max_length=10)


class Decision(Edition):
    revision: int = Field(ge=1)
    requestId: Key


class Edit(Decision):
    id: str = Field(pattern=r"^[a-f0-9]{24}$")
    title: str = Field(min_length=1, max_length=160)
    text: str = Field(min_length=1, max_length=50000)
    example: str = Field(min_length=1, max_length=3000)
    editSource: Literal["verbatim_user_edit"] = Field(exclude=True, description="Confirm that the user supplied the exact changes. Never attest to AI-written edits.")


class Review(Decision):
    ids: list[Key] | None = Field(None, min_length=1, max_length=20)
    decision: Literal["approve", "reject"]


Color = Annotated[str, Field(pattern=r"^#[0-9A-Fa-f]{6}$")]
Family = Annotated[str, Field(min_length=1, max_length=100)]
Corner = Annotated[float, Field(ge=0, le=12)]


class Look(BaseModel, extra="forbid"):
    cover: Color | None = None
    coverText: Color | None = None
    text: Color | None = None
    muted: Color | None = None
    line: Color | None = None
    accent: Color | None = None
    note: Color | None = None
    display: Family | None = Field(None, description="Heading font family uploaded to the project Design")
    body: Family | None = Field(None, description="Text font family uploaded to the project Design")
    corners: list[Corner] | None = Field(None, min_length=4, max_length=4, description="Millimetres from top left, clockwise")
    logo: UUID | None = Field(None, description="Design image asset that reads on the cover color")
    shot: UUID | None = Field(None, description="Design image asset of a real screen for the cover")


class Export(Decision):
    audiences: list[Audience] = Field(min_length=1, max_length=3)
    locale: Locale
    look: Look | None = Field(None, description="The product's own look. Saved for later exports; omit to keep the saved one.")


def documentation(name, order, model, description):
    async def handle(input):
        return result(await input.request("documentation/" + name, body=input.payload()))

    register_tool(key="documentation_" + name, group="generation", display_name="Documentation " + name,
                  sort_order=310 + order, input_model=model, description=description)(handle)


documentation("plan", 0, Plan, "Outline a Product map by audience and locale. Supply scope for custom topics and dependencies.")
documentation("get", 1, Get, "Page through a manual or read body and original by chapter ID. Check revision and gaps.")
documentation("generate", 2, Generate, "Save caller-authored drafts under a generation lease. Cite product: IDs and verified source: refs. Pair diagram assets with diagramRef and nodeIds. Steps require passed captures. Human prose is preserved.")
documentation("review", 3, Review, "Approve or reject the selected chapters at this revision. Omitting ids reviews all chapters. No publication.")
documentation("export", 4, Export, "Render approved chapters in one language for the requested audiences, in the product's saved look. Use returned jobId and ref with generation_asset fetch for private download.")
documentation("edit", 5, Edit, "Save an exact user edit as protected human prose at the current revision. Copy unchanged fields verbatim from documentation_get. For any AI-written changes use documentation_generate instead. Returns the chapter to draft.")
