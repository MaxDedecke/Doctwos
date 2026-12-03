"""Bestätigte Dokument-zu-Dokument-Verknüpfungen einer Seite (DRV-Abgleich Dok. 2 S. 3).

Fachanwender kommen ohne Code von einer Seite zur nächsten (Gesetz ↔ Gremium, Verfahren ↔ Technik): Die Webansicht
listet die bestätigten Verknüpfungen aus dem Link-Manager, deren eine Seite ein Abschnitt dieser Seite ist und deren
andere ein Dokument einer sichtbaren Quelle. Geöffnet wird über den Index-Schlüssel, daher für jeden Quelltyp.
"""

from __future__ import annotations

from sqlalchemy import or_
from sqlalchemy.orm import Session

from codena_models.database import DocumentChunk, KnowledgeLink, User
from services.source_access import source_visible
from services.web_documents.base import Related

MAX_LINKED = 50
RELATION = "linked"


def _page_chunk_ids(db: Session, source_id: int, key: str) -> list[int]:
    path = DocumentChunk.file_path
    return [
        row[0]
        for row in db.query(DocumentChunk.id)
        .filter(
            DocumentChunk.source_id == source_id,
            or_(path == key, path.startswith(f"{key}#", autoescape=True)),
        )
        .limit(2000)
    ]


def linked_documents(db: Session, user: User, source_id: int, key: str) -> list[Related]:
    own = _page_chunk_ids(db, source_id, key)
    if not own:
        return []
    links = (
        db.query(KnowledgeLink)
        .filter(
            KnowledgeLink.status == "approved",
            KnowledgeLink.source_a_type == "document",
            KnowledgeLink.source_b_type == "document",
            or_(KnowledgeLink.source_a_chunk_id.in_(own), KnowledgeLink.source_b_chunk_id.in_(own)),
        )
        .order_by(KnowledgeLink.id)
        .limit(MAX_LINKED * 4)
        .all()
    )
    own_set = set(own)
    other_ids = [
        link.source_b_chunk_id if link.source_a_chunk_id in own_set else link.source_a_chunk_id
        for link in links
    ]
    chunks = {
        chunk.id: chunk
        for chunk in db.query(DocumentChunk).filter(
            DocumentChunk.id.in_([i for i in other_ids if i])
        )
    }
    visible: dict[int, bool] = {}
    found: dict[tuple[int, str], Related] = {}
    for other_id in other_ids:
        chunk = chunks.get(other_id)
        if chunk is None or chunk.source_id is None:
            continue
        other_key = (chunk.file_path or "").split("#", 1)[0]
        if not other_key or (chunk.source_id, other_key) in found:
            continue
        if (chunk.source_id, other_key) == (source_id, key):
            continue
        if chunk.source_id not in visible:
            visible[chunk.source_id] = source_visible(db, user, chunk.source_id)
        if not visible[chunk.source_id]:
            continue
        meta = chunk.metadata_json or {}
        title = meta.get("page_title") or meta.get("title") or other_key
        found[(chunk.source_id, other_key)] = Related(
            relation=RELATION, title=str(title), url=other_key, source_id=chunk.source_id
        )
        if len(found) >= MAX_LINKED:
            break
    return list(found.values())
