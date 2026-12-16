"""
backend/api/serializers.py
===========================
Response-Serialisierungsfunktionen für Datenbank-Objekte.

Zentralisiert, damit alle Router dasselbe Format zurückgeben.
Änderung am Response-Format: hier anpassen, gilt überall.
"""

from services import source_health
from typing import Optional
from codena_models.document_filters import filters_for_source_type
from codena_models.database import (
    CodeEntity,
    DocumentChunk,
    EntityDocLink,
    KnowledgeSource,
    KnowledgeLink,
    Topic,
    TopicNode,
    Project,
)


def serialize_project(p: Project, serialize_repo_info: bool = True) -> dict:
    if not p:
        return None

    git_source = None
    if serialize_repo_info:
        try:
            sources = p.knowledge_sources
        except Exception:
            sources = []
        git_source = next((s for s in sources if s.type == "Git"), None)

    res = {
        "id": p.id,
        "name": p.name,
        "description": p.description,
        "created_at": p.created_at.isoformat() if p.created_at else None,
        "team_id": p.team_id,
        "creator_id": p.creator_id,
        "is_archived": p.is_archived,
        "color": p.color,
        "expose_code_analysis_globally": p.expose_code_analysis_globally,
        "repository": None,
    }
    if git_source:
        status = git_source.sync_status
        if status == "syncing":
            status = "parsing"

        spaces = git_source.spaces or {}
        res.update(
            {
                "status": status,
                "progress": git_source.progress,
                "progress_message": git_source.progress_message,
                "url": git_source.url,
                "branch": spaces.get("branch", "main"),
                "last_commit_hash": spaces.get("last_commit_hash"),
                "repo_id": git_source.id,
            }
        )
    else:
        res.update(
            {
                "status": None,
                "progress": None,
                "progress_message": None,
                "url": None,
                "branch": None,
                "last_commit_hash": None,
                "repo_id": None,
            }
        )
    return res


def instance_icon_url(value) -> Optional[str]:
    """Data-URL des gespeicherten Favicons, nur wenn sie ein Bildformat nennt (das Frontend zeigt sie als ``<img>``)."""
    data_url = value.get("data_url") if isinstance(value, dict) else None
    if isinstance(data_url, str) and data_url.startswith("data:image/"):
        return data_url
    return None


def serialize_source(s: KnowledgeSource) -> dict:
    return {
        "id": s.id,
        "name": s.name,
        "type": s.type,
        "url": s.url,
        "username": s.username,
        "token": "***" if s.token else None,
        "project_id": s.project_id,
        "repo_id": s.project_id,
        "branch": s.branch,
        "spaces": s.spaces,
        "last_synced_at": s.last_synced_at.isoformat() if s.last_synced_at else None,
        "sync_status": s.sync_status,
        "progress": s.progress,
        "progress_message": s.progress_message,
        "last_error": s.last_error,
        "sync_log": s.sync_log,
        "sync_interval_minutes": s.sync_interval_minutes,
        "context_note": s.context_note,
        "embedding_model": s.embedding_model,
        "instance_icon": instance_icon_url(s.instance_icon),
        "created_at": s.created_at.isoformat() if s.created_at else None,
        "team_id": s.team_id,
        "total_files": s.total_files,
        "parsed_files": s.parsed_files,
        "parse_started_at": s.parse_started_at.isoformat() if s.parse_started_at else None,
        "parse_finished_at": s.parse_finished_at.isoformat() if s.parse_finished_at else None,
        "estimated_finish_at": s.estimated_finish_at.isoformat() if s.estimated_finish_at else None,
        "last_error_detail": s.last_error_detail,
        # Filter, die der Chat beim Abruf dieser Quelle anbietet: feste Werte oder [] (Werte aus dem Index laden).
        "document_filters": {
            spec.name: list(spec.values) for spec in filters_for_source_type(s.type)
        },
        **source_health.health(s),
    }


def doc_location(chunk) -> Optional[dict]:
    """Fundstelle eines Dokument-Chunks für den Link-Manager: Abschnitt, Seite, Zeilenbereich.

    Akzeptiert ein DocumentChunk oder eine Zeile mit denselben Feldern; None ohne Chunk oder
    ohne jede Ortsangabe.
    """
    if chunk is None:
        return None
    meta = getattr(chunk, "metadata_json", None) or {}
    section = meta.get("section")
    page = meta.get("page")
    start_line = getattr(chunk, "start_line", None)
    end_line = getattr(chunk, "end_line", None)
    if not (section or page or start_line):
        return None
    return {
        "section": section or None,
        "page": page if isinstance(page, int) and page > 0 else None,
        "start_line": start_line,
        "end_line": end_line if end_line is not None else start_line,
    }


def with_line(location: Optional[dict], line: Optional[int]) -> Optional[dict]:
    """Fundstelle auf eine manuell gewählte Zeile verengen; Abschnitt und Seite bleiben."""
    if not line:
        return location
    return {
        "section": (location or {}).get("section"),
        "page": (location or {}).get("page"),
        "start_line": line,
        "end_line": line,
    }


def doc_path(chunk) -> Optional[str]:
    """Index-Pfad der Seite ohne Abschnittssuffix (``#...``)."""
    file_path = getattr(chunk, "file_path", None) if chunk is not None else None
    return file_path.split("#", 1)[0] if file_path else None


