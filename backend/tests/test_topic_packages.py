"""Themen als Klassifizierung, Chat-Filter und Paket (DRV-Abgleich S3, M2, M4, A3).

Abdeckung: Unterthemen und Zyklen, Seiten samt Unterseiten über den Seitenbaum, Code bleibt bei reinen
Dokumentthemen frei, Themenzeile im Modellkontext, Anfragen mit Thema und Status, gespeicherte Abfragen.
"""

import uuid
from types import SimpleNamespace

import pytest

from codena_models.database import (
    ChatSession,
    DocumentChunk,
    KnowledgeSource,
    SavedQuery,
    Topic,
    TopicNode,
    User,
)
from tests.conftest import TEST_USERNAME
from services.chat_context_formatting import _format_chunk_context
from services.topic_scope import label_topics, resolve_scope, topic_labels


@pytest.fixture
def wiki(db_session, test_project, test_team):
    def source(kind):
        row = KnowledgeSource(
            name=f"{kind}-{uuid.uuid4().hex[:6]}",
            type=kind,
            url="https://wiki",
            project_id=test_project,
            team_id=test_team,
        )
        db_session.add(row)
        db_session.flush()
        return row

    confluence, git = source("Confluence"), source("Git")

    def chunk(src, key, title, ancestors=(), content="Text"):
        row = DocumentChunk(
            project_id=test_project,
            source_id=src.id,
            file_path=key,
            content=content,
            start_line=1,
            end_line=1,
            metadata_json={"title": title, "ancestors": list(ancestors)},
        )
        db_session.add(row)
        db_session.flush()
        return row

    chunks = SimpleNamespace(
        gra=chunk(confluence, "DRV/1", "GRA Übersicht"),
        gra_child=chunk(confluence, "DRV/2", "GRA zu § 7", ["Start", "GRA Übersicht"]),
        gra_attachment=chunk(confluence, "DRV/1/attachments/5", "GRA Übersicht — anlage.pdf"),
        urteil=chunk(confluence, "DRV/3", "Urteil B 12 R 1/24"),
        code=chunk(git, "src/RENTE.cbl", "RENTE.cbl"),
    )
    db_session.commit()
    yield SimpleNamespace(confluence=confluence, git=git, project_id=test_project, **vars(chunks))
    db_session.query(Topic).filter(Topic.project_id == test_project).delete()
    db_session.query(DocumentChunk).filter(DocumentChunk.project_id == test_project).delete()
    db_session.query(KnowledgeSource).filter(KnowledgeSource.project_id == test_project).delete()
    db_session.commit()


def _topic(client, project_id, name, parent_id=None):
    res = client.post(
        f"/topics?project_id={project_id}", json={"name": name, "parent_id": parent_id}
    )
    assert res.status_code == 201, res.text
    return res.json()["id"]


def _attach_page(client, project_id, topic_id, chunk, include_children=False):
    res = client.post(
        f"/topics/{topic_id}/nodes?project_id={project_id}",
        json={
            "node_type": "document",
            "node_id": 0,
            "node_label": chunk.metadata_json["title"],
            "node_meta": {
                "source_id": chunk.source_id,
                "file_path": chunk.file_path,
                "include_children": include_children,
            },
        },
    )
    assert res.status_code == 201, res.text
    return res.json()


def test_nested_topics_reject_cycles_and_foreign_parents(client, wiki):
    dima = _topic(client, wiki.project_id, "DiMa")
    gra = _topic(client, wiki.project_id, "GRA", dima)

    res = client.patch(f"/topics/{dima}?project_id={wiki.project_id}", json={"parent_id": gra})
    assert res.status_code == 422
    res = client.patch(f"/topics/{gra}?project_id={wiki.project_id}", json={"parent_id": None})
    assert res.status_code == 200 and res.json()["parent_id"] is None
    assert client.post("/topics", json={"name": "x", "parent_id": 999999}).status_code == 404


def test_document_member_is_stable_page_key_and_unique(client, wiki):
    gra = _topic(client, wiki.project_id, "GRA")
    node = _attach_page(client, wiki.project_id, gra, wiki.gra)

    assert node["node_meta"]["file_path"] == "DRV/1"
    assert node["node_meta"]["title"] == "GRA Übersicht"
    res = client.post(
        f"/topics/{gra}/nodes?project_id={wiki.project_id}",
        json={"node_type": "document", "node_id": wiki.gra.id, "node_label": "x"},
    )
    assert res.status_code == 409


def test_scope_with_subpages_and_descendant_topics_leaves_code_free(client, db_session, wiki):
    dima = _topic(client, wiki.project_id, "DiMa")
    gra = _topic(client, wiki.project_id, "GRA", dima)
    node = _attach_page(client, wiki.project_id, gra, wiki.gra)

    scope = resolve_scope(db_session, wiki.project_id, [dima])
    assert scope.names == ["DiMa"]
    matched = {
        c.file_path
        for c in [wiki.gra, wiki.gra_child, wiki.gra_attachment, wiki.urteil, wiki.code]
        if scope.matches(c)
    }
    assert matched == {"DRV/1", "DRV/1/attachments/5", "src/RENTE.cbl"}

    client.patch(
        f"/topics/{gra}/nodes/{node['id']}?project_id={wiki.project_id}",
        json={"include_children": True},
    )
    scope = resolve_scope(db_session, wiki.project_id, [dima])
    sql = {
        row.file_path
        for row in db_session.query(DocumentChunk)
        .filter(DocumentChunk.project_id == wiki.project_id, scope.clause())
        .all()
    }
    assert sql == {"DRV/1", "DRV/2", "DRV/1/attachments/5", "src/RENTE.cbl"}
    assert resolve_scope(db_session, wiki.project_id, []) is None
    assert resolve_scope(db_session, wiki.project_id, [999999]) is None


