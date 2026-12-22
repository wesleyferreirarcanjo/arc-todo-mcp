import json

import pytest
import respx
from httpx import Response

from app.arc_todo_client import ArcTodoApiError, arc_todo_client
from app.tool_registry import (
    MCP_TOOL_REGISTRY,
    ApplyDesignOpsInput,
    CreateDesignPageInput,
    DesignPageInput,
    DesignProjectInput,
    ListDesignPagesInput,
    UpdateDesignOrganizationInput,
    DesignReviewSessionInput,
    GetDesignReviewRequestsInput,
    ListDesignCommentsInput,
    PairDesignReviewInput,
    ProposeDesignReviewInput,
    SetDesignReviewStatusInput,
    ListDesignComponentsInput,
    ReplyDesignCommentInput,
    ResolveDesignCommentInput,
    SaveDesignVersionInput,
    UploadDesignFontInput,
    UploadDesignImageInput,
)
from app.tools.design_inspect import (
    CheckDesignLayoutInput,
    DesignOutlineInput,
    InspectDesignNodeInput,
    RenderDesignBoardInput,
    RenderDesignRegionInput,
    check_design_layout,
    get_design_outline,
    inspect_design_node,
    render_design_board,
    render_design_region,
)
from app.tools.handlers import (
    apply_design_ops,
    create_design_page,
    get_design,
    get_design_organization,
    update_design_organization,
    disconnect_design_review,
    get_design_review_requests,
    pair_design_review,
    propose_design_review,
    set_design_review_status,
    get_design_page,
    list_design_comments,
    list_design_components,
    list_design_pages,
    reply_design_comment,
    resolve_design_comment,
    save_design_version,
    upload_design_font,
    upload_design_image,
)

ORG = "57df4a79-d87d-40e1-9fb0-2da29d8ebecf"
PROJECT = "d576e04d-f683-4b88-a374-0aab28a4be10"
PAGE = "0c1e2d3a-4b5c-6789-abcd-ef0123456789"
COMMENT = "aaaaaaaa-4b5c-6789-abcd-ef0123456789"
BASE = f"http://api.test/organizations/{ORG}/projects/{PROJECT}/design"
IDS = {"organization_id": ORG, "project_id": PROJECT}


def _point_client(monkeypatch):
    monkeypatch.setenv("ARC_TODO_API_BASE_URL", "http://api.test")
    monkeypatch.setenv("ARC_TODO_ACCESS_TOKEN", "service-token")
    arc_todo_client._base_url = "http://api.test"
    arc_todo_client._token = "service-token"


def test_design_group_has_twenty_six_unique_tools():
    keys = [t.key for t in MCP_TOOL_REGISTRY if t.group == "design"]
    assert len(keys) == 26 and len(set(keys)) == 26
    assert len({t.key for t in MCP_TOOL_REGISTRY}) == len(MCP_TOOL_REGISTRY)


@pytest.mark.asyncio
@respx.mock
async def test_reads_hit_the_right_paths(monkeypatch, caller_auth):
    _point_client(monkeypatch)
    pages = respx.get(f"{BASE}/pages").mock(return_value=Response(200, json=[]))
    page = respx.get(f"{BASE}/pages/{PAGE}").mock(
        return_value=Response(200, json={"version": 3})
    )
    comps = respx.get(f"{BASE}/components").mock(return_value=Response(200, json=[]))
    await list_design_pages(ListDesignPagesInput(**IDS))
    await get_design_page(DesignPageInput(**IDS, page_id=PAGE))
    await list_design_components(ListDesignComponentsInput(**IDS))
    assert pages.called and page.called and comps.called


