"""Design inspection: compact outlines, resolved layers, board images and layout findings.

Reads only. Saved boards render in the API's isolated headless browser with the web Preview
renderer; a live source needs a paired session and is never answered with saved pixels.
"""

from __future__ import annotations

from typing import Any, Literal

from mcp.types import ImageContent, TextContent
from pydantic import BaseModel, Field

from app.arc_todo_client import arc_todo_client
from app.tool_registry import CallerTokenInput, register_tool

StateKind = Literal["default", "hover", "focus", "press", "selected", "expanded", "menu"]
MAX_CHECK_WIDTHS = 4


class DesignState(BaseModel):
    kind: StateKind = Field(description="Interaction state to show")
    node_id: str | None = Field(
        default=None, description="Layer with the Preview action (required unless default)"
    )


class DesignRegion(BaseModel):
    x: float = Field(description="Left edge, board pixels")
    y: float = Field(description="Top edge, board pixels")
    w: float = Field(gt=0, description="Width, board pixels")
    h: float = Field(gt=0, description="Height, board pixels")


class DesignPageRef(CallerTokenInput):
    organization_id: str = Field(description="Organization UUID")
    project_id: str = Field(description="Project UUID")
    page_id: str = Field(description="Design page UUID")


class DesignOutlineInput(DesignPageRef):
    board_id: str | None = Field(default=None, description="Only this top-level board")
    depth: int | None = Field(
        default=None, ge=0, le=64, description="Levels below the boards; deeper layers become a count"
    )


class DesignBoardInput(DesignPageRef):
    board_id: str = Field(description="Top-level board (or copy) id from get_design_outline")
    width: int | None = Field(
        default=None, ge=1, le=4096, description="Render width in px (default: the board's own)"
    )
    variant: str | None = Field(default=None, description="Variant name for a board with variants")
    state: DesignState | None = Field(default=None, description="Interaction state to show")
    source: Literal["saved", "live"] = Field(
        default="saved",
        description="saved: the stored page. live: a draft the designer shared (needs session_id and draft_revision)",
    )
    session_id: str | None = Field(default=None, description="Live review session id")
    draft_revision: str | None = Field(default=None, description="Live draft revision")


class RenderDesignBoardInput(DesignBoardInput):
    since: str | None = Field(
        default=None,
        description="revision from an earlier read: returns unchanged, or only the changed area",
    )
    time_ms: int | None = Field(
        default=None, ge=0, description="Animation timestamp (resting state until animations play)"
    )


class RenderDesignRegionInput(DesignBoardInput):
    region: DesignRegion = Field(description="Area of the board to return")


class InspectDesignNodeInput(DesignBoardInput):
    node_ids: list[str] = Field(
        min_length=1,
        max_length=50,
        description="Layer ids (copies' inner layers use copy/inner ids) to resolve",
    )


class CheckDesignLayoutInput(DesignBoardInput):
    widths: list[int] | None = Field(
        default=None,
        min_length=1,
        max_length=MAX_CHECK_WIDTHS,
        description="Widths to check, first is the baseline (default: the board's own)",
    )


def _page_path(input: DesignPageRef) -> str:
    return (
        f"/organizations/{input.organization_id}/projects/{input.project_id}"
        f"/design/pages/{input.page_id}"
    )


def _inspect_body(input: DesignBoardInput, **extra: Any) -> dict[str, Any]:
    body: dict[str, Any] = {"board_id": input.board_id, "source": input.source}
    for key in ("width", "variant", "session_id", "draft_revision"):
        value = getattr(input, key)
        if value is not None:
            body[key] = value
    if input.state is not None:
        body["state"] = input.state.model_dump(exclude_none=True)
    body.update({k: v for k, v in extra.items() if v is not None})
    return body


async def _inspect(input: DesignBoardInput, **extra: Any) -> dict[str, Any]:
    return await arc_todo_client.request(
        "POST", f"{_page_path(input)}/inspect", json_body=_inspect_body(input, **extra)
    )


