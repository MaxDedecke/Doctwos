"""Chunk-Suche einer Chatfrage je Bereich: gewählte Quelle, Projekt oder alles Sichtbare.

Jeder Bereich sucht hybrid (Vektor und Text), erweitert Treffer über den Code-Graphen und lässt nur sichtbare
Nachbarn durch. Rechte gelten hier, bevor der Prompt gebaut wird (`services/chat_service.py`).
"""

import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Optional

from sqlalchemy import or_
from sqlalchemy.orm import Session

import core.config as cfg
from codena_models.database import DocumentChunk, KnowledgeSource, Project, User
from core.projects import (
    build_document_chunk_code_gate,
    get_globally_exposed_project_ids,
    get_visible_project_ids,
    is_document_chunk_code_visible_in_context,
)
from services import document_filters
from services.chat_context_formatting import _format_chunk_context
from services.graph_retrieval import expand_chunks_with_graph

_PAGE_QUERY_RE = re.compile(r"(?:seite|page|s\.)\s*(\d+)", re.IGNORECASE)
_SECTION_NUMBER_RE = re.compile(r"\b\d{1,3}(?:\.\d{1,3}){1,4}\b")
_SECTION_MATCH_SCAN_LIMIT = 3000


def hybrid_chunk_search(
    base_query, query_embedding: list, query_text: str, limit: int
) -> list[DocumentChunk]:
    """Search exact page/section references before topping up with vector results."""
    base_query = base_query.filter(DocumentChunk.embedding_dimension == len(query_embedding))
    picked: list[DocumentChunk] = []
    picked_ids = set()

    def add_all(rows):
        for row in rows:
            if row.id not in picked_ids:
                picked_ids.add(row.id)
                picked.append(row)

    page_match = _PAGE_QUERY_RE.search(query_text)
    if page_match:
        page_no = int(page_match.group(1))
        add_all(
            base_query.filter(DocumentChunk.metadata_json["page"].as_integer() == page_no)
            .limit(limit)
            .all()
        )

    if len(picked) < limit:
        section_match = _SECTION_NUMBER_RE.search(query_text)
        if section_match:
            needle = section_match.group(0)
            candidates = base_query.limit(_SECTION_MATCH_SCAN_LIMIT).all()
            matches = [chunk for chunk in candidates if needle in (chunk.content or "")]
            add_all(matches[: limit - len(picked)])

    if len(picked) < limit:
        add_all(
            base_query.order_by(DocumentChunk.embedding.cosine_distance(query_embedding))
            .limit(limit - len(picked))
            .all()
        )
    return picked


def embedding_model_filter(model: str):
    """Match vectors from one semantic space; NULL is legacy default data."""
    if model == cfg.OLLAMA_EMBED_MODEL:
        return or_(DocumentChunk.embedding_model == model, DocumentChunk.embedding_model.is_(None))
    return DocumentChunk.embedding_model == model


def gate_graph_neighbors(
    db: Session, chunks: list[DocumentChunk], requesting_project_id: Optional[int]
) -> list[DocumentChunk]:
    """Apply the project code-visibility gate after graph expansion."""
    return [
        chunk
        for chunk in chunks
        if is_document_chunk_code_visible_in_context(chunk, requesting_project_id, db)
    ]


@dataclass
class ScopeSearch:
    """Gemeinsame Eingaben der Bereichssuchen einer Chatfrage."""

    db: Session
    model_filter: Any
    in_file_scope: Callable
    keep_file_scope: Callable
    query_embedding: Any
    query_text: str


def search_source(
    search: ScopeSearch,
    source_id: int,
    project_id: Optional[int],
    source_filters: Optional[dict],
) -> tuple[list[DocumentChunk], str]:
    """Eine gewählte Quelle; ihr vom Nutzer gesetzter Filter (z. B. nur offene Tickets) gilt schon in der Suche."""
    db = search.db
    base_query = search.in_file_scope(
        db.query(DocumentChunk).filter(DocumentChunk.source_id == source_id, search.model_filter)
    )
    focused = db.get(KnowledgeSource, source_id)
    filters = document_filters.active_filters(focused, source_filters)
    clause = document_filters.filter_clause(focused.type, filters) if filters else None
    if clause is not None:
        base_query = base_query.filter(clause)
    results = hybrid_chunk_search(base_query, search.query_embedding, search.query_text, 4)
    results = search.keep_file_scope(
        gate_graph_neighbors(db, expand_chunks_with_graph(db, results), project_id)
    )
    if filters:
        results = [
            row
            for row in results
            if row.source_id != source_id
            or document_filters.chunk_matches(row, focused.type, filters)
        ]
    context = "\n\n".join(_format_chunk_context(row, "File") for row in results)
    if filters:
        context = document_filters.prompt_note(focused.name, filters, len(results)) + context
    return results, context


