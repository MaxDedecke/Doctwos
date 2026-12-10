"""Nachbarschaft eines Graphknotens (GET /graph/neighborhood), je Knotenart ein Einstieg.

Dokumentknoten (`doc:`) zeigen die Code-Dateien, die sie erklären, und ihre manuellen Verknüpfungen.
Datei-Knoten (`file:`) zeigen dateiübergreifende Code-Abhängigkeiten, Dokumentation und manuelle
Verknüpfungen. Parser-Entities werden nur zur Auflösung geladen, nie als Knoten ausgegeben.
Alle Teillisten werden mit demselben Offset/Limit seitenweise geliefert (`has_more`, `next_cursor`).
"""

from dataclasses import dataclass
from typing import Optional
from urllib.parse import unquote

from fastapi import HTTPException
from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Query, Session

from codena_models.database import (
    CodeEdge,
    CodeEntity,
    DocumentChunk,
    EntityDocLink,
    KnowledgeLink,
    KnowledgeSource,
    Project,
    User,
)
from core.projects import assert_project_visible, is_project_code_visible_in_context
from core.teams import assert_team_visible
from services.graph_nodes import (
    _append_code_dependencies,
    _attach_graph_analysis_status,
    _code_file_id,
    _code_file_node,
    _doc_node,
    _document_node_id,
    _ensure_entity_file_node,
    _is_side_visible,
    _side_node_id,
    documented_edge,
    link_side,
)
from services.graph_overview_groups import annotate_group_membership


@dataclass(frozen=True)
class NeighborhoodRequest:
    project_id: Optional[int]
    allowed_rels: set[str]
    status: str
    direction: str
    limit: int
    offset: int


def _page(query: Query, request: NeighborhoodRequest) -> tuple[list, bool]:
    rows = query.offset(request.offset).limit(request.limit + 1).all()
    if len(rows) > request.limit:
        return rows[: request.limit], True
    return rows, False


def _by_id(db: Session, model, ids: set[int]) -> dict:
    return {row.id: row for row in db.query(model).filter(model.id.in_(ids)).all()} if ids else {}


def _finish(
    db: Session,
    request: NeighborhoodRequest,
    group_project_id: Optional[int],
    focus_id: str,
    nodes: dict[str, dict],
    edges: list[dict],
    has_more: bool,
    **extra,
) -> dict:
    response = {
        "focus_id": focus_id,
        "nodes": list(nodes.values()),
        "edges": edges,
        "has_more": has_more,
        "next_cursor": str(request.offset + request.limit) if has_more else None,
        **extra,
        "total_edges": len(edges),
        "truncated": {"incoming": has_more, "outgoing": has_more},
    }
    _attach_graph_analysis_status(db, response["nodes"])
    annotate_group_membership(db, group_project_id, response["nodes"])
    return response


# ── Dokumentknoten ───────────────────────────────────────────────────────────


def _document_chunk_query(db: Session, source_key: str, resource_key: str):
    attachment_parent = None
    attachment_filename = None
    if "/attachment/" in resource_key:
        attachment_parent, attachment_filename = resource_key.split("/attachment/", 1)
    chunk_query = db.query(DocumentChunk)
    if source_key.isdigit():
        chunk_query = chunk_query.filter(DocumentChunk.source_id == int(source_key))
    else:
        chunk_query = chunk_query.filter(DocumentChunk.source_id.is_(None))
    return chunk_query.filter(
        or_(
            DocumentChunk.file_path == resource_key,
            DocumentChunk.metadata_json["page_id"].as_string() == resource_key,
            DocumentChunk.metadata_json["notion_page_id"].as_string() == resource_key,
            DocumentChunk.metadata_json["issue_key"].as_string() == resource_key,
            DocumentChunk.metadata_json["attachment_filename"].as_string() == resource_key,
            DocumentChunk.metadata_json["id"].as_string() == resource_key,
            DocumentChunk.metadata_json["url"].as_string() == resource_key,
            and_(
                DocumentChunk.metadata_json["page_id"].as_string() == attachment_parent,
                DocumentChunk.metadata_json["attachment_filename"].as_string()
                == attachment_filename,
            )
            if attachment_parent is not None
            else False,
        )
    )


