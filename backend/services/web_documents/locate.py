"""Stelle innerhalb eines Web-Eintrags: welche Überschrift und welcher Text zu einer Indexzeile gehören.

Zitate und Verknüpfungen tragen die Zeile des Index-Abschnitts. Die Live-Seite kennt keine Zeilen, nur ihre
Überschriften und ihren Text; daran springt die Webansicht. So braucht es weder Anker-IDs aus der Quelle noch
einen neuen Sync.
"""

from __future__ import annotations

from sqlalchemy import or_
from sqlalchemy.orm import Session

from codena_models.database import DocumentChunk

_EXCERPT_CHARS = 200


def locate_line(db: Session, source_id: int, key: str, line: int | None) -> dict:
    """``section`` (Überschrift des Abschnitts) und ``excerpt`` (Text der Zeile) zu einer Indexzeile."""
    if not line or line < 1:
        return {}
    row = (
        db.query(DocumentChunk.start_line, DocumentChunk.content, DocumentChunk.metadata_json)
        .filter(
            DocumentChunk.source_id == source_id,
            or_(
                DocumentChunk.file_path == key,
                DocumentChunk.file_path.startswith(f"{key}#", autoescape=True),
            ),
            DocumentChunk.start_line <= line,
            DocumentChunk.end_line >= line,
        )
        .order_by(DocumentChunk.start_line.desc(), DocumentChunk.id)
        .first()
    )
    if row is None:
        return {}
    start_line, content, meta = row
    found: dict = {}
    section = (meta or {}).get("section")
    if isinstance(section, str) and section.strip():
        found["section"] = section.strip()
    lines = (content or "").splitlines()
    offset = line - (start_line or line)
    if 0 <= offset < len(lines):
        # Tabellenzeilen stehen im Index mit " | " zwischen den Zellen; die Seite zeigt Zellen einzeln.
        text = " ".join(lines[offset].split("|")[0].split())
        if len(text) >= 12:
            found["excerpt"] = text[:_EXCERPT_CHARS]
    return found
