from __future__ import annotations

from typing import Any

from pydantic import Field, model_validator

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


MAP_ID_FIELD = Field(
    pattern=r"^[a-z0-9][a-z0-9-]{0,62}$",
    description="Product map id inside the project (e.g. cloud). list_project_product_maps lists them.",
)


class GetProjectProductInput(ProductProjectInput):
    map_id: str = MAP_ID_FIELD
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
    map_id: str = MAP_ID_FIELD
    base_revision: int = Field(
        ge=0, description="revision of this map from your last read (0 for a new map)."
    )
    name: str | None = Field(
        default=None,
        min_length=1,
        max_length=80,
        description="Map display name. Required to create a map; renames an existing one.",
    )
    upserts: list[dict[str, Any]] = Field(
        default_factory=list,
        max_length=100,
        description=(
            "Complete changed records {id, kind, parentId, title, summary, links, body}. "
            "Omitted records stay as they are; identical records are skipped."
        ),
    )

    @model_validator(mode="after")
    def _something_to_change(self) -> "UpdateProjectProductInput":
        if not self.upserts and self.name is None:
            raise ValueError("Send upserts, a name, or both.")
        return self


class DeleteProjectProductMapInput(ProductProjectInput):
    map_id: str = MAP_ID_FIELD


async def _products_path(input: ProductProjectInput) -> str:
    org_id, project_id = await resolve_board_scope(
        arc_todo_client,
        organization_id=input.organization_id,
        project_id=input.project_id,
        project=input.project,
        use_last=True,
        required=True,
    )
    return f"/organizations/{org_id}/projects/{project_id}/products"


@register_tool(
    key="list_project_product_maps",
    group="product",
    display_name="List project Product maps",
    description=(
        "List a project's Product maps {items:[{id,name,revision,updatedAt}]}. A project holds "
        "one map per product it ships; records never cross maps."
    ),
    sort_order=239,
    input_model=ProductProjectInput,
)
async def list_project_product_maps(input: ProductProjectInput) -> str:
    data = await arc_todo_client.request("GET", await _products_path(input))
    return arc_todo_client.format_result(data)


@register_tool(
    key="get_project_product",
    group="product",
    display_name="Get project Product",
    description=(
        "Read one Product map of a project. Default is one page of the index "
        "{revision, name, items:[{id,kind,parentId,title,summary,links,hash}], next}; filter with q, "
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
    path = f"{await _products_path(input)}/{input.map_id}"
    data = await arc_todo_client.request("GET", path, params=params)
    return arc_todo_client.format_result(data)


@register_tool(
    key="update_project_product",
    group="product",
    display_name="Update project Product",
    description=(
        "Add or change records of one Product map in one all-or-nothing batch; pass name to "
        "create the map. Send only changed, complete records with that map's base_revision. "
        "Reply: {revision, changedIds, unchangedCount}. A conflict names the current revision: "
        "read the affected ids again and retry; never resend the whole map."
    ),
    sort_order=241,
    input_model=UpdateProjectProductInput,
)
async def update_project_product(input: UpdateProjectProductInput) -> str:
    body: dict[str, Any] = {"base_revision": input.base_revision}
    if input.name is not None:
        body["name"] = input.name
    if input.upserts:
        body["upserts"] = input.upserts
    data = await arc_todo_client.request(
        "PATCH", f"{await _products_path(input)}/{input.map_id}", json_body=body
    )
    return arc_todo_client.format_result(data)


@register_tool(
    key="delete_project_product_map",
    group="product",
    display_name="Delete project Product map",
    description="Delete one Product map and every record in it. Cannot be undone.",
    sort_order=242,
    input_model=DeleteProjectProductMapInput,
)
async def delete_project_product_map(input: DeleteProjectProductMapInput) -> str:
    data = await arc_todo_client.request(
        "DELETE", f"{await _products_path(input)}/{input.map_id}"
    )
    return arc_todo_client.format_result(data)
