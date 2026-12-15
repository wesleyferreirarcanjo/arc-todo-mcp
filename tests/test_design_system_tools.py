import json

import pytest
import respx
from httpx import Response

from app.arc_todo_client import arc_todo_client
from app.tool_registry import (
    CreateDesignBoardInput,
    DeleteDesignBoardInput,
    GetDesignBoardInput,
    GetDesignSystemInput,
    ListDesignBoardsInput,
    ListDesignCommentsInput,
    ResolveDesignCommentInput,
    UpdateDesignBoardInput,
    UpsertDesignSystemInput,
)
from app.tools.handlers import (
    create_design_board,
    delete_design_board,
    get_design_board,
    get_design_system,
    list_design_boards,
    list_design_comments,
    resolve_design_comment,
    update_design_board,
    upsert_design_system,
)

ORG = "57df4a79-d87d-40e1-9fb0-2da29d8ebecf"
PROJECT = "d576e04d-f683-4b88-a374-0aab28a4be10"
BOARD = "0c1e2d3a-4b5c-6789-abcd-ef0123456789"
COMMENT = "aaaaaaaa-4b5c-6789-abcd-ef0123456789"
BASE = f"http://api.test/organizations/{ORG}/projects/{PROJECT}/design-system"
IDS = {"organization_id": ORG, "project_id": PROJECT}


def _point_client(monkeypatch):
    monkeypatch.setenv("ARC_TODO_API_BASE_URL", "http://api.test")
    monkeypatch.setenv("ARC_TODO_ACCESS_TOKEN", "service-token")
    arc_todo_client._base_url = "http://api.test"
    arc_todo_client._token = "service-token"


@pytest.mark.asyncio
@respx.mock
async def test_get_design_system(monkeypatch, caller_auth):
    _point_client(monkeypatch)
    route = respx.get(BASE).mock(return_value=Response(200, json={"title": "DS"}))
    result = await get_design_system(GetDesignSystemInput(**IDS))
    assert route.called
    assert "DS" in result


@pytest.mark.asyncio
@respx.mock
async def test_upsert_design_system_sends_only_provided_fields(monkeypatch, caller_auth):
    _point_client(monkeypatch)
    route = respx.put(BASE).mock(return_value=Response(200, json={"ok": True}))
    await upsert_design_system(
        UpsertDesignSystemInput(**IDS, title="DS", breakpoints=[375, 1280])
    )
    assert json.loads(route.calls[0].request.content) == {
        "title": "DS",
        "breakpoints": [375, 1280],
    }


@pytest.mark.asyncio
@respx.mock
async def test_list_design_boards_filters_kind(monkeypatch, caller_auth):
    _point_client(monkeypatch)
    respx.get(f"{BASE}/boards").mock(
        return_value=Response(
            200,
            json=[
                {"id": "1", "kind": "component", "slug": "button"},
                {"id": "2", "kind": "page", "slug": "home"},
            ],
        )
    )
    page_only = json.loads(
        await list_design_boards(ListDesignBoardsInput(**IDS, kind="page"))
    )
    assert [b["slug"] for b in page_only] == ["home"]
    everything = json.loads(await list_design_boards(ListDesignBoardsInput(**IDS)))
    assert len(everything) == 2


@pytest.mark.asyncio
@respx.mock
async def test_get_create_delete_board(monkeypatch, caller_auth):
    _point_client(monkeypatch)
    get_route = respx.get(f"{BASE}/boards/{BOARD}").mock(
        return_value=Response(200, json={"id": BOARD, "html": "<p>x</p>"})
    )
    post_route = respx.post(f"{BASE}/boards").mock(
        return_value=Response(201, json={"id": BOARD})
    )
    del_route = respx.delete(f"{BASE}/boards/{BOARD}").mock(return_value=Response(204))

    assert "<p>x</p>" in await get_design_board(
        GetDesignBoardInput(**IDS, board_id=BOARD)
    )
    await create_design_board(
        CreateDesignBoardInput(
            **IDS, kind="page", name="Home", slug="home", status="live"
        )
    )
    assert json.loads(post_route.calls[0].request.content) == {
        "kind": "page",
        "name": "Home",
        "slug": "home",
        "status": "live",
    }
    assert json.loads(
        await delete_design_board(DeleteDesignBoardInput(**IDS, board_id=BOARD))
    ) == {"deleted": True}
    assert get_route.called and del_route.called


@pytest.mark.asyncio
@respx.mock
async def test_update_design_board_omits_unset_fields(monkeypatch, caller_auth):
    _point_client(monkeypatch)
    route = respx.patch(f"{BASE}/boards/{BOARD}").mock(
        return_value=Response(200, json={"id": BOARD})
    )
    await update_design_board(
        UpdateDesignBoardInput(**IDS, board_id=BOARD, html="<div></div>")
    )
    assert json.loads(route.calls[0].request.content) == {"html": "<div></div>"}


@pytest.mark.asyncio
@respx.mock
async def test_list_design_comments_defaults_to_open(monkeypatch, caller_auth):
    _point_client(monkeypatch)
    route = respx.get(f"{BASE}/comments").mock(return_value=Response(200, json=[]))
    await list_design_comments(ListDesignCommentsInput(**IDS, board_id=BOARD))
    params = route.calls[0].request.url.params
    assert params["status"] == "open"
    assert params["boardId"] == BOARD


@pytest.mark.asyncio
@respx.mock
async def test_resolve_design_comment(monkeypatch, caller_auth):
    _point_client(monkeypatch)
    route = respx.patch(f"{BASE}/comments/{COMMENT}").mock(
        return_value=Response(200, json={"status": "resolved"})
    )
    await resolve_design_comment(
        ResolveDesignCommentInput(**IDS, comment_id=COMMENT, resolution_note="Fixed")
    )
    assert json.loads(route.calls[0].request.content) == {
        "status": "resolved",
        "resolution_note": "Fixed",
    }


def test_resolve_design_comment_rejects_blank_note():
    with pytest.raises(ValueError):
        ResolveDesignCommentInput(**IDS, comment_id=COMMENT, resolution_note="   ")