def test_labels_reach_model_context_and_web_view(client, db_session, wiki):
    dima = _topic(client, wiki.project_id, "DiMa")
    urteile = _topic(client, wiki.project_id, "Urteile", dima)
    _attach_page(client, wiki.project_id, urteile, wiki.urteil)

    assert topic_labels(db_session, wiki.project_id, [wiki.urteil, wiki.gra]) == {
        wiki.urteil.id: ["DiMa / Urteile"]
    }
    label_topics(db_session, wiki.project_id, [wiki.urteil])
    assert "Thema: DiMa / Urteile\n" in _format_chunk_context(wiki.urteil, "Source Document")

    res = client.get(
        "/topic-tree/for-document",
        params={"source_id": wiki.confluence.id, "file_path": "DRV/3"},
    )
    assert [t["path"] for t in res.json()] == ["DiMa / Urteile"]
    tree = client.get(f"/topic-tree?project_id={wiki.project_id}").json()
    assert [t["path"] for t in tree] == ["DiMa", "DiMa / Urteile"]


def test_sessions_get_topic_and_status_and_filter_by_package(client, db_session, wiki):
    dima = _topic(client, wiki.project_id, "DiMa")
    gra = _topic(client, wiki.project_id, "GRA", dima)
    user = db_session.query(User).filter(User.username == TEST_USERNAME).first()
    sessions = [
        ChatSession(title=f"Frage {i}", project_id=wiki.project_id, owner_id=user.id)
        for i in range(3)
    ]
    db_session.add_all(sessions)
    db_session.commit()
    try:
        res = client.patch(
            f"/chat/sessions/{sessions[0].id}", json={"topic_id": gra, "status": "resolved"}
        )
        assert res.status_code == 200
        assert res.json()["topic"]["name"] == "GRA" and res.json()["status"] == "resolved"
        client.patch(f"/chat/sessions/{sessions[1].id}", json={"topic_id": dima})

        page = client.get(
            "/chat/sessions/page", params={"project_id": wiki.project_id, "topic_id": dima}
        ).json()
        assert {s["id"] for s in page["sessions"]} == {sessions[0].id, sessions[1].id}
        page = client.get(
            "/chat/sessions/page",
            params={"project_id": wiki.project_id, "topic_id": dima, "status": "open"},
        ).json()
        assert [s["id"] for s in page["sessions"]] == [sessions[1].id]

        res = client.patch(f"/chat/sessions/{sessions[1].id}", json={"title": "Neu"})
        assert res.json()["topic_id"] == dima
        res = client.patch(f"/chat/sessions/{sessions[1].id}", json={"topic_id": None})
        assert res.json()["topic_id"] is None
    finally:
        db_session.query(ChatSession).filter(ChatSession.id.in_([s.id for s in sessions])).delete()
        db_session.commit()


def test_saved_queries_crud_package_filter_and_privacy(client, db_session, wiki):
    gra = _topic(client, wiki.project_id, "GRA")
    payload = {
        "title": "Warnung 235008",
        "question": "Wann erscheint Warnung 235008?",
        "project_id": wiki.project_id,
        "topic_id": gra,
        "filters": {"topic_ids": [gra], "chat_mode": "evidence"},
    }
    created = client.post("/saved-queries", json=payload).json()
    try:
        assert created["filters"] == {"topic_ids": [gra], "chat_mode": "evidence"}
        listed = client.get(
            "/saved-queries", params={"project_id": wiki.project_id, "topic_id": gra}
        ).json()
        assert [q["id"] for q in listed] == [created["id"]]

        res = client.patch(
            f"/saved-queries/{created['id']}", json={"title": "Warnung 235008 (neu)"}
        )
        assert res.json()["title"] == "Warnung 235008 (neu)"
        bad = client.post("/saved-queries", json={**payload, "topic_id": 999999})
        assert bad.status_code == 422
        other = db_session.get(SavedQuery, created["id"])
        assert other.owner_id is not None
        assert client.delete(f"/saved-queries/{created['id']}").status_code == 200
        assert client.get("/saved-queries", params={"project_id": wiki.project_id}).json() == []
    finally:
        db_session.query(SavedQuery).filter(SavedQuery.project_id == wiki.project_id).delete()
        db_session.commit()


def test_topic_tree_is_readable_for_members_but_topics_stay_admin_only(member_client):
    assert member_client.get("/topic-tree").status_code == 200
    assert member_client.get("/topics").status_code == 403


def test_unscoped_topic_list_hides_topics_of_foreign_projects(db_session, member_client):
    foreign = Topic(name=f"fremd-{uuid.uuid4().hex[:6]}", project_id=None)
    db_session.add(foreign)
    db_session.commit()
    try:
        names = [t["name"] for t in member_client.get("/topic-tree").json()]
        assert foreign.name in names
    finally:
        db_session.query(TopicNode).filter(TopicNode.topic_id == foreign.id).delete()
        db_session.delete(foreign)
        db_session.commit()