@pytest.mark.asyncio
@respx.mock
async def test_design_identity_and_page_filters(monkeypatch, caller_auth):
    _point_client(monkeypatch)
    stamp = "2026-11-01T00:00:00Z"
    fields = dict(name="Pricing", folder_id=COMMENT, tag_ids=[PAGE], task_ids=[PAGE, COMMENT])
    summary = dict(**fields, id=PAGE, design_id=PROJECT, created_at=stamp, updated_at=stamp,
                   version=1, kind="screen", sort_order=1, open_comment_count=0)
    respx.get(BASE).mock(return_value=Response(200, json={"id": PROJECT}))
    create = respx.post(f"{BASE}/pages").mock(return_value=Response(201, json=summary))
    pages = respx.get(f"{BASE}/pages").mock(return_value=Response(200, json=[summary]))
    respx.get(f"{BASE}/pages/{PAGE}").mock(return_value=Response(200, json=summary))
    assert json.loads(await get_design(DesignProjectInput(**IDS)))["id"] == PROJECT
    assert json.loads(await create_design_page(CreateDesignPageInput(**IDS, **fields))) == summary
    assert json.loads(create.calls[0].request.content) == fields
    assert json.loads(await get_design_page(DesignPageInput(**IDS, page_id=PAGE))) == summary
    assert json.loads(await list_design_pages(ListDesignPagesInput(**IDS))) == [summary]
    assert not pages.calls[0].request.url.query
    await list_design_pages(ListDesignPagesInput(
        **IDS, q="Billing", folder_id=COMMENT, tag_ids=[PAGE], task_ids=[PAGE, COMMENT],
        updated_from=stamp, updated_before="2026-11-02T00:00:00Z", has_open_comments=False,
    ))
    assert dict(pages.calls[1].request.url.params) == dict(
        q="Billing", folder_id=COMMENT, tag_ids=PAGE, task_ids=f"{PAGE},{COMMENT}",
        updated_from=stamp, updated_before="2026-11-02T00:00:00Z", has_open_comments="false",
    )
    await list_design_pages(ListDesignPagesInput(**IDS, review_status="changed_since_approval"))
    assert dict(pages.calls[2].request.url.params) == {"review_status": "changed_since_approval"}
    with pytest.raises(ValueError):
        ListDesignPagesInput(**IDS, review_status="rejected")


@pytest.mark.asyncio
@respx.mock
async def test_organization_actions(monkeypatch, caller_auth):
    _point_client(monkeypatch)
    url = f"{BASE}/organization"
    org = {"folders": [], "tags": []}
    respx.get(url).mock(return_value=Response(200, json=org))
    assert json.loads(await get_design_organization(DesignProjectInput(**IDS))) == org
    result = dict(**org, pages=[{"id": PAGE}])
    post = respx.post(url).mock(return_value=Response(200, json=result))
    for body in [
        dict(action="create_folder", name="Pay", parent_id=PAGE),
        dict(action="rename_folder", folder_id=PAGE, name="New"),
        dict(action="move_folder", folder_id=PAGE, parent_id=None),
        dict(action="delete_folder", folder_id=PAGE),
        dict(action="create_tag", name="Live", color="#123456"),
        dict(action="update_tag", tag_id=PAGE, color="#ab0123"),
        dict(action="delete_tag", tag_id=PAGE),
        dict(action="organize_pages", page_ids=[PAGE, COMMENT], folder_id=None,
             add_task_ids=[PAGE, COMMENT]),
        dict(action="organize_pages", page_ids=[PAGE], remove_tag_ids=[COMMENT]),
    ]:
        data = UpdateDesignOrganizationInput(**IDS, **body, arc_todo_token="private")
        assert json.loads(await update_design_organization(data)) == result
        request = post.calls[-1].request
        assert json.loads(request.content) == body
        assert request.headers["authorization"] == f"Bearer {caller_auth}"
    assert post.call_count == 9
    post.mock(return_value=Response(403, json={"message": "Denied"}))
    with pytest.raises(ArcTodoApiError, match="Denied"):
        await update_design_organization(data)


