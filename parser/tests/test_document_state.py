"""Adapter schreiben den Zustand eines Tickets vereinheitlicht als doc_state (open/closed) für den Chat-Filter."""

import httpx
import pytest

from codena_models.document_filters import NONE_VALUE, clean_filters, jira_state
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
    assert clean_filters("Jira", {"state": "open"}) == {"state": ("open",)}
    assert clean_filters("Jira", {"state": "maybe", "priority": "High"}) == {"priority": ("High",)}
    assert clean_filters("Jira", {"assignee": "  ", "sprint": "7", "label": "x" * 201}) == {}
    assert clean_filters("Confluence", {"state": "open", "space": "OPS"}) == {"space": ("OPS",)}
    assert clean_filters("Folder", {"state": "open"}) == {}


def test_a_filter_can_carry_several_values():
    assert clean_filters("Jira", {"priority": ["Major", "Critical", "Major", " "]}) == {
        "priority": ("Major", "Critical")
    }
    assert clean_filters("Jira", {"state": ["open", "maybe"]}) == {"state": ("open",)}
    assert clean_filters("Jira", {"assignee": []}) == {}
    assert len(clean_filters("Jira", {"label": [f"l{i}" for i in range(30)]})["label"]) == 20


def test_unassigned_is_a_choice_only_for_assignees():
    assert clean_filters("Jira", {"assignee": [NONE_VALUE, "Anna"]}) == {
        "assignee": (NONE_VALUE, "Anna")
    }
    assert clean_filters("GitLabIssues", {"assignee": NONE_VALUE}) == {"assignee": (NONE_VALUE,)}
    assert clean_filters("Jira", {"priority": NONE_VALUE, "state": NONE_VALUE}) == {}


def test_jira_issue_carries_assignee_priority_type_labels_and_components():
    raw = _jira_issue({"name": "Offen", "statusCategory": {"key": "new"}})
    raw["fields"].update(
        assignee={"displayName": "Anna Berg", "name": "aberg"},
        priority={"name": "High"},
        issuetype={"name": "Bug"},
        labels=["ui", "ui", "login"],
        components=[{"name": "Console"}],
    )
    built = JiraConnector.__new__(JiraConnector)._build_document(raw, "https://jira.example")

    meta = built["extra_meta"]
    assert meta["assignee"] == "Anna Berg"
    assert meta["priority"] == "High" and meta["issue_type"] == "Bug"
    assert meta["labels"] == ["ui", "login"] and meta["components"] == ["Console"]
    assert "Assignee: Anna Berg" in built["content"] and "Priority: High" in built["content"]


def test_unassigned_jira_issue_says_so_in_the_text_but_has_no_assignee_field():
    built = JiraConnector.__new__(JiraConnector)._build_document(
        _jira_issue(None), "https://jira.example"
    )
    assert "assignee" not in built["extra_meta"] and "labels" not in built["extra_meta"]
    assert "Assignee: Unassigned" in built["content"]


@pytest.mark.anyio
async def test_gitlab_issue_carries_assignees_and_milestone(monkeypatch):
    def handler(request):
        if request.url.path.endswith("/notes"):
            return httpx.Response(200, json=[])
        return httpx.Response(
            200,
            json=[
                issue(
                    1,
                    assignees=[{"name": "Anna Berg"}, {"name": "Ben Ott"}],
                    milestone={"title": "1.2"},
                ),
                issue(2, assignee={"name": "Cem Aydin"}),
                issue(3),
            ],
            headers={"X-Next-Page": ""},
        )

    docs = [doc async for doc in connector(monkeypatch, handler).fetch_documents()]

    assert docs[0]["extra_meta"]["assignees"] == ["Anna Berg", "Ben Ott"]
    assert docs[0]["extra_meta"]["milestone"] == "1.2"
    assert docs[1]["extra_meta"]["assignees"] == ["Cem Aydin"]
    assert "assignees" not in docs[2]["extra_meta"] and "milestone" not in docs[2]["extra_meta"]
