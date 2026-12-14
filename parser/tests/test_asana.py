from types import SimpleNamespace
from unittest.mock import Mock

import httpx
import pytest

from connectors.asana import AsanaConnector, build_document
from codena_models.asana import asana_base_url, task_gid_from_url

_REAL_CLIENT = httpx.AsyncClient


def connector(monkeypatch, handler, projects=None, known=None, url="https://app.asana.com"):
    item = object.__new__(AsanaConnector)
    item.source = SimpleNamespace(url=url, token="test-only", spaces={"ids": projects or ["100"]})
    item.source_id = 999
    item._log = Mock()
    item._update_progress = Mock()
    item._known_hashes = Mock(return_value=known or {})
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kwargs: _REAL_CLIENT(transport=httpx.MockTransport(handler), **kwargs),
    )
    return item


def task(gid, **extra):
    return {
        "gid": gid,
        "name": f"Task {gid}",
        "notes": "Batchlauf FIBU umstellen",
        "completed": False,
        "assignee": {"name": "Anna"},
        "memberships": [
            {"project": {"gid": "100", "name": "Migration"}, "section": {"name": "In Arbeit"}}
        ],
        "tags": [{"name": "cobol"}],
        "permalink_url": f"https://app.asana.com/0/100/{gid}",
        "custom_fields": [
            {"name": "Aufwand", "display_value": "3 PT"},
            {"name": "Leer", "display_value": None},
        ],
        **extra,
    }


def stories(*items):
    return {"data": list(items), "next_page": None}


@pytest.mark.anyio
async def test_tasks_pages_subtasks_and_comments_become_documents(monkeypatch):
    seen = []

    def handler(request):
        seen.append(request)
        assert request.headers["Authorization"] == "Bearer test-only"
        path, params = request.url.path, request.url.params
        if path == "/api/1.0/tasks":
            assert params["project"] == "100"
            if params.get("offset") == "p2":
                return httpx.Response(200, json={"data": [task("2")], "next_page": None})
            return httpx.Response(
                200,
                json={"data": [task("1", num_subtasks=1)], "next_page": {"offset": "p2"}},
            )
        if path == "/api/1.0/tasks/1/subtasks":
            sub = task("3", parent={"gid": "1", "name": "Task 1"}, completed=True)
            return httpx.Response(200, json={"data": [sub], "next_page": None})
        if path.endswith("/stories"):
            return httpx.Response(
                200,
                json=stories(
                    {"type": "comment", "text": "Copybook prüfen", "created_by": {"name": "Ben"}},
                    {"type": "system", "text": "Anna changed the due date"},
                ),
            )
        raise AssertionError(path)

    item = connector(monkeypatch, handler)
    docs = [doc async for doc in item.fetch_documents()]
    keys = [doc["storage_key"] for doc in docs]
    assert keys == ["tasks/1", "tasks/3", "tasks/2"]
    first = docs[0]
    assert first["source_type"] == "Asana"
    assert "Project: Migration" in first["content"]
    assert "Section: In Arbeit" in first["content"]
    assert "Aufwand: 3 PT" in first["content"] and "Leer" not in first["content"]
    assert "- [x] Task 3" in first["content"]
    assert "Comment by Ben" in first["content"] and "Copybook prüfen" in first["content"]
    assert "changed the due date" not in first["content"]
    assert first["extra_meta"]["doc_state"] == "open"
    assert first["extra_meta"]["assignee"] == "Anna"
    assert first["extra_meta"]["projects"] == ["Migration"]
    assert first["extra_meta"]["tags"] == ["cobol"]
    sub = docs[1]
    assert sub["extra_meta"]["doc_state"] == "closed"
    assert sub["extra_meta"]["parent_gid"] == "1"
    assert "Parent task: Task 1" in sub["content"]
    assert item._complete_keys == {"tasks/1", "tasks/2", "tasks/3"}
    # Nur Tasks mit Unteraufgaben kosten einen Abruf für sie.
    assert not any(r.url.path == "/api/1.0/tasks/2/subtasks" for r in seen)


@pytest.mark.anyio
async def test_unchanged_tasks_are_skipped_but_count_as_present(monkeypatch):
    unchanged = build_document(task("1"), [], [])

    def handler(request):
        if request.url.path == "/api/1.0/tasks":
            return httpx.Response(200, json={"data": [task("1"), task("2")], "next_page": None})
        return httpx.Response(200, json=stories())

    item = connector(
        monkeypatch, handler, known={"tasks/1": unchanged["extra_meta"]["content_sha"]}
    )
    docs = [doc async for doc in item.fetch_documents()]
    assert [doc["storage_key"] for doc in docs] == ["tasks/2"]
    assert item._complete_keys == {"tasks/1", "tasks/2"}


@pytest.mark.anyio
async def test_a_new_comment_changes_the_document(monkeypatch):
    before = build_document(task("1"), [], [])
    after = build_document(task("1"), [], [{"type": "comment", "text": "neu"}])
    assert before["extra_meta"]["content_sha"] != after["extra_meta"]["content_sha"]


@pytest.mark.anyio
async def test_task_in_two_selected_projects_is_one_document(monkeypatch):
    def handler(request):
        if request.url.path == "/api/1.0/tasks":
            return httpx.Response(200, json={"data": [task("1")], "next_page": None})
        return httpx.Response(200, json=stories())

    item = connector(monkeypatch, handler, projects=["100", "200"])
    docs = [doc async for doc in item.fetch_documents()]
    assert [doc["storage_key"] for doc in docs] == ["tasks/1"]


@pytest.mark.anyio
async def test_rejected_token_is_a_clear_error_and_nothing_is_pruned(monkeypatch):
    def handler(request):
        return httpx.Response(401, json={"errors": [{"message": "Not Authorized"}]})

    item = connector(monkeypatch, handler)
    with pytest.raises(RuntimeError, match="Token"):
        [doc async for doc in item.fetch_documents()]
    assert item._complete_keys is None


@pytest.mark.anyio
async def test_projects_must_be_selected_explicitly(monkeypatch):
    item = connector(monkeypatch, lambda request: httpx.Response(500), projects=["ALL"])
    with pytest.raises(ValueError, match="ausdrücklich"):
        [doc async for doc in item.fetch_documents()]


@pytest.mark.anyio
async def test_custom_base_url_keeps_context_path(monkeypatch):
    paths = []

    def handler(request):
        paths.append(request.url.path)
        return httpx.Response(200, json={"data": [], "next_page": None})

    item = connector(monkeypatch, handler, url="https://tasks.intern/asana/api/1.0/")
    [doc async for doc in item.fetch_documents()]
    assert paths == ["/asana/api/1.0/tasks"]


def test_base_url_and_permalinks():
    assert asana_base_url(None) == "https://app.asana.com"
    assert asana_base_url("https://app.asana.com/api/1.0") == "https://app.asana.com"
    for bad in ("ftp://x", "https://user:pw@app.asana.com", "https://app.asana.com/?a=1"):
        with pytest.raises(ValueError):
            asana_base_url(bad)
    assert task_gid_from_url("https://app.asana.com/0/100/1234") == "1234"
    assert task_gid_from_url("https://app.asana.com/0/100/1234/f") == "1234"
    assert task_gid_from_url("https://app.asana.com/1/55/project/100/task/1234") == "1234"
    assert task_gid_from_url("https://app.asana.com/0/100/list") is None