@pytest.mark.parametrize("body", [
    dict(action="delete_folder", folder_id="invalid"),
    dict(action="delete_folder", folder_id=PAGE, name="wrong"),
    dict(action="move_folder", folder_id=PAGE, parent_id=PAGE),
    dict(action="create_tag", name=" ", color="#123456"),
    dict(action="update_tag", tag_id=PAGE),
    dict(action="organize_pages", page_ids=[], folder_id=None),
    dict(action="organize_pages", page_ids=[PAGE]),
    dict(action="organize_pages", page_ids=[PAGE], doc={}),
    dict(action="organize_pages", page_ids=[PAGE], add_tag_ids=[PAGE], remove_tag_ids=[PAGE]),
    dict(action="organize_pages", page_ids=[PAGE], folder_id=None, before_page_id=PAGE),
])
def test_invalid_organization_actions(body):
    with pytest.raises(ValueError):
        UpdateDesignOrganizationInput(**IDS, **body)


def test_invalid_design_scope_and_filters():
    with pytest.raises(ValueError):
        DesignProjectInput(organization_id=ORG, project_id="../other")
    with pytest.raises(ValueError):
        ListDesignPagesInput(**IDS, tag_ids=["not-a-uuid"])
    with pytest.raises(ValueError):
        ListDesignPagesInput(**IDS, updated_from="2026-01-01")
    with pytest.raises(ValueError):
        ListDesignPagesInput(**IDS, updated_from="2026-01-02T00:00:00Z",
                             updated_before="2026-01-01T00:00:00Z")


@pytest.mark.asyncio
@respx.mock
async def test_create_page_and_upload_image(monkeypatch, caller_auth):
    _point_client(monkeypatch)
    create = respx.post(f"{BASE}/pages").mock(return_value=Response(201, json={"id": PAGE}))
    upload = respx.post(f"{BASE}/assets/base64").mock(
        return_value=Response(201, json={"id": "a"})
    )
    await create_design_page(CreateDesignPageInput(**IDS, name="Pricing"))
    await upload_design_image(
        UploadDesignImageInput(**IDS, filename="h.png", mime="image/png", data_base64="AAAA")
    )
    assert json.loads(create.calls[0].request.content) == {"name": "Pricing"}
    assert json.loads(upload.calls[0].request.content) == {
        "filename": "h.png",
        "mime": "image/png",
        "data_base64": "AAAA",
    }


@pytest.mark.asyncio
@respx.mock
async def test_upload_font_sends_the_face(monkeypatch, caller_auth):
    _point_client(monkeypatch)
    upload = respx.post(f"{BASE}/fonts").mock(return_value=Response(201, json={"id": "f"}))
    await upload_design_font(
        UploadDesignFontInput(**IDS, family="Fraunces", weight="100 900", style="italic", data_base64="AAAA")
    )
    assert json.loads(upload.calls[0].request.content) == {
        "family": "Fraunces",
        "weight": "100 900",
        "style": "italic",
        "data_base64": "AAAA",
    }


@pytest.mark.asyncio
@respx.mock
async def test_apply_ops_passes_through_untouched(monkeypatch, caller_auth):
    _point_client(monkeypatch)
    route = respx.post(f"{BASE}/pages/{PAGE}/ops").mock(
        return_value=Response(201, json={"version": 4, "created_ids": ["x"]})
    )
    ops = [
        {"op": "add", "parent_id": None, "node": {"type": "board", "w": 1440, "extra": [1]}},
        {"op": "delete", "id": "zz"},
    ]
    await apply_design_ops(ApplyDesignOpsInput(**IDS, page_id=PAGE, base_version=3, ops=ops))
    assert json.loads(route.calls[0].request.content) == {"base_version": 3, "ops": ops}
    await apply_design_ops(ApplyDesignOpsInput(
        **IDS, page_id=PAGE, base_version=4, ops=ops, agent_name=" Claude Code ", task_ref="#arc-1055",
    ))
    assert json.loads(route.calls[1].request.content) == {
        "base_version": 4, "ops": ops, "agent_name": "Claude Code", "task_ref": "#arc-1055",
    }
    with pytest.raises(ValueError):
        ApplyDesignOpsInput(**IDS, page_id=PAGE, base_version=4, ops=ops, agent_name="x" * 81)