def _visible_chunks_only(query: Query, visibility: tuple) -> Query:
    """Nur Chunks aus Projekten und Wissensquellen, die der Nutzer sieht (Admins: alle).

    Gleichnamige Dokumente gibt es in mehreren Projekten und Teams. Ein unsichtbares verhält sich wie
    ein nicht vorhandenes, damit die Antwort nicht verrät, ob es existiert."""
    team_ids, visible_project_ids = visibility
    if team_ids is None:
        return query
    project_ids = visible_project_ids or []
    visible_sources = _visible_source_ids(team_ids, project_ids)
    return query.filter(
        or_(DocumentChunk.project_id.is_(None), DocumentChunk.project_id.in_(project_ids)),
        or_(DocumentChunk.source_id.is_(None), DocumentChunk.source_id.in_(visible_sources)),
    )


def _visible_source_ids(team_ids: list[int], project_ids: list[int]):
    return select(KnowledgeSource.id).where(
        KnowledgeSource.team_id.in_(team_ids),
        or_(KnowledgeSource.project_id.is_(None), KnowledgeSource.project_id.in_(project_ids)),
    )


def _resolve_document(
    db: Session, node_id: str, project_id: Optional[int], visibility: tuple
) -> tuple[str, str, list[DocumentChunk]]:
    """Dokumenttitel, Fokus-ID und die sichtbaren Chunks der Ressource hinter `node_id`."""
    raw_key = node_id[len("doc:") :] if node_id.startswith("doc:") else node_id[len("document:") :]
    source_part = raw_key.split(":", 1)[0]
    if (
        node_id.startswith("doc:")
        and ":" in raw_key
        and (source_part.isdigit() or source_part == "none")
    ):
        source_key, encoded_resource = raw_key.split(":", 1)
        resource_key = unquote(encoded_resource)
        chunk_query = _visible_chunks_only(
            _document_chunk_query(db, source_key, resource_key), visibility
        )
        if project_id:
            chunk_query = chunk_query.filter(DocumentChunk.project_id == project_id)
        resource_chunks = chunk_query.order_by(DocumentChunk.id).all()
        chunk = resource_chunks[0] if resource_chunks else None
        meta = (chunk.metadata_json or {}) if chunk else {}
        doc_title = meta.get("title") or (chunk.file_path if chunk else resource_key)
        focus_id = (
            _document_node_id(doc_title, meta.get("source_type"), meta.get("url"), chunk)
            if chunk
            else node_id
        )
        return doc_title, focus_id, resource_chunks

    doc_title = raw_key
    chunk_query = db.query(DocumentChunk).filter(
        or_(
            DocumentChunk.file_path == doc_title,
            DocumentChunk.file_path.like(f"%{doc_title}%"),
        )
    )
    chunk_query = _visible_chunks_only(chunk_query, visibility)
    if project_id:
        chunk_query = chunk_query.filter(DocumentChunk.project_id == project_id)
    chunk = chunk_query.order_by(DocumentChunk.id).first()
    if chunk:
        doc_title = (chunk.metadata_json or {}).get("title") or chunk.file_path
    focus_id = _document_node_id(
        doc_title,
        (chunk.metadata_json or {}).get("source_type") if chunk else None,
        (chunk.metadata_json or {}).get("url") if chunk else None,
        chunk,
    )
    return doc_title, focus_id, [chunk] if chunk else []


