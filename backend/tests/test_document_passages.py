"""Dokumentstellen im Belegpaket (17.12.2026, Chat-Probe MVS 3.8j DADSM): Handbuch, Tickets und Wiki kommen nur ins
Paket, wenn das Projekt Dokumente hat und eine Stelle die Mindestähnlichkeit erreicht. Derselbe Baustein für COBOL und
Java; die Schwelle gilt auch für die Textstellen-Treffer."""

import json

import pytest

import core.config as cfg
from codena_models.database import CodeEntity, DocumentChunk, KnowledgeSource, User
from services import answer_context, concept_search
from services.agent_document_read import read_indexed_document
from services.chat_sources import extract_tool_sources
from tests.conftest import TEST_USERNAME

_PDF = "/watched/docs/dadsm/SY26-3828-2_DADSM_Logic.pdf"


@pytest.fixture
def user(db_session, test_project):
    return db_session.query(User).filter(User.username == TEST_USERNAME).one()


@pytest.fixture
def project(db_session, test_project):
    yield test_project
    for model in (CodeEntity, DocumentChunk, KnowledgeSource):
        db_session.query(model).filter(model.project_id == test_project).delete()
    db_session.commit()


def _source(db, project, team, kind, name):
    source = KnowledgeSource(name=name, type=kind, project_id=project, team_id=team)
    db.add(source)
    db.flush()
    return source


def _passage(db, project, source, path, start, end, text, title=None):
    chunk = DocumentChunk(
        project_id=project,
        source_id=source.id,
        file_path=path,
        start_line=start,
        end_line=end,
        content=text,
        metadata_json={"title": title or path.rsplit("/", 1)[-1], "source_type": source.type},
    )
    db.add(chunk)
    db.flush()
    return chunk


class _Index:
    """Steht für Einbettung und Vektorsuche; merkt sich, womit gesucht wurde."""

    def __init__(self, monkeypatch, chunks):
        self.calls: list[dict] = []
        self.embedded = 0

        def embed(*_args, **_kwargs):
            self.embedded += 1
            return [0.1]

        def nearest(_db, _project_id, _vector, **kwargs):
            self.calls.append(kwargs)
            wanted = kwargs.get("source_ids")
            return [c for c in chunks if wanted is None or c.source_id in wanted]

        monkeypatch.setattr(concept_search, "_embed_query", embed)
        monkeypatch.setattr(concept_search, "nearest_project_chunks", nearest)
        monkeypatch.setattr(answer_context, "_embedding_scores", lambda *_a, **_k: None)
        monkeypatch.setattr(answer_context, "stale_sources", lambda *_a, **_k: [])


def test_cobol_question_gets_the_handbook_passages_next_to_the_program(
    db_session, user, project, test_team, monkeypatch
):
    git = _source(db_session, project, test_team, "Git", "carddemo")
    folder = _source(db_session, project, test_team, "FolderWatch", "Handbuch")
    db_session.add(
        CodeEntity(
            project_id=project,
            source_id=git.id,
            name="COACTUPC",
            type="program",
            qualified_name="COACTUPC",
            file_path="app/cbl/COACTUPC.cbl",
            start_line=1,
            end_line=400,
        )
    )
    first = _passage(
        db_session, project, folder, _PDF, 532, 560, "The Scratch routine deletes data sets."
    )
    second = _passage(db_session, project, folder, _PDF, 600, 640, "Format-0 DSCBs are written.")
    db_session.commit()
    index = _Index(monkeypatch, [first, second])

    result = answer_context.build_answer_context(
        db_session, user, project, question="Was macht COACTUPC laut Handbuch?"
    )

    assert result["resolved"][0]["symbol"] == "COACTUPC"
    passages = result["documents"]["passages"]
    assert [p["cite"] for p in passages] == [f"{_PDF}:532", f"{_PDF}:600"]
    assert passages[0]["source_id"] == folder.id and passages[0]["source_type"] == "FolderWatch"
    assert passages[0]["document"] == "SY26-3828-2_DADSM_Logic.pdf"
    assert result["documents"]["min_similarity"] == cfg.EVIDENCE_MIN_SIMILARITY
    # Gesucht wird nur in den Dokumentquellen und nur oberhalb der Mindestähnlichkeit.
    search = index.calls[-1]
    assert search["source_ids"] == [folder.id]
    assert search["max_distance"] == pytest.approx(1.0 - cfg.EVIDENCE_MIN_SIMILARITY)


def test_java_question_gets_ticket_passages_capped_per_document(
    db_session, user, project, test_team, monkeypatch
):
    _source(db_session, project, test_team, "Git", "syncope")
    jira = _source(db_session, project, test_team, "Jira", "jira")
    db_session.add(
        CodeEntity(
            project_id=project,
            name="UserLogic",
            type="class",
            qualified_name="org.apache.syncope.UserLogic",
            file_path="core/logic/UserLogic.java",
            start_line=1,
            end_line=300,
        )
    )
    chunks = [
        _passage(db_session, project, jira, "SYNCOPE-2013", start, start + 9, f"Abschnitt {start}")
        for start in (1, 11, 21, 31)
    ] + [_passage(db_session, project, jira, "SYNCOPE-7", 1, 9, "anderes Issue")]
    db_session.commit()
    _Index(monkeypatch, chunks)

    result = answer_context.build_answer_context(
        db_session, user, project, question="Was passiert in UserLogic beim Anlegen?"
    )

    cites = [p["cite"] for p in result["documents"]["passages"]]
    # Ohne Frage nach Dokumentation: höchstens drei Stellen, je Dokument höchstens zwei.
    assert cites == ["SYNCOPE-2013:1", "SYNCOPE-2013:11", "SYNCOPE-7:1"]


