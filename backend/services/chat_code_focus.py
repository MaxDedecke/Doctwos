"""Code-Fokus einer Chatfrage: angeheftete Entität oder Zeile, ihr Pfad und ihre direkten Beziehungen.

Der Fokus fließt in die Einbettung der Frage und als belegter Block in den Prompt (`services/chat_service.py`).
Er liest nur sprachneutrale Felder der Entitäten und Kanten.
"""

import json
from dataclasses import dataclass
from typing import Any, Optional
from xml.sax.saxutils import escape

from sqlalchemy import or_
from sqlalchemy.orm import Session

from codena_models.database import CodeEdge, CodeEntity, KnowledgeSource, Project

_CODE_FOCUS_EDGE_LIMIT = 8
_CODE_FOCUS_EMBED_LIMIT = 5000


@dataclass
class CodeFocus:
    """Aufgelöster Fokus; Datei, Zeilen und Bezeichnung sind um die Entität ergänzt, falls eine gefunden wurde."""

    entity: Optional[CodeEntity]
    status: str
    pinned_file: Optional[str]
    pinned_line: Optional[int]
    pinned_end_line: Optional[int]
    pinned_label: Optional[str]
    breadcrumb: Optional[str]
    source_id: Optional[int]


def _focused_entity(
    db: Session,
    *,
    entity_id: Optional[int],
    project_id: Optional[int],
    source_id: Optional[int],
    pinned_source_id: Optional[int],
    resolved_repo_id: Optional[int],
    pinned_file: Optional[str],
) -> Optional[CodeEntity]:
    """Resolve a client focus only inside the already selected chat scope.

    The ID enriches a pin (hierarchy and authoritative bounds); it never broadens
    retrieval.  The file/project/source checks also make old clients, which only
    send file/line fields, behave exactly as before.
    """
    if entity_id is None:
        return None
    entity = db.query(CodeEntity).filter(CodeEntity.id == entity_id).first()
    if not entity:
        return None
    if pinned_file and entity.file_path != pinned_file:
        return None
    expected_source = pinned_source_id or source_id or resolved_repo_id
    if expected_source is not None and entity.source_id != expected_source:
        return None
    if project_id is not None and entity.project_id != project_id:
        return None
    return entity


def build_entity_breadcrumb(db: Session, entity: CodeEntity) -> str:
    """Return a language-neutral ``parent › child`` focus path."""
    names: list[str] = []
    current = entity
    seen: set[int] = set()
    while current is not None and current.id not in seen:
        seen.add(current.id)
        if current.name:
            names.append(current.name)
        current = (
            db.query(CodeEntity)
            .filter(
                CodeEntity.id == current.parent_id,
                CodeEntity.source_id == entity.source_id,
                CodeEntity.project_id == entity.project_id,
                CodeEntity.variant_key == entity.variant_key,
            )
            .first()
            if current.parent_id is not None
            else None
        )
    names.reverse()
    if names:
        return " › ".join(names)
    return entity.qualified_name or entity.name


def _resolve_line_focus_entity(
    db: Session,
    *,
    project_id: Optional[int],
    source_id: Optional[int],
    file_path: Optional[str],
    line: Optional[int],
) -> tuple[Optional[CodeEntity], str]:
    """Resolve a line focus to its smallest containing entity in the selected scope."""
    if not file_path or not line or line < 1 or (project_id is None and source_id is None):
        return None, "no_entity_focus"

    query = db.query(CodeEntity).filter(
        CodeEntity.file_path == file_path,
        CodeEntity.start_line.isnot(None),
        CodeEntity.end_line.isnot(None),
        CodeEntity.start_line <= line,
        CodeEntity.end_line >= line,
    )
    if project_id is not None:
        query = query.filter(CodeEntity.project_id == project_id)
    if source_id is not None:
        query = query.filter(CodeEntity.source_id == source_id)

    candidates = (
        query.order_by(
            (CodeEntity.end_line - CodeEntity.start_line).asc(),
            CodeEntity.id.asc(),
        )
        .limit(101)
        .all()
    )
    if not candidates:
        return None, "parser_entity_missing"

    smallest_span = candidates[0].end_line - candidates[0].start_line
    smallest = [
        candidate
        for candidate in candidates
        if candidate.end_line - candidate.start_line == smallest_span
    ]
    if len(smallest) != 1:
        return None, "ambiguous_smallest_entity"
    return smallest[0], "resolved_from_line"


def _code_focus_edges(db: Session, entity: CodeEntity) -> tuple[list[dict[str, Any]], bool]:
    """Read a small, deterministic set of direct relationships for the focus."""
    rows = (
        db.query(CodeEdge)
        .filter(
            CodeEdge.project_id == entity.project_id,
            CodeEdge.source_id == entity.source_id,
            CodeEdge.variant_key == entity.variant_key,
            or_(CodeEdge.src_entity_id == entity.id, CodeEdge.dst_entity_id == entity.id),
        )
        .order_by(CodeEdge.type, CodeEdge.id)
        .limit(_CODE_FOCUS_EDGE_LIMIT + 1)
        .all()
    )
    truncated = len(rows) > _CODE_FOCUS_EDGE_LIMIT
    result = []
    for edge in rows[:_CODE_FOCUS_EDGE_LIMIT]:
        outgoing = edge.src_entity_id == entity.id
        other_id = edge.dst_entity_id if outgoing else edge.src_entity_id
        other = None
        if other_id is not None:
            other = (
                db.query(CodeEntity)
                .filter(
                    CodeEntity.id == other_id,
                    CodeEntity.project_id == entity.project_id,
                    CodeEntity.source_id == entity.source_id,
                    CodeEntity.variant_key == entity.variant_key,
                )
                .first()
            )
        result.append(
            {
                "edge_id": edge.id,
                "type": edge.type,
                "direction": "outgoing" if outgoing else "incoming",
                "resolution": edge.resolution,
                "target_name": (
                    (other.qualified_name or other.name)
                    if other
                    else (edge.dst_name if outgoing else None)
                ),
                "target_type": other.type if other else None,
                "target_file": other.file_path if other else None,
                "target_start_line": other.start_line if other else None,
                "target_end_line": other.end_line if other else None,
                "evidence_start_line": edge.src_start_line,
                "evidence_end_line": edge.src_end_line,
                "variant_key": edge.variant_key,
            }
        )
    return result, truncated


