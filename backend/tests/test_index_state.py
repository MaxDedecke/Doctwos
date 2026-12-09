"""Indexstand einer Wissensquelle: Erkennung, Hinweis in Antworten, Job-Center."""

import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from services import answer_context
from api import jobs as jobs_api
from codena_models.database import (
    ChatSession,
    CodeEdge,
    CodeEntity,
    DocumentChunk,
    KnowledgeSource,
    User,
)
from services import index_state

INDEXED = datetime(2026, 10, 1, 8, 30, tzinfo=timezone.utc)


def _source(status, indexed_at=INDEXED, commit="0123456789abcdef", interval=0):
    return SimpleNamespace(
        id=7,
        name="carddemo",
        sync_status=status,
        indexed_at=indexed_at,
        sync_interval_minutes=interval,
        sync_cursor={"last_commit": commit} if commit else None,
    )


@pytest.mark.parametrize(
    ("status", "indexed_at", "running", "expected"),
    [
        ("completed", INDEXED, None, "current"),
        ("pending", INDEXED, None, "current"),  # erneut eingereiht, Daten unverändert
        ("pending", None, None, "not_indexed"),
        ("syncing", INDEXED, True, "updating"),
        ("syncing", INDEXED, None, "updating"),  # Redis unbekannt: nicht als Absturz werten
        ("syncing", INDEXED, False, "interrupted"),
        ("error", INDEXED, None, "incomplete"),
        ("cancelled", INDEXED, None, "incomplete"),
        ("error", None, None, "not_indexed"),
    ],
)
def test_index_state_distinguishes_running_crashed_and_failed_runs(
    status, indexed_at, running, expected
):
    assert index_state.index_state(_source(status, indexed_at), running) == expected


def test_a_source_not_refreshed_for_three_intervals_is_overdue():
    now = datetime.now(timezone.utc)
    fresh = _source("completed", now - timedelta(minutes=90), interval=60)
    old = _source("completed", now - timedelta(minutes=181), interval=60)
    manual = _source("completed", now - timedelta(days=400), interval=0)

    assert index_state.index_state(fresh, None) == "current"
    assert index_state.index_state(old, None) == "overdue"
    assert index_state.index_state(manual, None) == "current"
    assert "länger nicht aktualisiert" in index_state.describe(old, "overdue")["note"]


def test_answer_notice_names_the_last_complete_revision():
    entry = index_state.describe(_source("syncing"), "interrupted")
    notice = index_state.answer_notice([entry])
    assert "„carddemo“ Einlesen wurde abgebrochen" in notice
    assert "Commit 0123456789" in notice and "2026-10-01 08:30 UTC" in notice
    assert "unterschiedlichen Ständen" in notice
    assert index_state.answer_notice([]) == ""


def test_compact_status_counts_every_source_but_names_only_the_worst_few():
    stale = [
        index_state.describe(_source("completed", interval=60), "overdue") for _ in range(6)
    ] + [index_state.describe(_source("syncing"), "interrupted")]

    status = index_state.compact_status(stale)

    assert status["stale_sources"] == 7
    assert status["states"] == {"interrupted": 1, "overdue": 6}
    assert [s["state"] for s in status["sources"]] == ["interrupted", "overdue", "overdue"]
    assert status["more_sources"] == 4
    assert status["sources"][0]["indexed_revision"] == "0123456789ab"
    assert "note" not in status["sources"][0]
    assert index_state.compact_status([]) is None


@pytest.fixture
def project_source(db_session, test_project, test_team):
    source = KnowledgeSource(
        name="Indexstand-Quelle",
        type="Git",
        project_id=test_project,
        team_id=test_team,
        sync_status="completed",
        indexed_at=INDEXED,
        sync_interval_minutes=0,
        sync_cursor={"last_commit": "feedfacecafe"},
    )
    db_session.add(source)
    db_session.commit()
    db_session.refresh(source)
    yield source
    db_session.rollback()
    db_session.query(ChatSession).filter(ChatSession.project_id == test_project).delete()
    db_session.delete(source)
    db_session.commit()


def test_evidence_pack_carries_the_index_status_only_when_the_index_is_mixed(
    db_session, test_project, project_source, monkeypatch
):
    assert "index_status" not in answer_context._with_index_status(db_session, test_project, {})

    project_source.sync_status = "syncing"
    db_session.commit()
    monkeypatch.setattr(index_state, "sync_running", lambda _source_id: False)

    status = answer_context._with_index_status(db_session, test_project, {})["index_status"]
    assert [(s["source"], s["state"]) for s in status["sources"]] == [
        ("Indexstand-Quelle", "interrupted")
    ]
    assert status["sources"][0]["indexed_revision"] == "feedfacecafe"
    assert status["stale_sources"] == 1 and "more_sources" not in status


