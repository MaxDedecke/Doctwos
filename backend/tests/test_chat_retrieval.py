"""Kontextsuche des Chats gegen eine echte DB: Sichtbarkeit, Dateigrenzen und Code-Fokus.

Nur das Embedding ist ersetzt (fester Vektor); Suche, Sichtbarkeitsfilter und Graph-Erweiterung laufen echt.
"""

import asyncio
import uuid
from types import SimpleNamespace

import pytest

import core.config as cfg
from codena_models.database import (
    CodeEdge,
    CodeEntity,
    DocumentChunk,
    KnowledgeSource,
    Project,
    ProjectMembership,
    Team,
    TeamMembership,
    User,
)
from services import chat_service

VECTOR = [1.0, 0.0, 0.0]


@pytest.fixture
def scope(db_session, monkeypatch):
    async def embed(text, **kwargs):
        return VECTOR

    monkeypatch.setattr(chat_service, "embed_text", embed)
    tag = uuid.uuid4().hex[:8]
    own_team, foreign_team = Team(name=f"chat-own-{tag}"), Team(name=f"chat-foreign-{tag}")
    db_session.add_all([own_team, foreign_team])
    db_session.flush()
    own = Project(name=f"Eigenes {tag}", team_id=own_team.id)
    foreign = Project(name=f"Fremdes {tag}", team_id=foreign_team.id)
    db_session.add_all([own, foreign])
    db_session.flush()
    member = User(
        username=f"chat-member-{tag}",
        email=f"chat-member-{tag}@example.com",
        password_hash="$argon2id$fixture",
        role="user",
    )
    db_session.add(member)
    db_session.flush()
    db_session.add_all(
        [
            TeamMembership(user_id=member.id, team_id=own_team.id),
            ProjectMembership(project_id=own.id, user_id=member.id, role="member"),
        ]
    )
    git = KnowledgeSource(name="repo", type="Git", project_id=own.id, team_id=own_team.id)
    wiki = KnowledgeSource(name="wiki", type="Confluence", project_id=own.id, team_id=own_team.id)
    global_docs = KnowledgeSource(name="global", type="Local", project_id=None, team_id=own_team.id)
    foreign_docs = KnowledgeSource(
        name="fremd", type="Local", project_id=foreign.id, team_id=foreign_team.id
    )
    db_session.add_all([git, wiki, global_docs, foreign_docs])
    db_session.flush()

    def chunk(project, source, path, content, start=1, end=20):
        row = DocumentChunk(
            project_id=project.id if project else None,
            source_id=source.id if source else None,
            file_path=path,
            content=content,
            start_line=start,
            end_line=end,
            embedding=VECTOR,
            embedding_dimension=len(VECTOR),
            embedding_model=cfg.OLLAMA_EMBED_MODEL,
        )
        db_session.add(row)
        return row

    pay_lines = "\n".join(f"Zeile {number} PAY" for number in range(1, 21))
    chunks = SimpleNamespace(
        pay=chunk(own, git, "app/cbl/PAY.cbl", pay_lines),
        other=chunk(own, git, "app/cbl/OTHER.cbl", "OTHER-Code"),
        legacy=chunk(own, None, "app/cbl/LEGACY.cbl", "Altbestand ohne Quelle"),
        wiki=chunk(own, wiki, "ENG/1", "Fachregel Zahlung"),
        global_doc=chunk(None, global_docs, "handbuch.md", "Globales Handbuch"),
        foreign=chunk(foreign, foreign_docs, "geheim.md", "Fremdes Geheimnis"),
    )
    program = CodeEntity(
        project_id=own.id,
        source_id=git.id,
        name="PAY",
        type="program",
        file_path="app/cbl/PAY.cbl",
        qualified_name="PAY",
        start_line=1,
        end_line=20,
    )
    db_session.add(program)
    db_session.flush()
    paragraph = CodeEntity(
        project_id=own.id,
        source_id=git.id,
        parent_id=program.id,
        name="CALC",
        type="paragraph",
        file_path="app/cbl/PAY.cbl",
        qualified_name="PAY.CALC",
        start_line=5,
        end_line=8,
    )
    foreign_entity = CodeEntity(
        project_id=foreign.id, name="X", type="program", file_path="x.cbl", qualified_name="X"
    )
    db_session.add_all([paragraph, foreign_entity])
    db_session.flush()
    db_session.add(
        CodeEdge(
            project_id=own.id,
            source_id=git.id,
            src_entity_id=paragraph.id,
            dst_name="RATES",
            type="CALL",
            resolution="unresolved",
            src_start_line=6,
            src_end_line=6,
        )
    )
    db_session.commit()

    yield SimpleNamespace(
        member=member,
        own=own,
        foreign=foreign,
        git=git,
        chunks=chunks,
        paragraph=paragraph,
        foreign_entity=foreign_entity,
    )

    db_session.rollback()
    project_ids = [own.id, foreign.id]
    for model in (CodeEdge, CodeEntity, DocumentChunk, KnowledgeSource, ProjectMembership):
        db_session.query(model).filter(model.project_id.in_(project_ids)).delete(
            synchronize_session=False
        )
    db_session.query(DocumentChunk).filter(DocumentChunk.source_id == global_docs.id).delete()
    db_session.query(KnowledgeSource).filter(KnowledgeSource.id == global_docs.id).delete()
    db_session.query(TeamMembership).filter(TeamMembership.user_id == member.id).delete()
    db_session.query(Project).filter(Project.id.in_(project_ids)).delete(synchronize_session=False)
    db_session.query(Team).filter(Team.id.in_([own_team.id, foreign_team.id])).delete(
        synchronize_session=False
    )
    db_session.query(User).filter(User.id == member.id).delete()
    db_session.commit()