def test_a_project_without_documents_is_not_searched_at_all(
    db_session, user, project, test_team, monkeypatch
):
    _source(db_session, project, test_team, "Git", "carddemo")
    db_session.add(
        CodeEntity(
            project_id=project,
            name="COACTUPC",
            type="program",
            qualified_name="COACTUPC",
            file_path="app/cbl/COACTUPC.cbl",
            start_line=1,
            end_line=400,
        )
    )
    db_session.commit()
    index = _Index(monkeypatch, [])

    result = answer_context.build_answer_context(
        db_session, user, project, question="Was macht COACTUPC laut Handbuch?"
    )

    assert "documents" not in result
    assert index.embedded == 0


def test_nothing_above_the_minimum_similarity_leaves_the_block_out(
    db_session, user, project, test_team, monkeypatch
):
    folder = _source(db_session, project, test_team, "FolderWatch", "Handbuch")
    _passage(db_session, project, folder, _PDF, 1, 20, "Inhalt")
    db_session.commit()
    _Index(monkeypatch, [])  # die Suche schneidet unterhalb der Schwelle ab und liefert nichts

    assert (
        concept_search.document_passages(db_session, user, project, "Wie backe ich Brot?") is None
    )


def test_passages_already_in_concept_hits_are_not_repeated(
    db_session, user, project, test_team, monkeypatch
):
    folder = _source(db_session, project, test_team, "FolderWatch", "Handbuch")
    first = _passage(db_session, project, folder, _PDF, 532, 560, "Scratch")
    second = _passage(db_session, project, folder, _PDF, 600, 640, "Format 0")
    db_session.commit()
    _Index(monkeypatch, [first, second])

    found = concept_search.document_passages(
        db_session, user, project, "Scratch", skip={(_PDF, 532)}
    )

    assert [p["cite"] for p in found["passages"]] == [f"{_PDF}:600"]


def test_concept_hits_use_the_same_minimum_similarity_and_mark_document_hits(
    db_session, user, project, test_team, monkeypatch
):
    folder = _source(db_session, project, test_team, "FolderWatch", "Handbuch")
    chunk = _passage(db_session, project, folder, _PDF, 532, 560, "Scratch")
    db_session.commit()
    index = _Index(monkeypatch, [chunk])

    hit = concept_search.concept_hits(db_session, user, project, "Löschen eines Datasets")["hits"][
        0
    ]

    assert index.calls[0]["max_distance"] == pytest.approx(1.0 - cfg.EVIDENCE_MIN_SIMILARITY)
    assert hit["cite"] == f"{_PDF}:532" and hit["source_id"] == folder.id


def test_document_passages_become_sources_of_their_knowledge_source():
    result = {
        "resolved": [],
        "documents": {
            "passages": [
                {"cite": f"{_PDF}:532", "lines": [532, 560], "source_id": 4068},
                {"cite": "SYNCOPE-2013:11", "lines": [11, 20], "source_id": 12},
            ]
        },
    }
    sources: list[dict] = []

    extract_tool_sources(
        {"type": "tool_result", "name": "answer_context", "result": json.dumps(result)},
        sources,
        9160,
    )

    assert sources == [
        {"file": _PDF, "lines": [532, 560], "source_id": 4068},
        {"file": "SYNCOPE-2013", "lines": [11, 20], "source_id": 12},
    ]


def test_a_folder_document_is_read_by_its_path_or_its_file_name(
    db_session, user, project, test_team
):
    folder = _source(db_session, project, test_team, "FolderWatch", "Handbuch")
    _passage(db_session, project, folder, _PDF, 532, 560, "The Scratch routine")
    db_session.commit()

    by_path = read_indexed_document(
        db_session, project_id=project, user_id=user.id, path=_PDF, start_line=530
    )
    by_name = read_indexed_document(
        db_session,
        project_id=project,
        user_id=user.id,
        path="SY26-3828-2_DADSM_Logic.pdf",
        start_line=530,
    )

    assert by_path["document_path"] == by_name["document_path"] == _PDF
    assert by_name["sections"][0]["content"] == "The Scratch routine"


def test_search_in_document_sources_keeps_to_those_sources_and_the_minimum_similarity(
    db_session, project, test_team
):
    from services.ollama_client import nearest_project_chunks

    git = _source(db_session, project, test_team, "Git", "code")
    folder = _source(db_session, project, test_team, "FolderWatch", "Handbuch")
    rows = [
        (git, "app/A.cbl", [1.0, 0.0, 0.0]),  # am ähnlichsten, aber Code
        (folder, _PDF, [0.9, 0.1, 0.0]),  # Dokument, ähnlich
        (folder, "/watched/docs/other.pdf", [0.0, 1.0, 0.0]),  # Dokument, ohne Bezug
    ]
    for source, path, vector in rows:
        chunk = _passage(db_session, project, source, path, 1, 9, path)
        chunk.embedding, chunk.embedding_dimension = vector, 3
    db_session.commit()

    found = nearest_project_chunks(
        db_session,
        project,
        [1.0, 0.0, 0.0],
        limit=5,
        max_distance=1.0 - 0.55,
        source_ids=[folder.id],
    )

    assert [chunk.file_path for chunk in found] == [_PDF]