# Java wie Eval-Fall E-J6 (Syncope: sieben überfällige Quellen), COBOL über ein gemeinsames Dataset.
_SHARED_CASES = {
    "java": {
        "symbol": "ConsoleITCase",
        "path": "src/ConsoleITCase.java",
        "line": '        String value{n} = properties.getProperty("console.setting.{n}", "default-{n}");',
        "step": "step{k}",
        "question": "Welche Klassen nutzen dieselbe Ressource?",
        "members": [
            ("ConsoleITCase", "class", "load", "method", "src/ConsoleITCase.java"),
            ("EnduserITCase", "class", "boot", "method", "src/EnduserITCase.java"),
        ],
        "target": ("test.properties", "properties_file", "res/test.properties"),
        "edge": "USES_RESOURCE",
    },
    "cobol": {
        "symbol": "PAYA",
        "path": "cbl/PAYA.cbl",
        "line": "           MOVE WS-INPUT-FIELD-{n} TO WS-OUTPUT-FIELD-{n} OF PAY-RECORD-OUT.",
        "step": "STEP-{k}-PARA",
        "question": "Welche Programme nutzen dieselbe Datei?",
        "members": [
            ("PAYA", "program", "OPEN-PARA", "paragraph", "cbl/PAYA.cbl"),
            ("PAYB", "program", "READ-PARA", "paragraph", "cbl/PAYB.cbl"),
        ],
        "target": ("PAY.MASTER", "jcl_dataset", "jcl/PAY.jcl"),
        "edge": None,
    },
}


@pytest.mark.parametrize("language", sorted(_SHARED_CASES))
def test_many_stale_sources_do_not_push_the_evidence_out_of_the_pack(
    db_session, test_project, test_team, language
):
    case = _SHARED_CASES[language]
    user = db_session.query(User).filter_by(username="test-fixture-user").one()
    old = datetime.now(timezone.utc) - timedelta(days=30)
    sources = [
        KnowledgeSource(
            name=f"syncope-langer-quellenname-fuer-den-indexstand-{i:02d}",
            type="Git",
            project_id=test_project,
            team_id=test_team,
            sync_status="completed",
            indexed_at=old,
            sync_interval_minutes=60,
            sync_cursor={"last_commit": f"{i:02d}" + "ab" * 19},
        )
        for i in range(7)
    ]
    db_session.add_all(sources)
    db_session.flush()
    source_id = sources[0].id

    def entity(name, type_, path, parent=None, start=1, end=2):
        row = CodeEntity(
            project_id=test_project,
            source_id=source_id,
            file_path=path,
            name=name,
            qualified_name=name,
            type=type_,
            start_line=start,
            end_line=end,
            parent_id=parent.id if parent else None,
            meta_json={},
        )
        db_session.add(row)
        db_session.flush()
        return row

    def edge(src, dst, type_, line, meta=None):
        db_session.add(
            CodeEdge(
                project_id=test_project,
                src_entity_id=src.id,
                dst_entity_id=dst.id,
                dst_name=dst.name,
                type=type_,
                resolution="resolved",
                src_start_line=line,
                src_end_line=line,
                meta_json=meta or {},
            )
        )

    try:
        target = entity(*case["target"])
        for i, (unit, unit_type, member, member_type, path) in enumerate(case["members"]):
            owner = entity(unit, unit_type, path, end=160 if i == 0 else 2)
            routine = entity(member, member_type, path, owner)
            for k in range(10 if i == 0 else 0):
                entity(case["step"].format(k=k), member_type, path, owner, 10 + 15 * k, 24 + 15 * k)
            if case["edge"]:
                edge(routine, target, case["edge"], 12 + i)
            else:
                fd = entity(f"{unit}-FILE", "file_fd", path, owner)
                edge(fd, target, "ASSIGNED_DATASET", 2)
                edge(routine, fd, "USES", 12 + i, {"open_mode": "INPUT"})
        db_session.add(
            DocumentChunk(
                project_id=test_project,
                source_id=source_id,
                file_path=case["path"],
                content="\n".join(case["line"].format(n=n) for n in range(1, 161)),
                content_hash="fixture",
                start_line=1,
                end_line=160,
            )
        )
        db_session.commit()

        pack = answer_context.build_answer_context(
            db_session,
            user,
            test_project,
            question=case["question"],
            symbols=[case["symbol"]],
            use_embeddings=False,
        )

        assert len(json.dumps(pack, ensure_ascii=False)) <= 8000
        assert pack["evidence"] and len(pack["evidence"][0]["expanded"]) == 4
        assert not [p for p in pack.get("truncation", []) if p.startswith("evidence")]
        users = pack["evidence"][0]["shared_files"]["files"][0]["users"]
        assert len(users) == 2
        status = pack["index_status"]
        assert status["stale_sources"] == 7 and status["states"] == {"overdue": 7}
        assert len(status.get("sources", [])) <= 3
    finally:
        db_session.rollback()
        db_session.query(DocumentChunk).filter_by(project_id=test_project).delete()
        db_session.query(CodeEdge).filter_by(project_id=test_project).delete()
        db_session.query(CodeEntity).filter_by(project_id=test_project).update({"parent_id": None})
        db_session.query(CodeEntity).filter_by(project_id=test_project).delete()
        db_session.query(KnowledgeSource).filter_by(project_id=test_project).delete()
        db_session.commit()