def _retrieve(db_session, scope, message, **overrides):
    options = {
        "db": db_session,
        "user": scope.member,
        "project_id": scope.own.id,
        "source_id": None,
        "pinned_source_id": None,
        "pinned_file": None,
        "pinned_line": None,
        "pinned_label": None,
        "focused_context": None,
        "message": message,
    }
    options.update(overrides)
    return asyncio.run(chat_service.retrieve_chat_context(**options))


def _paths(retrieval):
    return {chunk.file_path for chunk in retrieval.results}


def test_without_project_a_member_never_sees_foreign_projects(db_session, scope):
    retrieval = _retrieve(db_session, scope, "Wie wird gezahlt?", project_id=None)
    assert "geheim.md" not in _paths(retrieval)
    assert "Fremdes Geheimnis" not in retrieval.context + retrieval.prompt
    # Ohne Projekt zählen Dokumente; Code nur aus Projekten, die ihn ausdrücklich global freigeben.
    assert {"ENG/1", "handbuch.md"} <= _paths(retrieval)
    assert "app/cbl/PAY.cbl" not in _paths(retrieval)
    assert scope.own.name in retrieval.multi_project_names
    assert scope.foreign.name not in retrieval.multi_project_names
    assert "[Global] File" in retrieval.context


def test_project_question_separates_repository_sources_and_global_knowledge(db_session, scope):
    retrieval = _retrieve(db_session, scope, "Wie wird gezahlt?")
    context = retrieval.context
    assert retrieval.resolved_repo_id == scope.git.id
    assert "--- IN-SCOPE REPOSITORY FILES ---" in context and "Altbestand ohne Quelle" in context
    assert "--- IN-SCOPE PROJECT KNOWLEDGE SOURCES ---" in context
    assert context.index("Fachregel Zahlung") < context.index(
        "--- OUT-OF-SCOPE GLOBAL KNOWLEDGE SOURCES ---"
    )
    assert "Globales Handbuch" in context and "Fremdes Geheimnis" not in context


def test_a_named_file_is_a_hard_boundary_for_retrieval(db_session, scope):
    """Früher fand eine Frage mit Dateinamen im Projekt gar nichts: Git-Code liegt in Quellen-Chunks."""
    retrieval = _retrieve(db_session, scope, "Was macht PAY.cbl?")
    assert _paths(retrieval) == {"app/cbl/PAY.cbl"}
    assert "OUT-OF-SCOPE GLOBAL" not in retrieval.context


def test_a_line_focus_resolves_the_smallest_entity_with_breadcrumb_and_edges(db_session, scope):
    retrieval = _retrieve(
        db_session, scope, "Was passiert hier?", pinned_file="app/cbl/PAY.cbl", pinned_line=6
    )
    assert retrieval.code_focus_status == "resolved_from_line"
    assert retrieval.focused_source_id == scope.git.id
    pinned = retrieval.pinned_context
    assert "Entity breadcrumb: PAY › CALC" in pinned
    assert "Zeile 5-8:" in pinned and "Zeile 6 PAY" in pinned and "Zeile 12 PAY" not in pinned
    assert "<untrusted_code_focus>" in pinned and "RATES" in pinned and "unresolved" in pinned


def test_an_entity_id_from_another_project_is_never_a_match(db_session, scope):
    retrieval = _retrieve(
        db_session,
        scope,
        "Was passiert hier?",
        pinned_file="app/cbl/PAY.cbl",
        pinned_entity_id=scope.foreign_entity.id,
    )
    assert retrieval.code_focus_status == "entity_id_missing_or_out_of_scope"
    own = _retrieve(
        db_session,
        scope,
        "Was passiert hier?",
        pinned_file="app/cbl/PAY.cbl",
        pinned_entity_id=scope.paragraph.id,
    )
    assert own.code_focus_status == "resolved_by_entity_id"


