import json
from types import SimpleNamespace
from unittest.mock import Mock

import httpx
import pytest

from connectors.openproject import OpenProjectConnector, build_document
from codena_models.openproject import custom_fields, openproject_base_url, work_package_id_from_url

_REAL_CLIENT = httpx.AsyncClient
BASE = "https://op.intern/openproject"
API = "/openproject/api/v3"


def connector(monkeypatch, handler, projects=None, known=None):
    item = object.__new__(OpenProjectConnector)
    item.source = SimpleNamespace(url=BASE, token="test-only", spaces={"ids": projects or ["demo"]})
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


def link(path, title=None):
    return {"href": f"{API}/{path}", **({"title": title} if title else {})}


def package(number, parent=None, status=1, **extra):
    links = {
        "schema": link("work_packages/schemas/5-1"),
        "project": link("projects/5", "Abrechnung"),
        "type": link("types/1", "Bug"),
        "status": link(f"statuses/{status}", "Closed" if status == 2 else "New"),
        "priority": link("priorities/8", "High"),
        "assignee": link("users/4", "Anna"),
        **({"parent": link(f"work_packages/{parent}", f"Paket {parent}")} if parent else {}),
        **extra.pop("links", {}),
    }
    return {
        "id": number,
        "subject": f"Paket {number}",
        "description": {"raw": "Batchlauf FIBU umstellen"},
        "updatedAt": "2026-12-01T10:00:00Z",
        "_links": links,
        **extra,
    }


def collection(*items, total=None):
    return {"total": len(items) if total is None else total, "_embedded": {"elements": list(items)}}


SCHEMA = {
    "subject": {"name": "Subject"},
    "customField1": {"name": "Mandant", "type": "String"},
    "customField2": {"name": "Freigabe durch", "type": "[]User"},
    "customField3": {"name": "Leer", "type": "Integer"},
}


def activity(text, internal=False, user=4):
    return {
        "comment": {"raw": text},
        "internal": internal,
        "createdAt": "2026-12-02T08:00:00Z",
        "_links": {"user": {"href": f"{API}/users/{user}"}},
    }


def instance(seen, pages):
    def handler(request):
        seen.append(request)
        assert request.headers["Authorization"].startswith("Basic ")
        path, params = request.url.path, request.url.params
        if path == f"{API}/statuses":
            return httpx.Response(
                200, json=collection({"id": 1, "isClosed": False}, {"id": 2, "isClosed": True})
            )
        if path == f"{API}/projects/demo":
            return httpx.Response(200, json={"id": 5, "name": "Abrechnung"})
        if path == f"{API}/work_packages":
            assert json.loads(params["filters"]) == [
                {"project": {"operator": "=", "values": ["5"]}},
                {"status": {"operator": "*", "values": []}},
            ]
            assert params["includeSubprojects"] == "false"
            number = int(params["offset"])
            total = sum(len(page) for page in pages)
            return httpx.Response(200, json=collection(*pages[number - 1], total=total))
        if path == f"{API}/relations":
            return httpx.Response(
                200,
                json=collection(
                    {
                        "id": 7,
                        "type": "blocks",
                        "reverseType": "blocked",
                        "_links": {
                            "from": link("work_packages/10", "Paket 10"),
                            "to": link("work_packages/12", "Paket 12"),
                        },
                    }
                ),
            )
        if path == f"{API}/work_packages/schemas/5-1":
            return httpx.Response(200, json=SCHEMA)
        if path == f"{API}/users/4":
            return httpx.Response(200, json={"name": "Ben Beispiel"})
        if path.endswith("/activities"):
            if path == f"{API}/work_packages/10/activities":
                return httpx.Response(
                    200,
                    json=collection(
                        activity("Copybook prüfen"),
                        activity("Nur für das Team", internal=True),
                        activity(""),
                    ),
                )
            return httpx.Response(200, json=collection())
        raise AssertionError(path)

    return handler


