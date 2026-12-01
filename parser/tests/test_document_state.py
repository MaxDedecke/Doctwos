"""Adapter schreiben den Zustand eines Tickets vereinheitlicht als doc_state (open/closed) für den Chat-Filter."""

import httpx
import pytest

from codena_models.document_filters import clean_filters, jira_state
from connectors.jira import JiraConnector
from test_gitlab_issues import connector, issue


def _jira_issue(status):
    fields = {
        "summary": "Attributes not filled",
        "description": "Text",
        "comment": {"comments": []},
    }
    if status is not None:
        fields["status"] = status
    return {"key": "SYNCOPE-2013", "fields": fields}


@pytest.mark.parametrize(
    "category, state",
    [("done", "closed"), ("indeterminate", "open"), ("new", "open")],
)
def test_jira_issue_carries_its_status_and_unified_state(category, state):
    built = JiraConnector.__new__(JiraConnector)._build_document(
        _jira_issue({"name": "Erledigt", "statusCategory": {"key": category}}),
        "https://jira.example",
    )

    assert built["extra_meta"]["doc_state"] == state
    assert built["extra_meta"]["status"] == "Erledigt"
    assert "Status: Erledigt" in built["content"]


def test_jira_issue_without_status_has_no_state():
    built = JiraConnector.__new__(JiraConnector)._build_document(
        _jira_issue(None), "https://jira.example"
    )
    assert "doc_state" not in built["extra_meta"]
    assert jira_state(None) is None


@pytest.mark.anyio
async def test_gitlab_issue_state_is_unified(monkeypatch):
    def handler(request):
        if request.url.path.endswith("/notes"):
            return httpx.Response(200, json=[])
        return httpx.Response(
            200, json=[issue(1), issue(2, state="closed")], headers={"X-Next-Page": ""}
        )

    docs = [doc async for doc in connector(monkeypatch, handler).fetch_documents()]

    assert [doc["extra_meta"]["doc_state"] for doc in docs] == ["open", "closed"]


def test_only_known_filters_with_allowed_values_survive():
    assert clean_filters("Jira", {"state": "open"}) == {"state": "open"}
    assert clean_filters("Jira", {"state": "maybe", "priority": "high"}) == {}
    assert clean_filters("Confluence", {"state": "open"}) == {}
