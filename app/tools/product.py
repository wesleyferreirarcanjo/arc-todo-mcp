from __future__ import annotations

from typing import Any

from pydantic import Field

from app.arc_todo_client import arc_todo_client
from app.board_scope import resolve_board_scope
from app.tool_registry import CallerTokenInput, register_tool

PRODUCT_FIELDS = (
    "id",
    "kind",
    "parentId",
    "title",
    "summary",
    "links",
    "hash",
    "body",
    "updatedAt",
)


class ProductProjectInput(CallerTokenInput):
    organization_id: str | None = Field(
        default=None,
        description="Organization UUID or slug. Optional when project is an acronym/slug.",
    )
    project_id: str | None = Field(
        default=None, description="Project UUID, acronym, slug, or name."
    )
    project: str | None = Field(
        default=None,
        description="Project acronym, slug, or name (e.g. arc).",
    )


class GetProjectProductInput(ProductProjectInput):
    q: str | None = Field(
        default=None,
        max_length=200,
        description="Search titles, summaries, terms, rules, cases and limitations. Bodies are never returned by search.",
    )
    kind: str | None = Field(
        default=None,
        description="concept | module | feature | technical_concept | implementation | rule | okf | glossary | image",
    )
    parent_id: str | None = Field(
        default=None, description="Only direct children of this record id."
    )
    ids: list[str] | None = Field(
        default=None,
        max_length=50,
        description="Exact record ids (max 50). Required to read body.",
    )
    fields: list[str] | None = Field(
        default=None,
        description="Fields to return: " + ", ".join(PRODUCT_FIELDS) + ". Default is the index without body.",
    )
    cursor: str | None = Field(
        default=None, description="next value from the previous page."
    )
    limit: int | None = Field(default=None, ge=1, le=200, description="Page size (1-200, default 100).")


class UpdateProjectProductInput(ProductProjectInput):
    base_revision: int = Field(
        ge=0, description="revision from your last read (0 for an empty Product)."
    )
    upserts: list[dict[str, Any]] = Field(
        min_length=1,
        max_length=100,
        description=(
            "Complete changed records {id, kind, parentId, title, summary, links, body}. "
            "Omitted records stay as they are; identical records are skipped."
        ),
    )


async def _product_path(input: ProductProjectInput) -> str:
    org_id, project_id = await resolve_board_scope(
        arc_todo_client,
        organization_id=input.organization_id,
        project_id=input.project_id,
        project=input.project,
        use_last=True,
        required=True,
    )
    return f"/organizations/{org_id}/projects/{project_id}/product"


@register_tool(
    key="get_project_product",
    group="product",
    display_name="Get project Product",
    description=(
        "Read a project's Product explanations. Default is one page of the index "
        "{revision, items:[{id,kind,parentId,title,summary,links,hash}], next}; filter with q, "
        "kind or parent_id. Pass ids + fields (e.g. fields=[\"id\",\"body\"]) to read only the "
        "bodies you need. Never pages automatically."
    ),
    sort_order=240,
    input_model=GetProjectProductInput,
)
async def get_project_product(input: GetProjectProductInput) -> str:
    unknown = [f for f in input.fields or [] if f not in PRODUCT_FIELDS]
    if unknown:
        raise ValueError(f"Unknown Product field: {', '.join(unknown)}")
    params = {
        k: v
        for k, v in {
            "q": input.q,
            "kind": input.kind,
            "parentId": input.parent_id,
            "ids": ",".join(input.ids) if input.ids else None,
            "fields": ",".join(input.fields) if input.fields else None,
            "cursor": input.cursor,
            "limit": input.limit,
        }.items()
        if v not in (None, "")
    }
    data = await arc_todo_client.request("GET", await _product_path(input), params=params)
    return arc_todo_client.format_result(data)


@register_tool(
    key="update_project_product",
    group="product",
    display_name="Update project Product",
    description=(
        "Add or change Product records in one all-or-nothing batch. Send only changed, "
        "complete records with the base_revision you read. Reply: {revision, changedIds, "
        "unchangedCount}. A conflict names the current revision: read the affected ids "
        "again and retry; never resend the whole Product."
    ),
    sort_order=241,
    input_model=UpdateProjectProductInput,
)
async def update_project_product(input: UpdateProjectProductInput) -> str:
    data = await arc_todo_client.request(
        "PATCH",
        await _product_path(input),
        json_body={"base_revision": input.base_revision, "upserts": input.upserts},
    )
    return arc_todo_client.format_result(data)
