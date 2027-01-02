from __future__ import annotations

from typing import Any, Literal

from pydantic import Field, model_validator

from app.arc_todo_client import arc_todo_client
from app.board_scope import resolve_board_scope
from app.task_id_resolver import UUID_PATTERN, resolve_task_scope
from app.tool_registry import CallerTokenInput, register_tool


class SaveDiscussionInput(CallerTokenInput):
    organization_id: str | None = Field(
        default=None,
        description="UUID or slug. Optional when project is an acronym/slug.",
    )
    project_id: str | None = Field(
        default=None, description="UUID, acronym, slug or name."
    )
    project: str | None = Field(
        default=None, description="Acronym, slug or name."
    )
    title: str = Field(min_length=1, max_length=200)
    blocks: list[dict[str, Any]] = Field(
        min_length=1,
        max_length=60,
        description="The whole page; replaces the old blocks.",
    )
    discussion_id: str | None = Field(
        default=None,
        pattern=UUID_PATTERN.pattern,
        description="Change this page, not a new one.",
    )
    base_revision: int | None = Field(
        default=None,
        ge=1,
        description="From your last read. Required with discussion_id.",
    )
    follows: str | None = Field(
        default=None,
        pattern=UUID_PATTERN.pattern,
        description="New next page after this one; the earlier pages stay.",
    )
    goal_ids: list[str] | None = Field(
        default=None,
        max_length=100,
        description="Goals the page plans.",
    )
    idea_ids: list[str] | None = Field(default=None, max_length=20, description="Ideas it asks about.")
    system: str | None = Field(
        default=None, max_length=200, description="System it plans."
    )

    @model_validator(mode="after")
    def _revision_with_id(self) -> "SaveDiscussionInput":
        if self.discussion_id and self.base_revision is None:
            raise ValueError("base_revision is required with discussion_id.")
        if self.discussion_id and self.follows:
            raise ValueError("Use discussion_id to change a page, or follows to add the next one.")
        return self


class GetDiscussionInput(CallerTokenInput):
    discussion_id: str = Field(pattern=UUID_PATTERN.pattern)
    include: Literal["blocks"] | None = Field(
        default=None, description='"blocks" also returns the page blocks.'
    )


def _url(discussion_id: str, org_id: str, project_id: str) -> str:
    return f"/discuss/{discussion_id}?org={org_id}&project={project_id}"


@register_tool(
    key="save_discussion",
    group="tasks",
    display_name="Save discussion page",
    description=(
        "Show a plan as a page a person answers. Returns {id, url, revision}; url is a path on "
        "the Arc Todo web app. Each block has a stable id, kind, title?, when?: text{text}; "
        "steps{steps:[{id,title,what?,gets?,built?}]}; choice{question,why?,"
        "options:[{id,label,what?,recommended?,html? | design_page_id?,design_board_id?}]}; compare{question?,options:[...+good[],bad[]]}; "
        "several{like choice, any recommended}; amount{question,why?,min,max,step,suggested?,unit?,"
        "results?:[{id,label,per,plus?,unit?,when?}]} (result = amount*per+plus); "
        "flow{nodes:[{id,label,when?}],edges:[{from,to,label?,when?}]}; "
        "lanes{lanes:[{id,label,when?,items:[{id,label,state?,when?}]}],summary?:[{text,when?}]} "
        "(state: working|waits|needs_you|done); table{columns[],rows[][]}; "
        "picture{evidence_id | design_page_id, design_board_id?}; sketch{html}; note{}. html is drawn "
        "in the project's look. when = "
        "{questionBlockId:[optionId]} names an earlier choice, compare or several (flow/lanes "
        "parts: a later one too), never amount. several answer [] = none of these. At most one "
        "recommended in choice/compare. No other fields. "
        "Answers survive new revisions; a changed question is marked stale. "
        "On a 409 read again, then redo."
    ),
    sort_order=390,
    input_model=SaveDiscussionInput,
)
async def save_discussion(input: SaveDiscussionInput) -> str:
    org_id, project_id = await resolve_board_scope(
        arc_todo_client,
        organization_id=input.organization_id,
        project_id=input.project_id,
        project=input.project,
        use_last=True,
        required=True,
    )
    path = f"/organizations/{org_id}/projects/{project_id}/discussions"
    body: dict[str, Any] = {"title": input.title, "blocks": input.blocks}
    if input.goal_ids is not None:
        body["goal_ids"] = [
            (await resolve_task_scope(arc_todo_client, goal))["task_id"]
            for goal in input.goal_ids
        ]
    if input.idea_ids is not None:
        body["idea_ids"] = input.idea_ids
    if input.system is not None:
        body["system"] = input.system
    if input.follows:
        body["follows"] = input.follows
    if input.discussion_id:
        body["base_revision"] = input.base_revision
        data = await arc_todo_client.request(
            "PUT", f"{path}/{input.discussion_id}", json_body=body
        )
    else:
        data = await arc_todo_client.request("POST", path, json_body=body)
    return arc_todo_client.format_result(
        {
            "id": data["id"],
            "url": _url(data["id"], org_id, project_id),
            "revision": data["revision"],
        }
    )


@register_tool(
    key="get_discussion",
    group="tasks",
    display_name="Get discussion answers",
    description=(
        "Read a discussion page: answers in words, open questions, stale answers. "
        "pages lists every page of a longer discussion; changed = edited "
        "after the newest page. include=\"blocks\" also reads the page, to change it."
    ),
    sort_order=391,
    input_model=GetDiscussionInput,
)
async def get_discussion(input: GetDiscussionInput) -> str:
    data = await arc_todo_client.request("GET", f"/discussions/{input.discussion_id}")
    result = {
        "id": data["id"],
        "url": _url(data["id"], data["organization_id"], data["project_id"]),
        "title": data["title"],
        "revision": data["revision"],
        "state": data["state"],
        "goal_ids": data["task_ids"],
        **data["summary"],
    }
    if len(data.get("pages", [])) > 1:
        result["pages"] = data["pages"]
    if input.include == "blocks":
        result["blocks"] = data["blocks"]
    return arc_todo_client.format_result(result)