@pytest.mark.anyio
async def test_work_packages_become_documents_with_fields_relations_and_comments(monkeypatch):
    seen = []
    first = package(
        10,
        customField1="4711",
        links={"customField2": [link("users/4", "Anna"), link("users/5", "Cem")]},
    )
    pages = [[first], [package(11, parent=10, status=2), package(12)]]
    item = connector(monkeypatch, instance(seen, pages))

    docs = [doc async for doc in item.fetch_documents()]

    assert [doc["storage_key"] for doc in docs] == [
        "work_packages/10",
        "work_packages/11",
        "work_packages/12",
    ]
    text = docs[0]["content"]
    assert docs[0]["title"] == "#10 Paket 10"
    assert docs[0]["url"] == f"{BASE}/work_packages/10"
    assert "Status: New (Open)" in text and "Assignee: Anna" in text
    assert "Mandant: 4711" in text and "Freigabe durch: Anna, Cem" in text and "Leer" not in text
    assert "- [x] #11 Paket 11" in text
    assert "- blocks #12 Paket 12" in text
    assert "- blocked #10 Paket 10" in docs[2]["content"]
    assert "Comment by Ben Beispiel" in text and "Copybook prüfen" in text
    assert "Nur für das Team" not in text
    assert docs[0]["extra_meta"]["comment_count"] == 1
    assert docs[1]["extra_meta"]["doc_state"] == "closed"
    assert docs[1]["extra_meta"]["parent_id"] == "10"
    assert item._complete_keys == {"work_packages/10", "work_packages/11", "work_packages/12"}
    # Ein Schema je Projekt und Typ, nicht je Arbeitspaket.
    assert sum(r.url.path == f"{API}/work_packages/schemas/5-1" for r in seen) == 1


@pytest.mark.anyio
async def test_unchanged_work_packages_are_skipped_but_count_as_present(monkeypatch):
    pages = [[package(10), package(12)]]
    docs = [doc async for doc in connector(monkeypatch, instance([], pages)).fetch_documents()]
    known = {doc["storage_key"]: doc["extra_meta"]["content_sha"] for doc in docs}
    known["work_packages/12"] = "anders"

    item = connector(monkeypatch, instance([], pages), known=known)

    assert [d["storage_key"] async for d in item.fetch_documents()] == ["work_packages/12"]
    assert item._complete_keys == {"work_packages/10", "work_packages/12"}


@pytest.mark.anyio
async def test_rejected_token_is_a_clear_error_and_nothing_is_pruned(monkeypatch):
    item = connector(monkeypatch, lambda request: httpx.Response(401, json={}))
    with pytest.raises(RuntimeError, match="Token"):
        [doc async for doc in item.fetch_documents()]
    assert item._complete_keys is None


@pytest.mark.anyio
async def test_projects_must_be_selected_explicitly(monkeypatch):
    item = connector(monkeypatch, lambda request: httpx.Response(500), projects=["ALL"])
    with pytest.raises(ValueError, match="ausdrücklich"):
        [doc async for doc in item.fetch_documents()]


def test_project_relative_identifier_leads_the_title():
    doc = build_document(
        BASE,
        package(10, displayId="ABR-4"),
        schema={},
        closed={},
        children=[],
        relations=[],
        comments=[],
    )
    assert doc["title"] == "ABR-4 Paket 10"
    assert doc["extra_meta"]["work_package_ref"] == "ABR-4"


def test_custom_fields_read_text_booleans_and_links():
    values = custom_fields(
        {
            "customField1": {"raw": "Freitext"},
            "customField2": False,
            "_links": {"customField3": {"title": "Release 3"}},
        },
        {
            "customField1": {"name": "Notiz"},
            "customField2": {"name": "Geprüft"},
            "customField3": {"name": "Ziel"},
        },
    )
    assert [(name, value) for _, name, value in values] == [
        ("Notiz", ["Freitext"]),
        ("Geprüft", ["No"]),
        ("Ziel", ["Release 3"]),
    ]


def test_base_url_and_links():
    assert openproject_base_url(f"{BASE}/api/v3/") == BASE
    for bad in ("", "ftp://x", "https://user:pw@op.intern", "https://op.intern/?a=1"):
        with pytest.raises(ValueError):
            openproject_base_url(bad)
    for url in (
        f"{BASE}/work_packages/12",
        f"{BASE}/wp/12",
        f"{BASE}/projects/demo/work_packages/12/overview",
        f"{BASE}/projects/demo/work_packages/details/12",
    ):
        assert work_package_id_from_url(url) == "12"
    assert work_package_id_from_url(f"{BASE}/projects/demo/work_packages") is None
