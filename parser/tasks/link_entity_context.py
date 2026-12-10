"""Kontext einer Code-Entität für den Link-Lauf: Pfad, Beziehungen und Code-Auszug.

Der Kontext wird eingebettet (Pass 1) und dem Modell zur Bewertung vorgelegt (Pass 3), siehe
`tasks/link_builder.py`.
"""

import os
import re

from sqlalchemy import or_

from codena_models.database import CodeEdge, CodeEntity, DocumentChunk

ENTITY_CONTEXT_MAX_CHARS = 4200
ENTITY_EXCERPT_MAX_CHARS = 2400
ENTITY_EXCERPT_MAX_LINES = 60
ENTITY_CONTEXT_EDGE_LIMIT = 8
# Felder und Variablen tragen selten eigene Dokumentation; ein Dokument, das nur das umgebende Programm
# nennt, belegt sie nicht (beobachtet: 3 von 5 Vorschlägen eines kleinen Modells waren solche Übergriffe).
_FIELD_LEVEL_TYPES = {
    "data_item",
    "field",
    "local_variable",
    "parameter",
    "record_component",
    "constant",
}


def _keywords_from_entity(entity: CodeEntity) -> list[str]:
    tokens = re.split(r"[-_]", entity.name)
    tokens += re.split(r"[-_]", os.path.splitext(os.path.basename(entity.file_path))[0])
    seen, result = set(), []
    for t in tokens:
        t = t.lower()
        if len(t) >= 3 and t not in seen:
            seen.add(t)
            result.append(t)
    return result


def _entity_breadcrumb(entity: CodeEntity, entities_by_id: dict[int, CodeEntity]) -> str:
    """Build a bounded parent path from the already-loaded project entities."""
    names: list[str] = []
    current = entity
    seen: set[int] = set()
    while current is not None and current.id not in seen and len(names) < 8:
        seen.add(current.id)
        if current.name:
            names.append(current.name)
        current = entities_by_id.get(current.parent_id) if current.parent_id else None
    names.reverse()
    if len(names) == 8 and current is not None:
        names.insert(0, "…")
    return " › ".join(names) or entity.qualified_name or entity.name or ""