def test_a_crashed_sync_is_shown_as_failed_and_can_be_restarted(
    client, db_session, project_source, monkeypatch
):
    project_source.sync_status = "syncing"
    db_session.commit()

    monkeypatch.setattr(jobs_api, "sync_running", lambda _source_id: True)
    job = next(
        j for j in client.get("/jobs").json()["jobs"] if j["key"] == f"source:{project_source.id}"
    )
    assert (job["status"], job["can_resume"]) == ("running", False)

    monkeypatch.setattr(jobs_api, "sync_running", lambda _source_id: False)
    job = next(
        j for j in client.get("/jobs").json()["jobs"] if j["key"] == f"source:{project_source.id}"
    )
    assert (job["status"], job["can_resume"]) == ("failed", True)
    assert "Einlesen abgebrochen" in job["error_message"]

    sent = []
    monkeypatch.setattr(jobs_api.celery_app, "send_task", lambda *a, **k: sent.append(a))
    assert client.post(f"/jobs/source/{project_source.id}/start").status_code == 200
    assert sent == [("process_knowledge_source",)]


@pytest.mark.parametrize("agent", [False, True])
def test_the_streamed_answer_is_the_final_answer_including_index_notice(
    client, db_session, test_project, project_source, monkeypatch, agent
):
    """Was nach der Modellantwort angehängt wird (Indexhinweis, Quellen-Rückfall des
    Agenten), muss schon im gestreamten ``answer`` stehen, nicht erst nach Neuladen."""
    project_source.sync_status = "error"
    db_session.commit()

    async def embed(*args, **kwargs):
        return [0.01] * 1024

    async def stream(**kwargs):
        if agent:
            yield {
                "type": "tool_result",
                "name": "view_repo_file",
                "id": "call-1",
                "result": json.dumps(
                    {"file_path": "src/PAY.cbl", "start_line": 10, "end_line": 12}
                ),
            }
        yield {"type": "answer", "content": "Die Zahlung wird geprüft."}

    monkeypatch.setattr("services.chat_service.embed_text", embed)
    monkeypatch.setattr("services.chat_turn.agent_profile_supports_tools", lambda _: agent)
    monkeypatch.setattr("services.chat_turn.stream_agent_events", stream)
    monkeypatch.setattr("services.chat_turn.stream_standard_rag_events", stream)

    response = client.post(
        "/chat",
        json={"message": "Wie wird die Zahlung geprüft?", "project_id": test_project},
    )
    assert response.status_code == 200
    events = [
        json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")
    ]
    types = [event["type"] for event in events]
    assert types.count("answer") == 1
    assert types.index("answer") < types.index("sources")

    streamed = next(event["content"] for event in events if event["type"] == "answer")
    assert (
        "Hinweis zum Indexstand" in streamed and "letztes Einlesen endete mit Fehlern" in streamed
    )
    if agent:
        assert "`src/PAY.cbl:10`" in streamed

    session_uuid = next(e["session_uuid"] for e in events if e["type"] == "session")
    history = client.get(f"/chat/sessions/by-uuid/{session_uuid}/messages").json()
    stored = next(row for row in history if row["role"] == "assistant")
    assert stored["content"] == streamed
    assert stored["metadata_json"]["index_status"][0]["state"] == "incomplete"