@pytest.mark.asyncio
@respx.mock
async def test_comments_list_reply_and_version(monkeypatch, caller_auth):
    _point_client(monkeypatch)
    lst = respx.get(f"{BASE}/comments").mock(return_value=Response(200, json=[]))
    rep = respx.post(f"{BASE}/comments/{COMMENT}/replies").mock(
        return_value=Response(201, json={"id": "r"})
    )
    ver = respx.post(f"{BASE}/pages/{PAGE}/versions").mock(
        return_value=Response(201, json={"id": "v"})
    )
    await list_design_comments(ListDesignCommentsInput(**IDS, page_id=PAGE))
    params = lst.calls[0].request.url.params
    assert params["status"] == "open" and params["pageId"] == PAGE
    await reply_design_comment(ReplyDesignCommentInput(**IDS, comment_id=COMMENT, body="On it"))
    assert json.loads(rep.calls[0].request.content) == {"body": "On it"}
    await save_design_version(SaveDesignVersionInput(**IDS, page_id=PAGE, name="Before agent"))
    assert json.loads(ver.calls[0].request.content) == {"name": "Before agent", "auto": False}


@pytest.mark.asyncio
@respx.mock
async def test_resolve_posts_reply_then_patches(monkeypatch, caller_auth):
    _point_client(monkeypatch)
    order: list[str] = []
    respx.post(f"{BASE}/comments/{COMMENT}/replies").mock(
        side_effect=lambda r: (order.append("reply"), Response(201, json={}))[1]
    )
    patch = respx.patch(f"{BASE}/comments/{COMMENT}").mock(
        side_effect=lambda r: (order.append("patch"), Response(200, json={"status": "resolved"}))[1]
    )
    await resolve_design_comment(
        ResolveDesignCommentInput(**IDS, comment_id=COMMENT, note="Fixed")
    )
    assert order == ["reply", "patch"]
    assert json.loads(patch.calls[0].request.content) == {"status": "resolved"}


def test_resolve_rejects_blank_note():
    with pytest.raises(ValueError):
        ResolveDesignCommentInput(**IDS, comment_id=COMMENT, note="   ")


@pytest.mark.asyncio
@respx.mock
async def test_component_projections(monkeypatch, caller_auth):
    _point_client(monkeypatch)
    route = respx.get(f"{BASE}/components").mock(
        return_value=Response(200, json=[{"id": PAGE}])
    )
    await list_design_components(ListDesignComponentsInput(**IDS, include="summary"))
    assert dict(route.calls.last.request.url.params) == {"include": "summary"}
    out = json.loads(
        await list_design_components(
            ListDesignComponentsInput(**IDS, ids=[PAGE, COMMENT])
        )
    )
    assert route.calls.last.request.url.params["ids"] == f"{PAGE},{COMMENT}"
    assert out["missing_ids"] == [COMMENT]


BOARD = {**IDS, "page_id": PAGE, "board_id": "screen"}
SESSION = "bbbbbbbb-4b5c-4789-abcd-ef0123456789"


@pytest.mark.asyncio
@respx.mock
async def test_outline_and_node_reads_carry_no_image(monkeypatch, caller_auth):
    _point_client(monkeypatch)
    outline = respx.get(f"{BASE}/pages/{PAGE}/outline").mock(
        return_value=Response(200, json={"version": 3, "nodes": []})
    )
    inspect = respx.post(f"{BASE}/pages/{PAGE}/inspect").mock(
        return_value=Response(200, json={"revision": "3.ab", "nodes": {"c/label": {"name": "Label"}}})
    )
    await get_design_outline(DesignOutlineInput(**IDS, page_id=PAGE, board_id="screen", depth=2))
    assert dict(outline.calls[0].request.url.params) == {"boardId": "screen", "depth": "2"}
    await inspect_design_node(
        InspectDesignNodeInput(**BOARD, node_ids=["c/label"], width=390, state={"kind": "focus", "node_id": "c"})
    )
    assert json.loads(inspect.calls[0].request.content) == {
        "board_id": "screen",
        "source": "saved",
        "width": 390,
        "state": {"kind": "focus", "node_id": "c"},
        "image": False,
        "node_ids": ["c/label"],
    }