def _entity_code_excerpt(
    entity: CodeEntity,
    project_id: int,
    db,
    chunks_by_file_window: dict[tuple[int, str, int], list[tuple[int | None, int | None, str]]],
) -> str:
    """Read a short, line-bounded excerpt from this repository's indexed source."""
    if not entity.source_id or not entity.file_path or not entity.start_line:
        return ""

    window_start = entity.start_line
    bucket_start = ((window_start - 1) // 100) * 100 + 1
    bucket_end = bucket_start + 99
    # Ein Feld endet an seiner Deklarationszeile; ein `COPY`/`REDEFINES` direkt darunter gehört dazu.
    trailing = 2 if entity.type in _FIELD_LEVEL_TYPES and entity.end_line else 0
    window_end = min(
        (entity.end_line + trailing)
        if entity.end_line
        else (window_start + ENTITY_EXCERPT_MAX_LINES - 1),
        window_start + ENTITY_EXCERPT_MAX_LINES - 1,
        bucket_end,
    )
    cache_key = (entity.source_id, entity.file_path, bucket_start)
    cached_chunks = chunks_by_file_window.get(cache_key)
    if cached_chunks is None:
        rows = (
            db.query(DocumentChunk)
            .filter(
                DocumentChunk.project_id == project_id,
                DocumentChunk.source_id == entity.source_id,
                DocumentChunk.file_path == entity.file_path,
                or_(DocumentChunk.start_line.is_(None), DocumentChunk.start_line <= bucket_end),
                or_(DocumentChunk.end_line.is_(None), DocumentChunk.end_line >= bucket_start),
            )
            .order_by(DocumentChunk.start_line.asc().nullslast())
            .limit(100)
            .all()
        )
        cached_chunks = [(chunk.start_line, chunk.end_line, chunk.content or "") for chunk in rows]
        chunks_by_file_window[cache_key] = cached_chunks
    if not cached_chunks:
        return ""

    source_lines: dict[int, str] = {}
    for chunk_start, chunk_end, chunk_content in cached_chunks:
        if chunk_start is None:
            continue
        lines = chunk_content.splitlines()
        effective_chunk_end = chunk_end or (chunk_start + len(lines) - 1)
        first = max(window_start, chunk_start)
        last = min(window_end, effective_chunk_end)
        for line_number in range(first, last + 1):
            offset = line_number - chunk_start
            if 0 <= offset < len(lines):
                source_lines.setdefault(line_number, lines[offset])

    if not source_lines:
        return cached_chunks[0][2][:ENTITY_EXCERPT_MAX_CHARS]

    excerpt = "\n".join(source_lines[line] for line in sorted(source_lines))
    return excerpt[:ENTITY_EXCERPT_MAX_CHARS]


def _build_relationship_index(
    project_id: int,
    db,
    entities_by_id: dict[int, CodeEntity],
    selected_entity_ids: set[int],
) -> dict[int, list[str]]:
    """Index a bounded set of direct edges in one scoped streaming query."""
    if not selected_entity_ids:
        return {}
    selected_entities = [entities_by_id[entity_id] for entity_id in selected_entity_ids]
    source_ids = {entity.source_id for entity in selected_entities if entity.source_id is not None}
    variant_keys = {entity.variant_key for entity in selected_entities}
    query = db.query(
        CodeEdge.id,
        CodeEdge.source_id,
        CodeEdge.variant_key,
        CodeEdge.src_entity_id,
        CodeEdge.dst_entity_id,
        CodeEdge.dst_name,
        CodeEdge.type,
        CodeEdge.resolution,
    ).filter(
        CodeEdge.project_id == project_id,
        CodeEdge.variant_key.in_(variant_keys),
        or_(
            CodeEdge.src_entity_id.in_(selected_entity_ids),
            CodeEdge.dst_entity_id.in_(selected_entity_ids),
        ),
    )
    source_scope = [CodeEdge.source_id.in_(source_ids)] if source_ids else []
    if any(entity.source_id is None for entity in selected_entities):
        source_scope.append(CodeEdge.source_id.is_(None))
    if source_scope:
        query = query.filter(or_(*source_scope))

    selected: dict[int, list[tuple[bool, str, int, str]]] = {}
    for (
        edge_id,
        source_id,
        variant_key,
        src_id,
        dst_id,
        dst_name,
        edge_type,
        resolution,
    ) in query.order_by(CodeEdge.id).yield_per(2000):
        src = entities_by_id.get(src_id)
        dst = entities_by_id.get(dst_id) if dst_id is not None else None
        if src is not None and (src.source_id != source_id or src.variant_key != variant_key):
            src = None
        if dst is not None and (dst.source_id != source_id or dst.variant_key != variant_key):
            dst = None

        for entity_id, target_entity, target_name, direction in (
            (src_id, dst, dst_name, "to"),
            (dst_id, src, None, "from"),
        ):
            entity = entities_by_id.get(entity_id) if entity_id is not None else None
            if (
                entity is None
                or entity.id not in selected_entity_ids
                or entity.source_id != source_id
                or entity.variant_key != variant_key
            ):
                continue
            target = (
                (target_entity.qualified_name or target_entity.name)
                if target_entity is not None
                else (target_name if direction == "to" else "unresolved target")
            )
            rendered = f"{direction} {edge_type} ({resolution}) {target}"
            entries = selected.setdefault(entity.id, [])
            entries.append((resolution != "resolved", edge_type, edge_id, rendered))
            entries.sort(key=lambda item: (item[0], item[1], item[2]))
            del entries[ENTITY_CONTEXT_EDGE_LIMIT:]

    return {entity_id: [row[3] for row in rows] for entity_id, rows in selected.items()}


def _build_entity_context(
    entity: CodeEntity,
    project_id: int,
    db,
    breadcrumb: str,
    relationships_by_entity: dict[int, list[str]],
    chunks_by_file_window: dict[tuple[int, str, int], list[tuple[int | None, int | None, str]]],
) -> str:
    """Combine bounded source, hierarchy, and direct-edge context for retrieval."""
    parts = [f"Entity: {entity.type}: {entity.name}"]
    if entity.qualified_name:
        parts.append(f"Qualified name: {entity.qualified_name}")
    if breadcrumb:
        parts.append(f"Breadcrumb: {breadcrumb}")
    parts.append(f"File: {entity.file_path}")
    if entity.start_line is not None:
        line_range = str(entity.start_line)
        if entity.end_line is not None and entity.end_line != entity.start_line:
            line_range += f"-{entity.end_line}"
        parts.append(f"Lines: {line_range}")

    metadata = entity.meta_json or {}
    useful_metadata = []
    for key in (
        "signature",
        "return_type",
        "field_type",
        "picture",
        "level",
        "sql_type",
        "language",
    ):
        value = metadata.get(key)
        if isinstance(value, (str, int, float)) and value:
            useful_metadata.append(f"{key}: {str(value)[:240]}")
    if useful_metadata:
        parts.append("Declaration: " + ", ".join(useful_metadata))

    relationships = relationships_by_entity.get(entity.id, [])
    if relationships:
        parts.append("Direct relationships: " + "; ".join(relationships))

    excerpt = _entity_code_excerpt(entity, project_id, db, chunks_by_file_window)
    if excerpt:
        parts.append("Indexed code excerpt:\n" + excerpt)

    return "\n".join(parts)[:ENTITY_CONTEXT_MAX_CHARS]
