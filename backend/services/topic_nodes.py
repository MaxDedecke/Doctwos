"""Themen-Mitglieder anlegen: Dokumente stabil über Quelle und Index-Schlüssel, Unterthemen ohne Zyklen."""

from __future__ import annotations

from typing import Optional

from fastapi import HTTPException
from sqlalchemy.orm import Session

from codena_models.database import DocumentChunk, Topic, TopicNode


def document_meta(db: Session, node_id: int, meta: Optional[dict]) -> tuple[int, dict]:
    """Abschnitt und stabile Seitenangaben eines Dokument-Mitglieds.

    Gewählt wird über einen Abschnitt (``node_id``) oder direkt über ``source_id``/``file_path`` (Webansicht).
    Gespeichert wird der Seitenschlüssel ohne Abschnittsendung, damit die Zuordnung jeden Sync übersteht.
    """
    meta = dict(meta or {})
    chunk = db.get(DocumentChunk, node_id) if node_id else None
    if chunk is None and meta.get("source_id") and meta.get("file_path"):
        chunk = (
            db.query(DocumentChunk)
            .filter(
                DocumentChunk.source_id == int(meta["source_id"]),
                DocumentChunk.file_path == str(meta["file_path"]),
            )
            .order_by(DocumentChunk.start_line, DocumentChunk.id)
            .first()
        )
    if chunk is None or chunk.source_id is None:
        raise HTTPException(status_code=404, detail="Dokument nicht im Index")
    chunk_meta = chunk.metadata_json or {}
    meta.update(
        source_id=chunk.source_id,
        file_path=(chunk.file_path or "").split("#", 1)[0],
        title=chunk_meta.get("title") or meta.get("title"),
        include_children=bool(meta.get("include_children")),
    )
    return chunk.id, meta


def existing_member(db: Session, topic_id: int, node_type: str, node_id: int, meta: dict):
    query = db.query(TopicNode).filter(
        TopicNode.topic_id == topic_id, TopicNode.node_type == node_type
    )
    if node_type != "document":
        return query.filter(TopicNode.node_id == node_id).first()
    return next(
        (
            node
            for node in query.all()
            if (node.node_meta or {}).get("source_id") == meta["source_id"]
            and (node.node_meta or {}).get("file_path") == meta["file_path"]
        ),
        None,
    )


def check_parent(db: Session, topic: Optional[Topic], parent_id: Optional[int], project_id) -> None:
    """Übergeordnetes Thema: gleiches Projekt oder global, kein Zyklus."""
    if parent_id is None:
        return
    parent = db.get(Topic, parent_id)
    if parent is None:
        raise HTTPException(status_code=404, detail="Übergeordnetes Thema nicht gefunden")
    if parent.project_id not in (None, project_id):
        raise HTTPException(
            status_code=422, detail="Das übergeordnete Thema gehört zu einem anderen Projekt"
        )
    seen: set[int] = set()
    current: Optional[Topic] = parent
    while current is not None and current.id not in seen:
        if topic is not None and current.id == topic.id:
            raise HTTPException(
                status_code=422, detail="Ein Thema kann nicht unter sich selbst liegen"
            )
        seen.add(current.id)
        current = db.get(Topic, current.parent_id) if current.parent_id else None
