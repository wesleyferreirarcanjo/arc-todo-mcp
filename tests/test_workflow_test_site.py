import json

import pytest
from pydantic import ValidationError

from app.tools import workflows as w

PROJECT = "11111111-1111-4111-8111-111111111111"
WORKFLOW = "22222222-2222-4222-8222-222222222222"


def site(**grant):
    return w.TestSite(project_id=PROJECT, origin="https://test.example.com", deployedBuild="abc", grants=[
        {"workflowId": WORKFLOW, "accountId": "member", "operations": ["submit", "create"],
         "reviewedPages": [{"path": "/tasks", "mask": []}], **grant}])


@pytest.mark.asyncio
async def test_saves_a_filming_site_and_publishes(monkeypatch):
    calls = []

    async def request(self, path, params=None, body=None):
        calls.append((path, json.loads(json.dumps(body, default=str))))
        return {}

    monkeypatch.setattr(w.Project, "request", request)
    await w.workflow_test_environment_save(site(film=True))
    await w.workflow_publish(w.Publish(project_id=PROJECT, id=WORKFLOW, revision=3))
    assert calls[0][0] == "workflows/test-environments"
    assert calls[0][1]["grants"][0]["film"] is True
    assert calls[1] == (f"workflows/{WORKFLOW}/publish", {"revision": 3})


@pytest.mark.parametrize("change", [{"operations": []}, {"reviewedPages": [{"path": "/*", "mask": []}]}, {"other": 1}])
def test_refuses_an_unsafe_grant(change):
    with pytest.raises(ValidationError):
        site(**change)
