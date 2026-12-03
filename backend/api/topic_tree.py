"""Themen lesen für alle Projektmitglieder: Auswahl im Chat-Filter und Klassifizierung in der Webansicht.

    GET /topic-tree?project_id=…                       — Themen des Projekts und globale, mit Pfad und Eltern
    GET /topic-tree/for-document?source_id=…&file_path=… — Themen einer Seite (direkt, Unterseite, über die Quelle)

Pflegen (anlegen, schachteln, Mitglieder) bleibt Admins vorbehalten (api/topics.py).
"""

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from codena_models.database import KnowledgeSource, User
from core.auth_dependency import get_current_user
from core.db_setup import get_db
from core.projects import assert_project_visible
from services.source_access import source_visible
from services.topic_scope import document_topics, topic_path, visible_topics

router = APIRouter(prefix="/topic-tree", tags=["topics"])


def _entry(by_id, topic) -> dict:
    return {
        "id": topic.id,
        "name": topic.name,
        "color": topic.color,
        "parent_id": topic.parent_id if topic.parent_id in by_id else None,
        "project_id": topic.project_id,
        "path": topic_path(by_id, topic.id),
    }


@router.get("")
def topic_tree(
    project_id: Optional[int] = Query(None, ge=1),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    if project_id is not None:
        assert_project_visible(project_id, user, db)
    topics = visible_topics(db, project_id)
    by_id = {t.id: t for t in topics}
    return sorted((_entry(by_id, t) for t in topics), key=lambda item: item["path"].lower())


@router.get("/for-document")
def topics_for_document(
    source_id: int,
    file_path: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Themen einer Seite: direkt zugeordnet, als Unterseite einer zugeordneten Seite oder über ihre Quelle."""
    source = db.get(KnowledgeSource, source_id)
    if source is None or not source_visible(db, user, source_id):
        raise HTTPException(status_code=404, detail="Wissensquelle nicht gefunden")
    return document_topics(db, source.project_id, source_id, file_path.split("#", 1)[0])