@pytest.mark.asyncio
@respx.mock
async def test_review_pair_pull_propose_and_disconnect(monkeypatch, caller_auth):
    _point_client(monkeypatch)
    pair = respx.post(f"{BASE}/review/pair").mock(
        return_value=Response(201, json={"session_id": SESSION, "design_id": "d", "design_title": "Shop"})
    )
    pull = respx.get(f"{BASE}/review/sessions/{SESSION}/requests").mock(
        return_value=Response(200, json={"requests": [], "events": [], "cursor": 4})
    )
    propose = respx.post(f"{BASE}/review/sessions/{SESSION}/proposals").mock(
        return_value=Response(201, json={"proposal_id": "p", "seq": 2, "duplicate": False})
    )
    status = respx.post(f"{BASE}/review/sessions/{SESSION}/status").mock(
        return_value=Response(200, json={"ok": True})
    )
    leave = respx.delete(f"{BASE}/review/sessions/{SESSION}").mock(return_value=Response(204))
    await pair_design_review(PairDesignReviewInput(**IDS, code="ABCD-EF23", agent_name="Claude Code"))
    assert json.loads(pair.calls[0].request.content) == {"code": "ABCD-EF23", "agent_name": "Claude Code"}
    await get_design_review_requests(GetDesignReviewRequestsInput(**IDS, session_id=SESSION, after=4, wait=20))
    assert pull.calls[0].request.url.params["after"] == "4"
    assert pull.calls[0].request.url.params["wait"] == "20"
    ops = [{"op": "update", "id": "copy/label", "patch": {"text": {"content": "Sale"}}}]
    await propose_design_review(
        ProposeDesignReviewInput(
            **IDS, session_id=SESSION, label="Sale label", base_version=3, ops=ops, request_id="r1", page_id=PAGE
        )
    )
    assert json.loads(propose.calls[0].request.content) == {
        "label": "Sale label",
        "base_version": 3,
        "ops": ops,
        "request_id": "r1",
        "page_id": PAGE,
    }
    await set_design_review_status(
        SetDesignReviewStatusInput(**IDS, session_id=SESSION, state="working", message="Reading the board")
    )
    assert json.loads(status.calls[0].request.content) == {"state": "working", "message": "Reading the board"}
    await disconnect_design_review(DesignReviewSessionInput(**IDS, session_id=SESSION))
    assert leave.called


@pytest.mark.asyncio
@respx.mock
async def test_render_returns_image_only_when_the_api_sends_one(monkeypatch, caller_auth):
    _point_client(monkeypatch)
    route = respx.post(f"{BASE}/pages/{PAGE}/inspect").mock(
        side_effect=[
            Response(200, json={"revision": "3.ab", "bounds": {"x": 0, "y": 0, "w": 390, "h": 300}, "image_base64": "iVBO", "image_bytes": 3}),
            Response(200, json={"revision": "3.ab", "unchanged": True}),
            Response(200, json={"revision": "4.ab", "refresh": "region", "changed_node_ids": ["c1", "c2"], "image_base64": "iVBP"}),
            Response(200, json={"revision": "4.ab", "image_base64": "iVBQ"}),
        ]
    )
    first = await render_design_board(RenderDesignBoardInput(**BOARD))
    assert [p.type for p in first] == ["text", "image"] and "image_base64" not in first[0].text
    repeat = await render_design_board(RenderDesignBoardInput(**BOARD, since="3.ab"))
    assert [p.type for p in repeat] == ["text"] and json.loads(repeat[0].text)["unchanged"] is True
    assert json.loads(route.calls[1].request.content)["since"] == "3.ab"
    edited = await render_design_board(RenderDesignBoardInput(**BOARD, since="3.ab"))
    assert json.loads(edited[0].text)["changed_node_ids"] == ["c1", "c2"] and len(edited) == 2
    await render_design_region(RenderDesignRegionInput(**BOARD, region={"x": 10, "y": 20, "w": 50, "h": 40}))
    assert json.loads(route.calls[3].request.content)["region"] == {"x": 10.0, "y": 20.0, "w": 50.0, "h": 40.0}