def _document_documented_edges(
    db: Session,
    request: NeighborhoodRequest,
    visibility: tuple,
    doc_title: str,
    focus_id: str,
    nodes: dict[str, dict],
    edges: list[dict],
) -> bool:
    query = db.query(EntityDocLink).filter(
        EntityDocLink.doc_title == doc_title,
        EntityDocLink.status == request.status,
    )
    team_ids, visible_project_ids = visibility
    if request.project_id:
        query = query.filter(EntityDocLink.project_id == request.project_id)
    elif visible_project_ids is not None:
        # Gleichnamige Dokumente gibt es in mehreren Projekten: unsichtbare Projekte schon in SQL
        # ausschließen, damit die Seiten nicht leer werden.
        query = query.filter(
            or_(
                EntityDocLink.project_id.is_(None),
                EntityDocLink.project_id.in_(visible_project_ids),
            )
        )
    doc_links, has_more = _page(query.order_by(EntityDocLink.id), request)
    doc_links = [
        link
        for link in doc_links
        if _is_side_visible(
            "entity", link.entity_id, None, team_ids, visible_project_ids, db, request.project_id
        )
    ]
    entities = _by_id(db, CodeEntity, {link.entity_id for link in doc_links})
    chunks = _by_id(
        db, DocumentChunk, {link.chunk_id for link in doc_links if link.chunk_id is not None}
    )
    for link in doc_links:
        entity = entities.get(link.entity_id)
        if not entity:
            continue
        file_id = _ensure_entity_file_node(nodes, entity)
        edges.append(documented_edge(link, entity, focus_id, file_id, chunks.get(link.chunk_id)))
    return has_more


def _document_manual_edges(
    db: Session,
    request: NeighborhoodRequest,
    visibility: tuple,
    doc_title: str,
    focus_id: str,
    nodes: dict[str, dict],
    edges: list[dict],
) -> None:
    links = (
        db.query(KnowledgeLink)
        .filter(
            KnowledgeLink.status == request.status,
            or_(
                (KnowledgeLink.source_a_type == "document")
                & (KnowledgeLink.source_a_title == doc_title),
                (KnowledgeLink.source_b_type == "document")
                & (KnowledgeLink.source_b_title == doc_title),
            ),
        )
        .all()
    )
    for link in links:
        is_a = link.source_a_type == "document" and link.source_a_title == doc_title
        link_dir = getattr(link, "direction", None) or "undirected"
        other_side = link_side(link, "b" if is_a else "a")
        # Die Fokusseite ist geprüft; die Gegenseite kann in einem fremden Projekt liegen.
        if not _is_side_visible(
            other_side[0], other_side[1], other_side[2], *visibility, db, request.project_id
        ):
            continue
        other_id = _side_node_id(nodes, db, *other_side)
        if not other_id:
            continue
        if link_dir == "directed" and not is_a:
            edge_src, edge_tgt = other_id, focus_id
        else:
            edge_src, edge_tgt = focus_id, other_id
        edges.append(
            {
                "id": f"kl:{link.id}",
                "source": edge_src,
                "target": edge_tgt,
                "link_type": link.link_type,
                "direction": link_dir,
                "score": link.score,
                "context": link.context,
            }
        )


def document_neighborhood(
    db: Session, user: User, node_id: str, request: NeighborhoodRequest, visibility: tuple
) -> dict:
    if request.project_id:
        assert_project_visible(request.project_id, user, db, "Dokument nicht gefunden")
    doc_title, focus_id, resource_chunks = _resolve_document(
        db, node_id, request.project_id, visibility
    )
    if request.project_id:
        resource_chunks = [c for c in resource_chunks if c.project_id in (None, request.project_id)]
    chunk = resource_chunks[0] if resource_chunks else None

    meta = (chunk.metadata_json or {}) if chunk else {}
    nodes = {focus_id: _doc_node(doc_title, meta.get("source_type"), meta.get("url"), chunk)}
    edges: list[dict] = []
    has_more = False
    if "documented" in request.allowed_rels:
        has_more = _document_documented_edges(
            db, request, visibility, doc_title, focus_id, nodes, edges
        )
    if "manual" in request.allowed_rels:
        _document_manual_edges(db, request, visibility, doc_title, focus_id, nodes, edges)
    return _finish(
        db,
        request,
        request.project_id or (chunk.project_id if chunk else None),
        focus_id,
        nodes,
        edges,
        has_more,
        graph_revision=f"doc:{doc_title}:rev",
        relationships=list(request.allowed_rels),
    )


