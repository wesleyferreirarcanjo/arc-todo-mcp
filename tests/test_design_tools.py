import json

import pytest
import respx
from httpx import Response

from app.arc_todo_client import arc_todo_client
from app.tool_registry import (
    MCP_TOOL_REGISTRY,
    ApplyDesignOpsInput,
    CreateDesignPageInput,
    DesignPageInput,
    DesignProjectInput,
    DesignReviewSessionInput,
    GetDesignReviewRequestsInput,
    ListDesignCommentsInput,
    PairDesignReviewInput,
    ProposeDesignReviewInput,
    ListDesignComponentsInput,
    ReplyDesignCommentInput,
    ResolveDesignCommentInput,
    SaveDesignVersionInput,
    UploadDesignImageInput,
)
from app.tools.handlers import (
    apply_design_ops,
    create_design_page,
    disconnect_design_review,
    get_design_review_requests,
    pair_design_review,
    propose_design_review,
    get_design_page,
    list_design_comments,
    list_design_components,
    list_design_pages,
    reply_design_comment,
    resolve_design_comment,
    save_design_version,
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


def test_design_group_has_seventeen_unique_tools():
    keys = [t.key for t in MCP_TOOL_REGISTRY if t.group == "design"]
    assert len(keys) == 17 and len(set(keys)) == 17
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
    await list_design_pages(DesignProjectInput(**IDS))
    await get_design_page(DesignPageInput(**IDS, page_id=PAGE))
    await list_design_components(ListDesignComponentsInput(**IDS))
    assert pages.called and page.called and comps.called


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


SESSION = "bbbbbbbb-4b5c-4789-abcd-ef0123456789"


@pytest.mark.asyncio
@respx.mock
async def test_review_pair_pull_propose_and_disconnect(monkeypatch, caller_auth):
    _point_client(monkeypatch)
    pair = respx.post(f"{BASE}/review/pair").mock(
        return_value=Response(201, json={"session_id": SESSION, "page_id": PAGE, "page_version": 3})
    )
    pull = respx.get(f"{BASE}/review/sessions/{SESSION}/requests").mock(
        return_value=Response(200, json={"page_version": 3, "requests": []})
    )
    propose = respx.post(f"{BASE}/review/sessions/{SESSION}/proposals").mock(
        return_value=Response(201, json={"proposal_id": "p", "seq": 2, "duplicate": False})
    )
    leave = respx.delete(f"{BASE}/review/sessions/{SESSION}").mock(return_value=Response(204))
    await pair_design_review(PairDesignReviewInput(**IDS, code="ABCD-EF23", agent_name="Claude Code"))
    assert json.loads(pair.calls[0].request.content) == {"code": "ABCD-EF23", "agent_name": "Claude Code"}
    await get_design_review_requests(GetDesignReviewRequestsInput(**IDS, session_id=SESSION, after=4))
    assert pull.calls[0].request.url.params["after"] == "4"
    ops = [{"op": "update", "id": "copy/label", "patch": {"text": {"content": "Sale"}}}]
    await propose_design_review(
        ProposeDesignReviewInput(**IDS, session_id=SESSION, label="Sale label", base_version=3, ops=ops, request_id="r1")
    )
    assert json.loads(propose.calls[0].request.content) == {
        "label": "Sale label",
        "base_version": 3,
        "ops": ops,
        "request_id": "r1",
    }
    await disconnect_design_review(DesignReviewSessionInput(**IDS, session_id=SESSION))
    assert leave.called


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