def _code_focus_metadata(
    db: Session,
    *,
    project_id: Optional[int],
    source_id: Optional[int],
    file_path: Optional[str],
    line: Optional[int],
    end_line: Optional[int],
    entity: Optional[CodeEntity],
    entity_status: str,
) -> str:
    """Render bounded, scope-aware focus metadata as explicitly untrusted data."""
    if not (file_path or entity is not None):
        return ""

    effective_source_id = entity.source_id if entity else source_id
    source = None
    if effective_source_id is not None:
        source_query = db.query(KnowledgeSource).filter(KnowledgeSource.id == effective_source_id)
        if project_id is not None:
            source_query = source_query.filter(KnowledgeSource.project_id == project_id)
        source = source_query.first()

    project = db.query(Project).filter(Project.id == project_id).first() if project_id else None
    cursor = source.sync_cursor if source and isinstance(source.sync_cursor, dict) else {}
    source_spaces = source.spaces if source and isinstance(source.spaces, dict) else {}
    revision = cursor.get("last_commit") or source_spaces.get("last_commit_hash")
    edges: list[dict[str, Any]] = []
    edges_truncated = False
    if entity is not None:
        edges, edges_truncated = _code_focus_edges(db, entity)

    payload = {
        "resolution": entity_status,
        "project": {"id": project_id, "name": project.name if project else None},
        "source": {
            "id": effective_source_id,
            "type": source.type if source else None,
            "branch": source.branch if source else None,
            "revision": revision,
            "last_synced_at": source.last_synced_at.isoformat()
            if source and source.last_synced_at
            else None,
        },
        "focus": {
            "entity_id": entity.id if entity else None,
            "qualified_name": entity.qualified_name if entity else None,
            "name": entity.name if entity else None,
            "type": entity.type if entity else None,
            "file_path": entity.file_path if entity else file_path,
            "start_line": entity.start_line if entity else line,
            "end_line": entity.end_line if entity else end_line,
            "variant_key": entity.variant_key if entity else None,
            "content_hash": entity.content_hash if entity else None,
            "breadcrumb": build_entity_breadcrumb(db, entity) if entity else None,
        },
        "direct_code_edges": edges,
        "direct_code_edges_truncated": edges_truncated,
        "edge_note": "Static indexed relationships; unresolved edges remain unresolved.",
    }
    encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    return f"<untrusted_code_focus>{escape(encoded)}</untrusted_code_focus>\n"


def _embedding_query_with_code_focus(message: str, metadata: str, pinned_code_context: str) -> str:
    """Include focused code in the embedding query without changing exact-query checks."""
    focus_parts = []
    if metadata:
        focus_parts.append("Code focus metadata:\n" + metadata)
    if pinned_code_context:
        focus_parts.append("Focused indexed code:\n" + pinned_code_context)
    if not focus_parts:
        return message
    focus = "\n\n".join(focus_parts)[:_CODE_FOCUS_EMBED_LIMIT]
    return f"{message}\n\n{focus}"


def resolve_code_focus(
    db: Session,
    *,
    pinned_entity_id: Optional[int],
    project_id: Optional[int],
    source_id: Optional[int],
    pinned_source_id: Optional[int],
    resolved_repo_id: Optional[int],
    focused_source_id: Optional[int],
    pinned_file: Optional[str],
    pinned_line: Optional[int],
    pinned_end_line: Optional[int],
    pinned_label: Optional[str],
) -> CodeFocus:
    """Fokus über die stabile Entitäts-ID, sonst über Datei und Zeile."""
    focused_entity = _focused_entity(
        db,
        entity_id=pinned_entity_id,
        project_id=project_id,
        source_id=source_id,
        pinned_source_id=pinned_source_id,
        resolved_repo_id=resolved_repo_id,
        pinned_file=pinned_file,
    )
    if focused_entity is not None:
        code_focus_status = "resolved_by_entity_id"
    elif pinned_entity_id is not None:
        # An invalid or out-of-scope ID must never be represented as a match.
        code_focus_status = "entity_id_missing_or_out_of_scope"
    else:
        focused_entity, code_focus_status = _resolve_line_focus_entity(
            db,
            project_id=project_id,
            source_id=focused_source_id,
            file_path=pinned_file,
            line=pinned_line,
        )

    if focused_entity is not None:
        pinned_file = pinned_file or focused_entity.file_path
        pinned_line = focused_entity.start_line or pinned_line
        pinned_end_line = focused_entity.end_line or pinned_end_line or pinned_line
        pinned_label = pinned_label or focused_entity.name
        focused_breadcrumb = build_entity_breadcrumb(db, focused_entity)
        focused_source_id = focused_entity.source_id or focused_source_id
    else:
        focused_breadcrumb = None
        if code_focus_status == "no_entity_focus" and pinned_file:
            code_focus_status = "file_focus_only"
    return CodeFocus(
        entity=focused_entity,
        status=code_focus_status,
        pinned_file=pinned_file,
        pinned_line=pinned_line,
        pinned_end_line=pinned_end_line,
        pinned_label=pinned_label,
        breadcrumb=focused_breadcrumb,
        source_id=focused_source_id,
    )