def serialize_link(
    link: EntityDocLink, entity: CodeEntity = None, chunk: DocumentChunk = None
) -> dict:
    return {
        "id": link.id,
        "project_id": link.project_id,
        "entity_id": link.entity_id,
        "entity": {
            "id": entity.id,
            "name": entity.name,
            "type": entity.type,
            "file_path": entity.file_path,
            "start_line": entity.start_line,
            "end_line": entity.end_line,
            # O-114: damit der Link-Manager die Code-Seite direkt öffnen kann
            # (handlePanelFileSelect braucht die Wissensquelle, nicht nur den Pfad).
            "source_id": entity.source_id,
        }
        if entity
        else None,
        "chunk_id": link.chunk_id,
        "doc_title": link.doc_title,
        "doc_url": link.doc_url,
        # O-114: Gegenstück für die Doku-Seite — None bei manuell angelegten Links
        # ohne Chunk-Bezug, dann bleibt die Navigation dorthin aus.
        "doc_source_id": chunk.source_id if chunk else None,
        "doc_location": with_line(doc_location(chunk), getattr(link, "doc_line", None)),
        # Manuell gewählte Zeilen (None = ganze Entity bzw. ganzer Abschnitt).
        "entity_line": getattr(link, "entity_line", None),
        "doc_line": getattr(link, "doc_line", None),
        # Index-Pfad der Dokumentseite: Der Link-Manager folgt damit dem im Dokument-Panel gewählten Eintrag.
        "doc_path": doc_path(chunk),
        # Ein automatischer Vorschlag ohne Abschnitt: Ein Re-Index hat ihn entfernt, die Begründung lässt sich
        # nicht mehr nachprüfen. Der nächste Link-Lauf bewertet die Entity neu (link_builder._orphaned_links).
        "section_missing": link.chunk_id is None and link.created_by == "auto",
        "source_type": link.source_type,
        "score": link.score,
        "link_type": link.link_type,
        "direction": getattr(link, "direction", None) or "undirected",
        "status": link.status,
        "context": link.context,
        "created_by": link.created_by,
        "reviewed_at": link.reviewed_at.isoformat() if link.reviewed_at else None,
        "created_at": link.created_at.isoformat() if link.created_at else None,
    }


def serialize_topic(t: Topic) -> dict:
    return {
        "id": t.id,
        "name": t.name,
        "description": t.description,
        "color": t.color,
        "parent_id": t.parent_id,
        "project_id": t.project_id,
        "node_count": len(t.nodes),
        "created_at": t.created_at.isoformat() if t.created_at else None,
    }


def serialize_topic_node(n: TopicNode) -> dict:
    return {
        "id": n.id,
        "topic_id": n.topic_id,
        "node_type": n.node_type,
        "node_id": n.node_id,
        "node_label": n.node_label,
        "node_url": n.node_url,
        "node_meta": n.node_meta,
        "created_at": n.created_at.isoformat() if n.created_at else None,
    }


def _knowledge_link_side(
    source_type,
    entity_id,
    chunk_id,
    title,
    url,
    source_type_label,
    entity_nav,
    doc_source_id,
    doc_location_of=None,
    doc_path_of=None,
    line=None,
) -> dict:
    side = {
        "type": source_type,
        "entity_id": entity_id,
        "chunk_id": chunk_id,
        "title": title,
        "url": url,
        "source_type": source_type_label,
        "line": line,
    }
    # O-114: Navigationsdaten für "Code-/Doku-Seite öffnen" im Link-Manager —
    # optionale Callables, damit diese Funktion nicht von der (in knowledge_links.py
    # lebenden) Sichtbarkeits-/Batch-Nachschlagelogik abhängen muss.
    nav = entity_nav(entity_id) if entity_nav and entity_id else None
    if nav:
        side["code_ref"] = {**nav, "line": line} if line else nav
    src_id = doc_source_id(chunk_id) if doc_source_id and chunk_id else None
    if src_id:
        side["doc_source_id"] = src_id
    location = doc_location_of(chunk_id) if doc_location_of and chunk_id else None
    if source_type != "entity" and chunk_id:
        location = with_line(location, line)
    if location:
        side["doc_location"] = location
    path = doc_path_of(chunk_id) if doc_path_of and chunk_id else None
    if path:
        side["doc_path"] = path
    return side


def serialize_knowledge_link(
    link: KnowledgeLink, entity_nav=None, doc_source_id=None, doc_location_of=None, doc_path_of=None
) -> dict:
    return {
        "id": link.id,
        "source_a": _knowledge_link_side(
            link.source_a_type,
            link.source_a_entity_id,
            link.source_a_chunk_id,
            link.source_a_title,
            link.source_a_url,
            link.source_a_source_type,
            entity_nav,
            doc_source_id,
            doc_location_of,
            doc_path_of,
            getattr(link, "source_a_line", None),
        ),
        "source_b": _knowledge_link_side(
            link.source_b_type,
            link.source_b_entity_id,
            link.source_b_chunk_id,
            link.source_b_title,
            link.source_b_url,
            link.source_b_source_type,
            entity_nav,
            doc_source_id,
            doc_location_of,
            doc_path_of,
            getattr(link, "source_b_line", None),
        ),
        "score": link.score,
        "link_type": link.link_type,
        "direction": getattr(link, "direction", None) or "undirected",
        "status": link.status,
        "context": link.context,
        "created_by": link.created_by,
        "chat_session_id": link.chat_session_id,
        "reviewed_at": link.reviewed_at.isoformat() if link.reviewed_at else None,
        "created_at": link.created_at.isoformat() if link.created_at else None,
    }
