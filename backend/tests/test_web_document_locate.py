"""Fundstelle in einer Webseite: Zitatzeile → Abschnittsüberschrift und Text (S4 der DRV-Auswertung)."""

import uuid

from codena_models.database import DocumentChunk, KnowledgeSource, Project, Team
from services.web_documents.locate import locate_line


def _source(db_session):
    team = Team(name=f"locate-{uuid.uuid4().hex[:8]}")
    db_session.add(team)
    db_session.flush()
    project = Project(name="locate", team_id=team.id)
    db_session.add(project)
    db_session.flush()
    source = KnowledgeSource(
        name="wiki", type="Confluence", url="https://wiki", project_id=project.id, team_id=team.id
    )
    db_session.add(source)
    db_session.flush()
    return project, source


def _chunk(db_session, project, source, key, start, content, **meta):
    db_session.add(
        DocumentChunk(
            project_id=project.id,
            source_id=source.id,
            file_path=key,
            content=content,
            start_line=start,
            end_line=start + content.count("\n"),
            metadata_json=meta,
        )
    )
    db_session.flush()


def test_line_maps_to_heading_and_line_text(db_session):
    project, source = _source(db_session)
    _chunk(
        db_session,
        project,
        source,
        "ENG/1",
        1,
        "Einleitung\nAllgemeiner Text zur Seite",
        section=None,
    )
    _chunk(
        db_session,
        project,
        source,
        "ENG/1",
        3,
        "Warnung 235008\nDie Warnung erscheint bei fehlender Versicherungsnummer | Spalte 2",
        section="Warnung 235008",
    )

    found = locate_line(db_session, source.id, "ENG/1", 4)

    assert found == {
        "section": "Warnung 235008",
        "excerpt": "Die Warnung erscheint bei fehlender Versicherungsnummer",
    }


def test_line_before_first_heading_gives_text_only_and_unknown_line_nothing(db_session):
    project, source = _source(db_session)
    _chunk(
        db_session, project, source, "ENG/2", 1, "Kurz\nText vor jeder Überschrift auf der Seite"
    )

    assert locate_line(db_session, source.id, "ENG/2", 2) == {
        "excerpt": "Text vor jeder Überschrift auf der Seite"
    }
    assert locate_line(db_session, source.id, "ENG/2", 1) == {}
    assert locate_line(db_session, source.id, "ENG/2", 99) == {}
    assert locate_line(db_session, source.id, "ENG/2", None) == {}
