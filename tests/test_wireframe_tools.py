import json

import pytest
import respx
from httpx import Response
from pydantic import ValidationError

from app.arc_todo_client import arc_todo_client
from app.tool_registry import (
    GetProjectWireframeInput,
    ProjectWireframeScopeInput,
    UpdateProjectWireframeInput,
)
from app.tools.handlers import get_project_wireframe, update_project_wireframe

ORG = "57df4a79-d87d-40e1-9fb0-2da29d8ebecf"
PROJECT = "d576e04d-f683-4b88-a374-0aab28a4be10"
WIRE = "38fe127c-53ca-4a82-af90-568914c622bd"
URL = f"http://api.test/organizations/{ORG}/projects/{PROJECT}/wireframes/{WIRE}"
IDS = {"organization_id": ORG, "project_id": PROJECT, "wireframe_id": WIRE}
REV = "a" * 64


def _point_client(monkeypatch):
    monkeypatch.setenv("ARC_TODO_API_BASE_URL", "http://api.test")
    arc_todo_client._base_url = "http://api.test"


@pytest.mark.asyncio
@respx.mock
async def test_default_read_keeps_the_full_document(monkeypatch, caller_auth):
    _point_client(monkeypatch)
    route = respx.get(URL).mock(
        return_value=Response(200, json={"id": WIRE, "html": "<html></html>"})
    )
    out = json.loads(await get_project_wireframe(GetProjectWireframeInput(**IDS)))
    assert out["html"] == "<html></html>"
    assert not route.calls.last.request.url.query


@pytest.mark.asyncio
@respx.mock
async def test_slice_and_edit_are_forwarded_without_html(monkeypatch, caller_auth):
    _point_client(monkeypatch)
    read = respx.get(URL).mock(
        return_value=Response(200, json={"revision": REV, "excerpt": "Save"})
    )
    write = respx.patch(URL).mock(
        return_value=Response(200, json={"id": WIRE, "changed": True})
    )
    await get_project_wireframe(
        GetProjectWireframeInput(**IDS, include="slice", q="Save", start=0, limit=80)
    )
    assert dict(read.calls.last.request.url.params) == {
        "include": "slice",
        "q": "Save",
        "start": "0",
        "limit": "80",
    }
    await update_project_wireframe(
        UpdateProjectWireframeInput(
            **IDS, base_revision=REV, edits=[{"before": "Save", "after": ""}]
        )
    )
    assert json.loads(write.calls.last.request.content) == {
        "base_revision": REV,
        "edits": [{"before": "Save", "after": ""}],
    }


@pytest.mark.asyncio
@respx.mock
async def test_conflict_is_raised_once(monkeypatch, caller_auth):
    _point_client(monkeypatch)
    route = respx.patch(URL).mock(
        return_value=Response(
            409,
            json={
                "statusCode": 409,
                "code": "ERR-ARC-WIRE-04",
                "message": "This wireframe changed since you read it.",
                "revision": REV,
            },
        )
    )
    with pytest.raises(Exception, match="changed since") as error:
        await update_project_wireframe(
            UpdateProjectWireframeInput(
                **IDS, base_revision=REV, edits=[{"before": "a", "after": "b"}]
            )
        )
    assert "<html" not in str(error.value)
    assert route.call_count == 1


@pytest.mark.parametrize(
    "extra",
    [
        {"edits": [{"before": "a", "after": "b"}]},
        {"edits": [{"before": "a", "after": "b"}], "base_revision": REV, "html": "x"},
        {"edits": [{"before": "", "after": "b"}], "base_revision": REV},
        {"edits": [], "base_revision": REV},
    ],
)
def test_bad_edit_shapes_never_leave_the_client(extra):
    with pytest.raises(ValidationError):
        UpdateProjectWireframeInput(**IDS, **extra)


def test_read_options_stay_off_other_tools():
    with pytest.raises(ValidationError):
        GetProjectWireframeInput(**IDS, q="x")
    for model in (ProjectWireframeScopeInput, UpdateProjectWireframeInput):
        assert not {"include", "q", "start", "limit"} & set(model.model_fields)