# ── Datei-Knoten ─────────────────────────────────────────────────────────────


def _file_entities(
    db: Session, user: User, node_id: str, project_id: Optional[int]
) -> tuple[list[CodeEntity], Optional[int], str]:
    """Parser-Entities der Datei hinter `node_id` samt Rechteprüfung."""
    parts = node_id.split(":", 3)
    if len(parts) != 4:
        raise HTTPException(status_code=400, detail=f"Ungültige Datei-node_id: {node_id}")
    _, project_key, source_key, encoded_path = parts
    file_path = unquote(encoded_path)
    file_project_id = int(project_key) if project_key.isdigit() else None
    source_id = int(source_key) if source_key.isdigit() else None
    if project_id is not None and file_project_id not in (None, project_id):
        raise HTTPException(status_code=404, detail="Datei nicht gefunden")

    entity_query = db.query(CodeEntity).filter(CodeEntity.file_path == file_path)
    if file_project_id is not None:
        entity_query = entity_query.filter(CodeEntity.project_id == file_project_id)
    else:
        entity_query = entity_query.filter(CodeEntity.project_id.is_(None))
    if source_id is not None:
        entity_query = entity_query.filter(CodeEntity.source_id == source_id)
    else:
        entity_query = entity_query.filter(CodeEntity.source_id.is_(None))
    file_entities = entity_query.order_by(CodeEntity.id).all()
    if not file_entities:
        raise HTTPException(status_code=404, detail="Datei nicht gefunden")
    proj_id = file_entities[0].project_id
    if proj_id:
        proj = db.query(Project).filter(Project.id == proj_id).first()
        if not proj:
            raise HTTPException(status_code=404, detail="Projekt nicht gefunden")
        assert_team_visible(proj.team_id, user, db, "Projekt nicht gefunden")
        assert_project_visible(proj_id, user, db)
        if not is_project_code_visible_in_context(proj_id, project_id, db):
            raise HTTPException(status_code=404, detail="Datei nicht gefunden")
    return file_entities, source_id, file_path


def _file_code_dependency_edges(
    db: Session,
    request: NeighborhoodRequest,
    proj_id: Optional[int],
    file_entities: list[CodeEntity],
    nodes: dict[str, dict],
    edges: list[dict],
) -> bool:
    # Unaufgelöste und dateiinterne Kanten erscheinen nie als Dateikante
    # (_append_code_dependencies); sie müssen vor der Paginierung
    # ausscheiden, sonst liefern Seiten 0 Kanten bei has_more=true.
    entity_ids = {entity.id for entity in file_entities}
    clauses = []
    if request.direction in {"outgoing", "both"}:
        clauses.append(
            and_(
                CodeEdge.src_entity_id.in_(entity_ids),
                CodeEdge.dst_entity_id.isnot(None),
                CodeEdge.dst_entity_id.notin_(entity_ids),
            )
        )
    if request.direction in {"incoming", "both"}:
        clauses.append(
            and_(
                CodeEdge.dst_entity_id.in_(entity_ids),
                CodeEdge.src_entity_id.notin_(entity_ids),
            )
        )
    code_query = db.query(CodeEdge).filter(CodeEdge.project_id == proj_id, or_(*clauses))
    code_edges, has_more = _page(code_query.order_by(CodeEdge.id), request)
    related_ids = {
        related_id
        for edge in code_edges
        for related_id in (edge.src_entity_id, edge.dst_entity_id)
        if related_id is not None
    }
    related_entities = (
        {
            entity.id: entity
            for entity in db.query(CodeEntity)
            .filter(CodeEntity.id.in_(related_ids), CodeEntity.project_id == proj_id)
            .all()
        }
        if related_ids
        else {}
    )
    related_entities.update({entity.id: entity for entity in file_entities})
    _append_code_dependencies(nodes, edges, code_edges, related_entities)
    return has_more


