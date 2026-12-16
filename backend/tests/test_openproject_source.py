"""OpenProject als Wissensquelle: Anlegen, Verbindungstest, Projektliste, Webansicht und Chat-Filter."""

import uuid
from types import SimpleNamespace

import httpx
import pytest
import respx

from codena_models.database import DocumentChunk, KnowledgeSource, Project, Team
from codena_models.document_filters import filters_for_source_type
from services import web_documents
from services.web_documents import resolve as web
from services.web_documents import mentions as web_mentions

BASE = "https://op.example/openproject"
API = f"{BASE}/api/v3"
PREFIX = "/openproject/api/v3"


def test_openproject_source_uses_basic_auth_and_resyncs(client, monkeypatch, db_session):
    from api import knowledge_sources as api

    sent = []
    monkeypatch.setattr(api, "send_tracked_task", lambda *args, **kwargs: sent.append(args))
    response = client.post(
        "/knowledge-sources",
        json={
            "name": "OpenProject",
            "type": "openproject",
            "url": f"{BASE}/api/v3",
            "token": "test-only",
            "spaces": ["3", "billing"],
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    try:
        assert body["url"] == BASE
        row = db_session.get(KnowledgeSource, body["id"])
        assert web.source_access(row) == (("apikey", "test-only"), {})
        assert len(sent) == 1
        assert client.post(f"/knowledge-sources/{body['id']}/sync").status_code == 200
        assert len(sent) == 2
    finally:
        client.delete(f"/knowledge-sources/{body['id']}")


def test_openproject_source_needs_address_token_and_explicit_projects(client):
    for options in (
        {"url": BASE, "token": "t", "spaces": ["ALL"]},
        {"url": BASE, "spaces": ["3"]},
        {"token": "t", "spaces": ["3"]},
        {"url": "https://user:pw@op.example", "token": "t", "spaces": ["3"]},
    ):
        response = client.post(
            "/knowledge-sources", json={"name": "bad", "type": "openproject", **options}
        )
        assert response.status_code == 400, options


@respx.mock
def test_connection_test_names_the_user(client):
    route = respx.get(f"{API}/users/me").mock(
        return_value=httpx.Response(200, json={"name": "Codena Bot"})
    )
    request = {"type": "openproject", "url": BASE, "token": "key"}
    result = client.post("/connectors/test", json=request).json()
    assert result["success"] is True and "Codena Bot" in result["message"]
    assert route.calls[0].request.headers["authorization"].startswith("Basic ")

    route.mock(return_value=httpx.Response(401, json={}))
    result = client.post("/connectors/test", json=request).json()
    assert result["success"] is False and "Token" in result["message"]


@respx.mock
def test_project_list_pages_and_skips_archived_projects(client):
    def projects(request):
        page = int(request.url.params["offset"])
        items = {
            1: [{"id": 1, "name": "Abrechnung"}, {"id": 2, "name": "Alt", "active": False}],
            2: [{"id": 3, "name": "Betrieb"}],
        }[page]
        return httpx.Response(200, json={"total": 3, "_embedded": {"elements": items}})

    respx.get(f"{API}/projects").mock(side_effect=projects)
    body = client.post(
        "/connectors/openproject/projects",
        json={"type": "openproject", "url": BASE, "token": "key"},
    ).json()
    assert "spaces" in body, body
    assert body["spaces"] == [{"key": "1", "name": "Abrechnung"}, {"key": "3", "name": "Betrieb"}]


def test_chat_filters_and_links_for_openproject():
    names = [spec.name for spec in filters_for_source_type("OpenProject")]
    assert names == ["state", "assignee", "priority", "issue_type", "project", "version"]
    adapter = web_documents.adapter_for("openproject")
    assert adapter.index_key(f"{BASE}/projects/x/work_packages/11/activity") == "work_packages/11"
    assert adapter.index_key(f"{BASE}/projects/x/wiki") is None


@pytest.fixture
def source(db_session, monkeypatch):
    monkeypatch.setattr(web, "source_visible", lambda db, user, source_id: True)
    monkeypatch.setattr(web_mentions, "source_visible", lambda db, user, source_id: True)
    team = Team(name=f"openproject-{uuid.uuid4().hex[:8]}")
    db_session.add(team)
    db_session.flush()
    project = Project(name="openproject", team_id=team.id)
    db_session.add(project)
    db_session.flush()
    row = KnowledgeSource(
        name="OP",
        type="openproject",
        url=BASE,
        project_id=project.id,
        team_id=team.id,
        username="apikey",
        token="geheim",
    )
    db_session.add(row)
    db_session.flush()
    for number in (11, 12):
        db_session.add(
            DocumentChunk(
                project_id=project.id,
                source_id=row.id,
                file_path=f"work_packages/{number}",
                content="Indexierter Text",
                start_line=1,
                end_line=1,
                metadata_json={"title": f"Paket {number}", "url": f"{BASE}/work_packages/{number}"},
            )
        )
    db_session.commit()
    yield row
    db_session.rollback()
    for model in (DocumentChunk, KnowledgeSource):
        db_session.query(model).filter(model.project_id == project.id).delete(
            synchronize_session=False
        )
    db_session.query(Project).filter(Project.id == project.id).delete()
    db_session.query(Team).filter(Team.id == team.id).delete()
    db_session.commit()


def link(path, title=None):
    return {"href": f"{PREFIX}/{path}", **({"title": title} if title else {})}


def collection(*items):
    return httpx.Response(200, json={"_embedded": {"elements": list(items)}})


@respx.mock
def test_work_package_is_rendered_live_without_internal_comments(db_session, source):
    respx.get(f"{API}/work_packages/11").mock(
        return_value=httpx.Response(
            200,
            json={
                "id": 11,
                "subject": "Umstellung",
                "description": {"raw": "x", "html": "<p><strong>COSGN00C</strong></p>"},
                "dueDate": "2026-12-20",
                "customField1": "4711",
                "_links": {
                    "schema": link("work_packages/schemas/5-1"),
                    "status": link("statuses/1", "New"),
                    "type": link("types/1", "Bug"),
                    "project": link("projects/5", "Abrechnung"),
                    "children": [link("work_packages/12", "Paket 12")],
                },
            },
        )
    )
    respx.get(f"{API}/work_packages/schemas/5-1").mock(
        return_value=httpx.Response(200, json={"customField1": {"name": "Mandant"}})
    )
    respx.get(f"{API}/relations").mock(
        return_value=collection(
            {
                "type": "blocks",
                "reverseType": "blocked",
                "_links": {
                    "from": link("work_packages/13", "Freigabe"),
                    "to": link("work_packages/11", "Umstellung"),
                },
            }
        )
    )
    respx.get(f"{API}/work_packages/11/activities").mock(
        return_value=collection(
            {
                "comment": {"raw": "Bitte prüfen", "html": "<p>Bitte <em>prüfen</em></p>"},
                "_links": {"user": {"href": f"{PREFIX}/users/4"}},
            },
            {"comment": {"raw": "intern"}, "internal": True, "_links": {}},
            {"comment": {"raw": ""}, "_links": {}},
        )
    )
    respx.get(f"{API}/users/4").mock(return_value=httpx.Response(403, json={}))
    respx.get(f"{API}/work_packages/11/attachments").mock(
        return_value=collection(
            {
                "fileName": "plan.pdf",
                "fileSize": 12,
                "_links": {"downloadLocation": {"href": f"{PREFIX}/attachments/9/content"}},
            }
        )
    )

    user = SimpleNamespace(id=1)
    doc = web.resolve_web_document(
        db_session, user, source, f"{BASE}/work_packages/11/overview", True
    )["document"]

    assert doc["origin"] == "live" and doc["kind"] == "ticket" and doc["identifier"] == "#11"
    facts = {fact["key"]: fact["values"] for fact in doc["facts"]}
    assert facts["status"] == ["New"] and facts["custom:customField1"] == ["4711"]
    assert facts["due"] == ["2026-12-20"]
    assert "<strong>COSGN00C</strong>" in doc["body_html"]
    assert [c["body_html"] for c in doc["comments"]] == ["<p>Bitte <em>prüfen</em></p>"]
    related = {(r["relation"], r["title"], r["source_id"]) for r in doc["related"]}
    # Die indizierte Unteraufgabe öffnet in Codena, der nicht indizierte Vorgänger bei OpenProject.
    assert related == {("subtask", "Paket 12", source.id), ("blocked_by", "Freigabe", None)}
    assert doc["attachments"][0]["name"] == "plan.pdf"
    assert "web-asset" in doc["attachments"][0]["url"]
    assert respx.calls[0].request.headers["authorization"].startswith("Basic ")