def _with_image(data: dict[str, Any]) -> list[Any]:
    image = data.pop("image_base64", None)
    parts: list[Any] = [TextContent(type="text", text=arc_todo_client.format_result(data))]
    if image:
        parts.append(ImageContent(type="image", data=image, mimeType="image/png"))
    return parts


@register_tool(
    key="get_design_outline",
    group="design",
    display_name="Get design outline",
    description=(
        "Compact outline of a Design page: ids, names, types, hierarchy and saved bounds [x,y,w,h]. "
        "Copies stay one line (ref = component id, variant, override count); styles and image data are left out. "
        "Start here, then inspect_design_node or render_design_board for details."
    ),
    sort_order=213,
    input_model=DesignOutlineInput,
)
async def get_design_outline(input: DesignOutlineInput) -> str:
    params: dict[str, Any] = {}
    if input.board_id:
        params["boardId"] = input.board_id
    if input.depth is not None:
        params["depth"] = input.depth
    data = await arc_todo_client.request(
        "GET", f"{_page_path(input)}/outline", params=params or None
    )
    return arc_todo_client.format_result(data)


@register_tool(
    key="inspect_design_node",
    group="design",
    display_name="Inspect design layers",
    description=(
        "Resolved properties (copies and overrides applied) and measured box of chosen layers on a board, "
        "at a width or interaction state. No image."
    ),
    sort_order=214,
    input_model=InspectDesignNodeInput,
)
async def inspect_design_node(input: InspectDesignNodeInput) -> str:
    data = await _inspect(input, image=False, node_ids=input.node_ids)
    return arc_todo_client.format_result(data)


@register_tool(
    key="render_design_board",
    group="design",
    display_name="Render design board",
    description=(
        "PNG of a board exactly as Preview shows it, at a width, variant or interaction state "
        "(hover, focus, press, selected, expanded, menu), plus grouped layout findings and its revision. "
        "Pass since=<revision> on repeat reads: unchanged boards return no image, edits return only the changed area. "
        "Unsupported states and missing images are listed under unsupported."
    ),
    sort_order=215,
    input_model=RenderDesignBoardInput,
)
async def render_design_board(input: RenderDesignBoardInput) -> list[Any]:
    return _with_image(await _inspect(input, since=input.since, time_ms=input.time_ms))


@register_tool(
    key="render_design_region",
    group="design",
    display_name="Render design region",
    description="PNG of one area of a board (board pixels), rendered like render_design_board.",
    sort_order=216,
    input_model=RenderDesignRegionInput,
)
async def render_design_region(input: RenderDesignRegionInput) -> list[Any]:
    return _with_image(await _inspect(input, region=input.region.model_dump()))


def _finding_keys(findings: list[dict[str, Any]]) -> set[tuple[str, str]]:
    return {(f["code"], node) for f in findings for node in f.get("nodeIds", [])}


@register_tool(
    key="check_design_layout",
    group="design",
    display_name="Check design layout",
    description=(
        "Layout findings for a board at up to 4 widths: cut-off text, clipping, overlaps, low contrast, "
        "missing main components and images. Grouped with counts and layer ids; regressions lists what "
        "breaks at a width but not at the first one. Render a finding's region for a closer look."
    ),
    sort_order=217,
    input_model=CheckDesignLayoutInput,
)
async def check_design_layout(input: CheckDesignLayoutInput) -> str:
    widths: list[int | None] = list(input.widths or [None])
    results = []
    for width in widths:
        data = await _inspect(input.model_copy(update={"width": width}), image=False)
        results.append(
            {
                "width": data.get("width"),
                "findings": data.get("findings", []),
                "unsupported": data.get("unsupported", []),
            }
        )
    baseline = _finding_keys(results[0]["findings"])
    for row in results[1:]:
        new = sorted(_finding_keys(row["findings"]) - baseline)
        row["regressions"] = [{"code": code, "node_id": node} for code, node in new]
    return arc_todo_client.format_result(
        {"board_id": input.board_id, "revision": data.get("revision"), "widths": results}
    )