def _search_expanded(search: ScopeSearch, query, limit: int, project_id: Optional[int]) -> list:
    results = hybrid_chunk_search(query, search.query_embedding, search.query_text, limit)
    return search.keep_file_scope(
        gate_graph_neighbors(search.db, expand_chunks_with_graph(search.db, results), project_id)
    )


def search_project(
    search: ScopeSearch,
    project_id: int,
    global_source_ids: list[int],
    file_targets: list,
) -> tuple[list[DocumentChunk], str]:
    """Repository-Dateien und Quellen des Projekts, dazu globale Quellen, solange keine Datei genannt ist."""
    db = search.db
    project_source_ids = [
        row.id
        for row in db.query(KnowledgeSource.id)
        .filter(KnowledgeSource.project_id == project_id)
        .all()
    ]
    repo_query = search.in_file_scope(
        db.query(DocumentChunk).filter(
            DocumentChunk.project_id == project_id,
            DocumentChunk.source_id.is_(None),
            search.model_filter,
        )
    )
    repo_results = _search_expanded(search, repo_query, 4, project_id)

    project_source_results: list[DocumentChunk] = []
    # Git-Code liegt in Quellen-Chunks; eine genannte Datei begrenzt die Suche (`in_file_scope`), statt sie
    # abzuschalten.
    if project_source_ids:
        source_query = search.in_file_scope(
            db.query(DocumentChunk).filter(
                DocumentChunk.source_id.in_(project_source_ids), search.model_filter
            )
        )
        project_source_results = _search_expanded(search, source_query, 4, project_id)

    global_results: list[DocumentChunk] = []
    if global_source_ids and not file_targets:
        global_query = search.in_file_scope(
            db.query(DocumentChunk).filter(
                DocumentChunk.source_id.in_(global_source_ids), search.model_filter
            )
        )
        global_results = _search_expanded(search, global_query, 2, project_id)

    results = repo_results + project_source_results + global_results
    context_parts = []
    if repo_results:
        context_parts.append("--- IN-SCOPE REPOSITORY FILES ---")
        context_parts.extend(_format_chunk_context(row, "File") for row in repo_results)
    if project_source_results:
        context_parts.append("--- IN-SCOPE PROJECT KNOWLEDGE SOURCES ---")
        context_parts.extend(
            _format_chunk_context(row, "Source Document") for row in project_source_results
        )
    if global_results:
        context_parts.append("--- OUT-OF-SCOPE GLOBAL KNOWLEDGE SOURCES ---")
        context_parts.extend(
            _format_chunk_context(row, "Source Document") for row in global_results
        )
    return results, "\n\n".join(context_parts)


def _exposed_project_ids(db: Session, team_ids, visible_project_ids) -> list[int]:
    exposed_project_ids = get_globally_exposed_project_ids(db)
    if visible_project_ids is not None:
        return [
            project_id for project_id in exposed_project_ids if project_id in visible_project_ids
        ]
    if team_ids is not None:
        team_project_ids = {
            row[0] for row in db.query(Project.id).filter(Project.team_id.in_(team_ids)).all()
        }
        return [project_id for project_id in exposed_project_ids if project_id in team_project_ids]
    return exposed_project_ids


def search_everywhere(
    search: ScopeSearch,
    user: User,
    team_ids,
    global_source_ids: list[int],
) -> tuple[list[DocumentChunk], str, list[str]]:
    """Ohne Projekt: alle sichtbaren Projekte und globale Quellen; Code fremder Projekte nur mit Freigabe."""
    db = search.db
    results: list[DocumentChunk] = []
    multi_project_names: list[str] = []
    visible_project_ids = get_visible_project_ids(user, db)
    code_gate = build_document_chunk_code_gate(
        db, _exposed_project_ids(db, team_ids, visible_project_ids)
    )

    scope_filters = []
    if visible_project_ids is None:
        base_query = db.query(DocumentChunk)
    else:
        if visible_project_ids:
            scope_filters.append(DocumentChunk.project_id.in_(visible_project_ids))
        if global_source_ids:
            scope_filters.append(DocumentChunk.source_id.in_(global_source_ids))
        base_query = db.query(DocumentChunk).filter(or_(*scope_filters)) if scope_filters else None
    if base_query is not None:
        if code_gate is not None:
            base_query = base_query.filter(code_gate)
        base_query = search.in_file_scope(base_query.filter(search.model_filter))
        results = _search_expanded(search, base_query, 6, None)

    result_project_ids = sorted({row.project_id for row in results if row.project_id is not None})
    if result_project_ids:
        projects_by_id = {
            project.id: project.name
            for project in db.query(Project).filter(Project.id.in_(result_project_ids)).all()
        }
        multi_project_names = sorted(set(projects_by_id.values()))
    else:
        projects_by_id = {}
    context = "\n\n".join(
        _format_chunk_context(
            row,
            f"[{'Projekt: ' + projects_by_id[row.project_id] if row.project_id in projects_by_id else 'Global'}] File",
        )
        for row in results
    )
    return results, context, multi_project_names
