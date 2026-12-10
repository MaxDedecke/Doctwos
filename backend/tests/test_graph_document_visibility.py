"""Sichtbarkeit der Dokument-Nachbarschaft (GET /graph/neighborhood?node_id=doc:…) für Nicht-Admins.

Gleichnamige Dokumente können in mehreren Projekten liegen. Der Nutzer darf nur das eigene sehen, und
weder dokumentierte noch manuelle Kanten dürfen Code aus einem Projekt zeigen, das er nicht sieht.
"""

import uuid

import pytest

from codena_models.database import (
    CodeEntity,
    DocumentChunk,
    EntityDocLink,
    KnowledgeLink,
    KnowledgeSource,
    Project,
    ProjectMembership,
    Team,
    User,
)
from tests.conftest import TEST_MEMBER_USERNAME


def _project_with_doc(db, team_id, title, member_id=None, entity_name="PROG"):
    project = Project(
        name=f"vis-{uuid.uuid4().hex[:8]}", team_id=team_id, expose_code_analysis_globally=True
    )
    db.add(project)
    db.flush()
    if member_id is not None:
        db.add(ProjectMembership(project_id=project.id, user_id=member_id, role="member"))
    source = KnowledgeSource(
        name=f"src-{project.id}",
        type="Git",
        url="https://example.test/x.git",
        branch="main",
        project_id=project.id,
        team_id=team_id,
    )
    db.add(source)
    db.flush()
    entity = CodeEntity(
        project_id=project.id,
        source_id=source.id,
        file_path=f"{entity_name}.CBL",
        name=entity_name,
        qualified_name=entity_name,
        type="program",
        start_line=1,
        end_line=10,
    )
    chunk = DocumentChunk(
        project_id=project.id,
        source_id=source.id,
        file_path=title,
        content="Doku",
        start_line=1,
        end_line=5,
        metadata_json={"title": title, "source_type": "local_document"},
    )
    db.add_all([entity, chunk])
    db.flush()
    db.add(
        EntityDocLink(
            project_id=project.id,
            entity_id=entity.id,
            chunk_id=chunk.id,
            doc_title=title,
            source_type="local_document",
            score=0.9,
            link_type="documented",
            status="approved",
        )
    )
    db.commit()
    return project, entity


@pytest.fixture
def two_teams(member_client, db_session):
    member = db_session.query(User).filter(User.username == TEST_MEMBER_USERNAME).one()
    own_team = db_session.query(Team).filter(Team.name == "Default Team").one()
    foreign_team = Team(name=f"Fremdteam {uuid.uuid4().hex[:8]}")
    db_session.add(foreign_team)
    db_session.commit()
    created_projects: list[int] = []
    yield member, own_team, foreign_team, created_projects
    db_session.rollback()
    for pid in created_projects:
        db_session.query(KnowledgeLink).filter(
            (
                KnowledgeLink.source_a_entity_id.in_(
                    db_session.query(CodeEntity.id).filter(CodeEntity.project_id == pid)
                )
            )
            | (
                KnowledgeLink.source_b_entity_id.in_(
                    db_session.query(CodeEntity.id).filter(CodeEntity.project_id == pid)
                )
            )
        ).delete(synchronize_session=False)
        db_session.query(EntityDocLink).filter(EntityDocLink.project_id == pid).delete()
        db_session.query(DocumentChunk).filter(DocumentChunk.project_id == pid).delete()
        db_session.query(CodeEntity).filter(CodeEntity.project_id == pid).delete()
        db_session.query(KnowledgeSource).filter(KnowledgeSource.project_id == pid).delete()
        db_session.query(ProjectMembership).filter(ProjectMembership.project_id == pid).delete()
        db_session.query(Project).filter(Project.id == pid).delete()
    db_session.query(Team).filter(Team.id == foreign_team.id).delete()
    db_session.commit()


def test_member_sees_document_of_own_project_even_if_project_id_is_no_team_id(
    member_client, db_session, two_teams
):
    """Früher wurde die Projekt-ID als Team-ID geprüft: gab es kein sichtbares Team mit dieser ID,
    bekam ein berechtigter Nutzer 404 für ein Dokument seines eigenen Projekts."""
    member, own_team, _, created = two_teams
    project, entity = _project_with_doc(db_session, own_team.id, "Handbuch.md", member.id)
    created.append(project.id)
    assert project.id != own_team.id

    res = member_client.get(f"/graph/neighborhood?node_id=doc:Handbuch.md&project_id={project.id}")

    assert res.status_code == 200, res.text
    assert any(edge["relation_type"] == "documented" for edge in res.json()["edges"])


def test_same_named_document_of_foreign_team_stays_hidden(member_client, db_session, two_teams):
    member, own_team, foreign_team, created = two_teams
    own, own_entity = _project_with_doc(db_session, own_team.id, "Gemeinsam.md", member.id, "EIGEN")
    foreign, foreign_entity = _project_with_doc(
        db_session, foreign_team.id, "Gemeinsam.md", entity_name="FREMD"
    )
    created.extend([own.id, foreign.id])

    res = member_client.get("/graph/neighborhood?node_id=doc:Gemeinsam.md")

    assert res.status_code == 200, res.text
    text = res.text
    assert "EIGEN.CBL" in text
    assert "FREMD.CBL" not in text


def test_document_only_in_foreign_team_looks_like_a_missing_one(
    member_client, db_session, two_teams
):
    """Kein Fehlercode, der die Existenz verriete: wie ein unbekannter Titel, ohne Kanten und Code."""
    _, _, foreign_team, created = two_teams
    foreign, _ = _project_with_doc(db_session, foreign_team.id, "Geheim.md", entity_name="FREMD")
    created.append(foreign.id)

    res = member_client.get("/graph/neighborhood?node_id=doc:Geheim.md")
    missing = member_client.get("/graph/neighborhood?node_id=doc:GibtEsNicht.md")

    assert res.status_code == missing.status_code == 200
    assert res.json()["edges"] == []
    assert "FREMD.CBL" not in res.text


def test_document_of_invisible_project_in_own_team_is_refused(member_client, db_session, two_teams):
    """Teammitglied, aber kein Projektmitglied: das angefragte Projekt wird wie überall abgewiesen."""
    _, own_team, _, created = two_teams
    project, _ = _project_with_doc(db_session, own_team.id, "Intern.md", entity_name="INTERN")
    created.append(project.id)

    res = member_client.get(f"/graph/neighborhood?node_id=doc:Intern.md&project_id={project.id}")

    assert res.status_code in (403, 404)
    assert "INTERN.CBL" not in res.text


def test_manual_link_to_foreign_code_is_not_shown(member_client, db_session, two_teams):
    member, own_team, foreign_team, created = two_teams
    own, _ = _project_with_doc(db_session, own_team.id, "Notiz.md", member.id, "EIGEN")
    foreign, foreign_entity = _project_with_doc(
        db_session, foreign_team.id, "Anderes.md", entity_name="FREMD"
    )
    created.extend([own.id, foreign.id])
    db_session.add(
        KnowledgeLink(
            source_a_type="document",
            source_a_title="Notiz.md",
            source_b_type="entity",
            source_b_entity_id=foreign_entity.id,
            source_b_title="FREMD",
            link_type="related",
            status="approved",
        )
    )
    db_session.commit()

    res = member_client.get(f"/graph/neighborhood?node_id=doc:Notiz.md&project_id={own.id}")

    assert res.status_code == 200, res.text
    assert "FREMD.CBL" not in res.text
    assert not [e for e in res.json()["edges"] if e["id"].startswith("kl:")]