def _file_documented_edges(
    db: Session,
    request: NeighborhoodRequest,
    focus_id: str,
    file_entities: list[CodeEntity],
    nodes: dict[str, dict],
    edges: list[dict],
) -> bool:
    entity_by_id = {entity.id: entity for entity in file_entities}
    query = db.query(EntityDocLink).filter(
        EntityDocLink.entity_id.in_(set(entity_by_id)), EntityDocLink.status == request.status
    )
    doc_links, has_more = _page(query.order_by(EntityDocLink.id), request)
    chunks = _by_id(
        db, DocumentChunk, {link.chunk_id for link in doc_links if link.chunk_id is not None}
    )
    for link in doc_links:
        entity = entity_by_id.get(link.entity_id)
        if not entity:
            continue
        doc_chunk = chunks.get(link.chunk_id)
        doc_id = _document_node_id(link.doc_title, link.source_type, link.doc_url, doc_chunk)
        nodes.setdefault(
            doc_id, _doc_node(link.doc_title, link.source_type, link.doc_url, doc_chunk)
        )
        edges.append(documented_edge(link, entity, doc_id, focus_id, doc_chunk))
    return has_more


def _file_manual_edges(
    db: Session,
    request: NeighborhoodRequest,
    visibility: tuple,
    file_entities: list[CodeEntity],
    nodes: dict[str, dict],
    edges: list[dict],
) -> bool:
    team_ids, visible_project_ids = visibility
    entity_ids = {entity.id for entity in file_entities}
    query = db.query(KnowledgeLink).filter(
        KnowledgeLink.status == request.status,
        or_(
            (KnowledgeLink.source_a_type == "entity")
            & KnowledgeLink.source_a_entity_id.in_(entity_ids),
            (KnowledgeLink.source_b_type == "entity")
            & KnowledgeLink.source_b_entity_id.in_(entity_ids),
        ),
    )
    manual_links, has_more = _page(query.order_by(KnowledgeLink.id), request)
    for link in manual_links:
        if not all(
            _is_side_visible(
                side[0],
                side[1],
                side[2],
                team_ids,
                visible_project_ids,
                db,
                request.project_id,
            )
            for side in (link_side(link, "a"), link_side(link, "b"))
        ):
            continue
        src_id = _side_node_id(nodes, db, *link_side(link, "a"))
        tgt_id = _side_node_id(nodes, db, *link_side(link, "b"))
        if not src_id or not tgt_id:
            continue
        edges.append(
            {
                "id": f"kl:{link.id}",
                "source": src_id,
                "target": tgt_id,
                "link_type": link.link_type,
                "direction": getattr(link, "direction", None) or "undirected",
                "score": link.score,
                "context": link.context,
            }
        )
    return has_more


def file_neighborhood(
    db: Session,
    user: User,
    node_id: str,
    request: NeighborhoodRequest,
    visibility: tuple,
) -> dict:
    """`visibility` = (sichtbare Team-IDs, sichtbare Projekt-IDs) des Nutzers."""
    file_entities, source_id, file_path = _file_entities(db, user, node_id, request.project_id)
    root_entity = file_entities[0]
    proj_id = root_entity.project_id
    focus_id = _code_file_id(proj_id, root_entity.source_id, root_entity.file_path)
    nodes = {
        focus_id: _code_file_node(
            proj_id, root_entity.source_id, root_entity.file_path, file_entities
        )
    }
    edges: list[dict] = []
    has_more = False
    if "code_dependency" in request.allowed_rels:
        has_more |= _file_code_dependency_edges(db, request, proj_id, file_entities, nodes, edges)
    if "documented" in request.allowed_rels:
        has_more |= _file_documented_edges(db, request, focus_id, file_entities, nodes, edges)
    if "manual" in request.allowed_rels:
        has_more |= _file_manual_edges(db, request, visibility, file_entities, nodes, edges)
    return _finish(
        db,
        request,
        proj_id,
        focus_id,
        nodes,
        edges,
        has_more,
        graph_revision=f"proj:{proj_id}:file-{source_id}:{file_path}",
        relationships=list(request.allowed_rels),
        direction=request.direction,
        hops=1,
    )