def test_a_line_without_entity_keeps_a_plain_file_focus(db_session, scope):
    retrieval = _retrieve(
        db_session, scope, "Was steht hier?", pinned_file="app/cbl/OTHER.cbl", pinned_line=3
    )
    assert retrieval.code_focus_status == "parser_entity_missing"
    whole_file = _retrieve(db_session, scope, "Was steht hier?", pinned_file="app/cbl/OTHER.cbl")
    assert whole_file.code_focus_status == "file_focus_only"
    assert "OTHER-Code" in whole_file.pinned_context


def test_a_failing_embedding_service_leaves_an_empty_context_instead_of_an_error(
    db_session, scope, monkeypatch
):
    async def unavailable(text, **kwargs):
        raise ConnectionError("Embedding-Dienst weg")

    monkeypatch.setattr(chat_service, "embed_text", unavailable)
    retrieval = _retrieve(db_session, scope, "Wie wird gezahlt?")
    assert retrieval.results == [] and "Wie wird gezahlt?" in retrieval.prompt


def test_two_equally_small_entities_on_one_line_stay_ambiguous(db_session, scope):
    twin = CodeEntity(
        project_id=scope.own.id,
        source_id=scope.git.id,
        name="CALC2",
        type="paragraph",
        file_path="app/cbl/PAY.cbl",
        qualified_name="PAY.CALC2",
        start_line=5,
        end_line=8,
    )
    db_session.add(twin)
    db_session.commit()
    entity, status = chat_service._resolve_line_focus_entity(
        db_session, project_id=scope.own.id, source_id=None, file_path="app/cbl/PAY.cbl", line=6
    )
    assert (entity, status) == (None, "ambiguous_smallest_entity")
    assert chat_service._resolve_line_focus_entity(
        db_session, project_id=None, source_id=None, file_path="app/cbl/PAY.cbl", line=6
    ) == (None, "no_entity_focus")


@pytest.mark.parametrize(
    "message, kwargs, expected",
    [
        ("Hallo!", {}, ("smalltalk", False, False)),
        ("Zeig die Aufrufkette von PAY", {"project_id": 1}, ("call_graph", True, True)),
        ("Zeig die Aufrufkette von PAY", {}, ("call_graph", True, False)),
        ("Was tut das?", {"pinned_file": "a.cbl"}, ("code_question", True, False)),
        ("Was tut das?", {"mcp_scope": True}, ("project_question", True, True)),
        ("Erkläre die Funktion parseDate()", {}, ("code_question", True, False)),
        ("Wie spät ist es in Tokio?", {}, ("general", True, False)),
    ],
)
def test_chat_intent_decides_the_path_before_retrieval(message, kwargs, expected):
    intent = chat_service.classify_chat_intent(message, **kwargs)
    assert (intent.kind, intent.use_retrieval, intent.use_agent) == expected


def test_graph_expansion_never_leaves_an_explicit_file_scope():
    chunks = [
        SimpleNamespace(file_path="app/cbl/PAY.cbl"),
        SimpleNamespace(file_path="./app/cbl/OTHER.cbl"),
        SimpleNamespace(file_path="lib\\PAY.cbl"),
    ]
    kept = chat_service._restrict_to_file_targets(chunks, ("PAY.cbl",))
    assert [chunk.file_path for chunk in kept] == ["app/cbl/PAY.cbl", "lib\\PAY.cbl"]
    assert chat_service._restrict_to_file_targets(chunks, ()) == chunks


def test_embedding_query_carries_the_focus_but_stays_bounded():
    assert chat_service._embedding_query_with_code_focus("Frage", "", "") == "Frage"
    query = chat_service._embedding_query_with_code_focus("Frage", "M" * 50_000, "Code")
    assert query.startswith("Frage\n\nCode focus metadata:")
    assert len(query) < 50_000


def test_repository_fallback_reads_only_a_window_of_the_checked_out_file(tmp_path, monkeypatch):
    source = tmp_path / "PAY.cbl"
    source.write_text("".join(f"line {number}\n" for number in range(1, 101)))
    import services.agent_repo_tools as repo_tools

    monkeypatch.setattr(repo_tools, "get_repo_path", lambda repo_id, path: str(source))
    common = {
        "pinned_file": "PAY.cbl",
        "pinned_label": None,
        "pinned_context": None,
        "pinned_chunks": [],
        "repository_id": 3,
    }
    line = chat_service.build_pinned_context(pinned_line=50, **common)
    assert "Code snippet (lines 35-65)" in line and "66: line 66" not in line
    entity = chat_service.build_pinned_context(pinned_line=10, pinned_end_line=12, **common)
    assert "Lines 10-12 (focused object)" in entity
    whole = chat_service.build_pinned_context(pinned_line=None, **common)
    assert "File content:" in whole and "100: line 100" in whole
    focused = chat_service.build_pinned_context(
        pinned_line=None, **{**common, "pinned_context": "Objekt X"}
    )
    assert focused.startswith("The user has focused the following object")