@pytest.mark.asyncio
@respx.mock
async def test_live_source_fails_closed(monkeypatch, caller_auth):
    _point_client(monkeypatch)
    route = respx.post(f"{BASE}/pages/{PAGE}/inspect").mock(
        return_value=Response(409, json={"message": "This live session is not shared or has expired."})
    )
    with pytest.raises(ArcTodoApiError):
        await render_design_board(
            RenderDesignBoardInput(**BOARD, source="live", session_id="s1", draft_revision="d7")
        )
    body = json.loads(route.calls[0].request.content)
    assert body["source"] == "live" and body["session_id"] == "s1" and body["draft_revision"] == "d7"


@pytest.mark.asyncio
@respx.mock
async def test_check_layout_reports_width_regressions(monkeypatch, caller_auth):
    _point_client(monkeypatch)
    clipped = {"code": "text-truncated", "severity": "error", "count": 1, "nodeIds": ["title"]}
    contrast = {"code": "contrast", "severity": "error", "count": 1, "nodeIds": ["cta"]}
    route = respx.post(f"{BASE}/pages/{PAGE}/inspect").mock(
        side_effect=[
            Response(200, json={"revision": "3.ab", "width": 1440, "findings": [contrast]}),
            Response(200, json={"revision": "3.ab", "width": 390, "findings": [contrast, clipped]}),
        ]
    )
    out = json.loads(await check_design_layout(CheckDesignLayoutInput(**BOARD, widths=[1440, 390])))
    assert [json.loads(c.request.content)["width"] for c in route.calls] == [1440, 390]
    assert all(json.loads(c.request.content)["image"] is False for c in route.calls)
    assert out["widths"][1]["regressions"] == [{"code": "text-truncated", "node_id": "title"}]
    assert "regressions" not in out["widths"][0]


@pytest.mark.asyncio
@respx.mock
async def test_review_late_proposal_after_disconnect_surfaces_gone(monkeypatch, caller_auth):
    _point_client(monkeypatch)
    respx.post(f"{BASE}/review/sessions/{SESSION}/proposals").mock(
        return_value=Response(410, json={"message": "This review session was disconnected."})
    )
    with pytest.raises(Exception, match="disconnected|410"):
        await propose_design_review(
            ProposeDesignReviewInput(
                **IDS, session_id=SESSION, label="Late", base_version=3, ops=[{"op": "delete", "id": "x"}]
            )
        )


def test_review_inputs_reject_empty_proposals_and_bad_codes():
    with pytest.raises(ValueError):
        ProposeDesignReviewInput(**IDS, session_id=SESSION, label="x", base_version=3, ops=[])
    with pytest.raises(ValueError):
        PairDesignReviewInput(**IDS, code="short", agent_name="A")
    with pytest.raises(ValueError):
        GetDesignReviewRequestsInput(**IDS, session_id=SESSION, wait=21)
    with pytest.raises(ValueError):
        SetDesignReviewStatusInput(**IDS, session_id=SESSION, state="busy")
    with pytest.raises(ValueError):
        SetDesignReviewStatusInput(**IDS, session_id=SESSION, state="idle", message="x" * 281)
