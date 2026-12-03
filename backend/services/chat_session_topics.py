"""Anfragen (Chat-Sitzungen) in Themen bündeln und als erledigt markieren (DRV-Abgleich M2, A3, S. 8)."""

from __future__ import annotations

from typing import Optional

from sqlalchemy.orm import Session, object_session

from codena_models.database import ChatSession, Topic
from services.chat_errors import ChatInvalid
from services.topic_scope import visible_topics, with_descendants

# Kennzeichnet „Thema nicht ändern“; None löst die Zuordnung.
KEEP = object()


def checked_session_topic(db: Session, session: ChatSession, topic_id: Optional[int]):
    """Ein Thema des Sitzungsprojekts oder ein globales; sonst Fehler."""
    if topic_id is None:
        return None
    topic = db.get(Topic, topic_id)
    if topic is None or topic.project_id not in (None, session.project_id):
        raise ChatInvalid("Thema gehört nicht zum Projekt dieser Anfrage")
    return topic.id


def session_topic_ids(db: Session, project_id: Optional[int], topic_id: int) -> set[int]:
    """Das Thema und seine Unterthemen, damit ein Paket auch die Anfragen der Unterpakete zeigt."""
    return with_descendants(visible_topics(db, project_id), [topic_id]) or {topic_id}


def session_topic_fields(session: ChatSession) -> dict:
    topic = _topic(session)
    return {
        "topic_id": session.topic_id,
        "topic": {"id": topic.id, "name": topic.name, "color": topic.color} if topic else None,
        "status": session.status or "open",
    }


def _topic(session: ChatSession) -> Optional[Topic]:
    if session.topic_id is None:
        return None
    db = object_session(session)
    return db.get(Topic, session.topic_id) if db is not None else None
