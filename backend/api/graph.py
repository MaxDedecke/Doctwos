"""
backend/api/graph.py
======================
Knowledge Graph: Visualization of relationships between code objects and documentation.

This module provides routes to prepare the networked data of the Codena system as
graphs (nodes and edges) for frontend visualization (Force-Graph, Mermaid).

Endpoints:
    GET /graph              — Full graph of a project (entities + documents),
                              capped at KNOWLEDGE_GRAPH_OVERVIEW_MAX_NODES
                              nodes (O-053; highest-degree nodes kept first)
    GET /graph/focus        — 1-hop neighborhood of an entity (local focus),
                              wired up in the frontend since O-053 as the way
                              to explore a capped/truncated overview further
    GET /graph/export/neo4j — Cypher export for external graph databases (Neo4j)
    GET /graph/export       — Neutral CSV/GraphML export (analogous to /callgraph/export)
"""

import csv
import io
from typing import Optional
from xml.etree.ElementTree import Element, SubElement, tostring

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import or_, text
from sqlalchemy.orm import Session, load_only

from services.graph_neighborhood import (
    NeighborhoodRequest,
    document_neighborhood,
    file_neighborhood,
)
from services.graph_nodes import (
    _append_code_dependencies as _append_code_dependencies,
    _attach_graph_analysis_status as _attach_graph_analysis_status,
    _code_file_id as _code_file_id,
    _doc_node as _doc_node,
    _document_node_id as _document_node_id,
    _ensure_entity_file_node as _ensure_entity_file_node,
    _entity_file_node as _entity_file_node,
    documented_edge,
)
from services.graph_overview_backbone import load_code_file_graph
from services.graph_overview_degree import overview_degrees
from services.graph_overview_groups import (
    GraphHelpers,
    group_path,
    locate_file,
    locate_topic_document,
    grouped_overview,
    grouping_available,
)
from services.graph_overview_links import append_overview_knowledge_links
from services.graph_overview_web_entries import append_web_entries
from services.graph_overview_limits import (
    CODE_EDGES_PER_NODE_BUDGET as CODE_EDGES_PER_NODE_BUDGET,
    code_edge_budget as _code_edge_budget,
    overview_node_limit,
)
from services.graph_overview_sampling import compute_degree, select_overview_nodes
from core.db_setup import get_db
from codena_models.database import (
    CodeEdge,
    CodeEntity,
    EntityDocLink,
    Project,
    User,
    DocumentChunk,
)
from core.auth_dependency import get_current_user
from core.teams import get_visible_team_ids, assert_team_visible
from core.projects import (
    assert_project_visible,
    get_globally_exposed_project_ids,
    get_visible_project_ids,
)

router = APIRouter(prefix="/graph", tags=["graph"])


def _overview_scope(db: Session, user: User, project_id: Optional[int]):
    """Sichtbare Projekte und Teams; ohne Projekt die global freigegebenen Projekte."""
    visible_project_ids = get_visible_project_ids(user, db)
    if project_id:
        proj = db.query(Project).filter(Project.id == project_id).first()
        if not proj:
            raise HTTPException(status_code=404, detail="Projekt nicht gefunden")
        assert_team_visible(proj.team_id, user, db, "Projekt nicht gefunden")
        assert_project_visible(project_id, user, db)
    team_ids = get_visible_team_ids(user, db)
    exposed_project_ids: list[int] = []
    if not project_id:
        exposed_project_ids = get_globally_exposed_project_ids(db)
        if visible_project_ids is not None:
            exposed_project_ids = [pid for pid in exposed_project_ids if pid in visible_project_ids]
    return visible_project_ids, team_ids, exposed_project_ids


def _append_overview_documented_links(
    db: Session,
    nodes: dict[str, dict],
    edges: list[dict],
    status: str,
    project_id: Optional[int],
    exposed_project_ids: list[int],
) -> set[str]:
    """Dokument→Datei-Kanten der Übersicht; liefert die Knoten, die das Kappen überleben müssen."""
    eq = db.query(EntityDocLink).filter(EntityDocLink.status == status)
    if project_id:
        eq = eq.filter(EntityDocLink.project_id == project_id)
    else:
        eq = eq.filter(EntityDocLink.project_id.in_(exposed_project_ids))
        eq = eq.filter(EntityDocLink.chunk_id.is_(None))
    entity_links = eq.all()
    preserved_node_ids: set[str] = set()
    if not entity_links:
        return preserved_node_ids
    entity_ids = {lnk.entity_id for lnk in entity_links}
    entities = {e.id: e for e in db.query(CodeEntity).filter(CodeEntity.id.in_(entity_ids)).all()}
    chunk_ids = {lnk.chunk_id for lnk in entity_links if lnk.chunk_id is not None}
    chunks = (
        {
            c.id: c
            for c in db.query(DocumentChunk)
            .options(
                load_only(
                    DocumentChunk.id,
                    DocumentChunk.project_id,
                    DocumentChunk.source_id,
                    DocumentChunk.file_path,
                    DocumentChunk.metadata_json,
                    DocumentChunk.start_line,
                    DocumentChunk.end_line,
                )
            )
            .filter(DocumentChunk.id.in_(chunk_ids))
            .all()
        }
        if chunk_ids
        else {}
    )
    for lnk in entity_links:
        entity = entities.get(lnk.entity_id)
        if not entity:
            continue
        file_id = _ensure_entity_file_node(nodes, entity)
        doc_chunk = chunks.get(lnk.chunk_id)
        did = _document_node_id(lnk.doc_title, lnk.source_type, lnk.doc_url, doc_chunk)
        nodes.setdefault(did, _doc_node(lnk.doc_title, lnk.source_type, lnk.doc_url, doc_chunk))
        preserved_node_ids.add(file_id)
        preserved_node_ids.add(did)
        # Das Dokument erklärt die Code-Datei; die Parser-Entität bleibt Beleg an der Kante.
        edges.append(documented_edge(lnk, entity, did, file_id, doc_chunk))
    return preserved_node_ids


def _append_overview_code_dependencies(
    db: Session,
    nodes: dict[str, dict],
    edges: list[dict],
    project_id: Optional[int],
    exposed_project_ids: list[int],
    limit: Optional[int],
):
    """Code-Abhängigkeiten als Dateigraph, ab einer Größenschwelle als Grundgerüst."""

    code_graph = load_code_file_graph(
        db, project_id, exposed_project_ids, _code_file_id, max_pairs=_code_edge_budget(limit)
    )
    sample_ids = [edge_id for pair in code_graph.pairs for edge_id in pair.sample_edge_ids]
    sampled_code_edges = (
        db.query(CodeEdge).filter(CodeEdge.id.in_(sample_ids)).all() if sample_ids else []
    )
    code_entity_ids = {
        entity_id
        for edge in sampled_code_edges
        for entity_id in (edge.src_entity_id, edge.dst_entity_id)
        if entity_id is not None
    }
    code_entities = (
        {
            entity.id: entity
            for entity in db.query(CodeEntity).filter(CodeEntity.id.in_(code_entity_ids)).all()
        }
        if code_entity_ids
        else {}
    )
    _append_code_dependencies(
        nodes,
        edges,
        sampled_code_edges,
        code_entities,
        totals={
            (_code_file_id(*pair.source), _code_file_id(*pair.target)): (
                pair.edge_count,
                pair.edge_types,
            )
            for pair in code_graph.pairs
        },
    )
    return code_graph


@router.get("")
def get_graph(
    project_id: Optional[int] = None,
    status: str = "approved",
    include_isolated: bool = Query(
        False, description="Whether to include degree-0 isolated nodes in the graph overview"
    ),
    limit: Optional[int] = Query(
        None, ge=1, description="Node cap, bounded by the configured overview maximum"
    ),
    cursor: Optional[str] = Query(None, description="Optional cursor for overview pagination"),
    focus_source_id: Optional[int] = None,
    min_per_kind: int = Query(3, ge=0, le=20),
    group: bool = Query(
        True, description="Gruppen-Knoten statt Dateien ab der Grundgerüst-Schwelle"
    ),
    expanded: Optional[str] = Query(
        None, description="Kommagetrennte Schlüssel aufgeklappter Gruppen"
    ),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """
    Returns the global knowledge graph (focus_source_id: Quelle bevorzugen; min_per_kind: Mindestmenge je Art).
    Nodes are either code entities or document chunks.
    Code edges are projected as type-neutral dependencies. Documentation edges keep
    their semantic link type and evidence location.
    """
    if not isinstance(limit, int):
        limit = None
    if not isinstance(cursor, str):
        cursor = None
    if not isinstance(include_isolated, bool):
        include_isolated = False
    if not isinstance(status, str):
        status = "approved"
    if not isinstance(focus_source_id, int):
        focus_source_id = None
    if not isinstance(min_per_kind, int):
        min_per_kind = 3
    if not isinstance(group, bool):
        group = True
    if not isinstance(expanded, str):
        expanded = None

    nodes: dict[str, dict] = {}
    edges: list[dict] = []
    visible_project_ids, team_ids, exposed_project_ids = _overview_scope(db, user, project_id)

    if include_isolated:
        entity_query = db.query(CodeEntity)
        if project_id:
            entity_query = entity_query.filter(CodeEntity.project_id == project_id)
        else:
            entity_query = entity_query.filter(
                or_(CodeEntity.project_id.in_(exposed_project_ids), CodeEntity.project_id.is_(None))
            )
        for entity in entity_query.order_by(CodeEntity.id).all():
            _ensure_entity_file_node(nodes, entity)

    preserved_node_ids = _append_overview_documented_links(
        db, nodes, edges, status, project_id, exposed_project_ids
    )

    # ── Cross-object knowledge links ─────────────────────────────────────────
    append_overview_knowledge_links(
        nodes,
        edges,
        preserved_node_ids,
        db,
        status,
        project_id,
        team_ids,
        visible_project_ids,
        _ensure_entity_file_node,
        _doc_node,
    )
    if project_id:
        append_web_entries(db, user, project_id, nodes, _doc_node)

    from services.insight_graph import append_insight_graph

    if group and grouping_available(db, project_id):
        append_insight_graph(db, [project_id], nodes, edges, _ensure_entity_file_node, _doc_node)
        result = grouped_overview(
            db,
            project_id,
            nodes,
            edges,
            [key for key in (expanded or "").split(",") if key],
            GraphHelpers(
                file_id=_code_file_id,
                ensure_file=_ensure_entity_file_node,
                doc_node_id=_document_node_id,
                doc_node=_doc_node,
                append_code_dependencies=_append_code_dependencies,
            ),
        )
        result["focus_source_id"] = focus_source_id
        result["graph_revision"] = f"proj:{project_id}:overview:groups"
        result["has_more"] = False
        result["next_cursor"] = None
        _attach_graph_analysis_status(db, result["nodes"])
        return result

    code_graph = _append_overview_code_dependencies(
        db, nodes, edges, project_id, exposed_project_ids, limit
    )

    append_insight_graph(
        db,
        [project_id] if project_id else exposed_project_ids,
        nodes,
        edges,
        _ensure_entity_file_node,
        _doc_node,
    )
    preserved_node_ids.update(nid for nid in nodes if nid.startswith("insight:"))
    degree = overview_degrees(nodes, edges, code_graph.degree)
    result = _capped_overview(
        nodes,
        edges,
        include_isolated=include_isolated,
        preserved_node_ids=preserved_node_ids,
        limit=limit,
        min_per_kind=min_per_kind,
        focus_source_id=focus_source_id,
    )
    # Gesamtzahl der Verbindungen; das Frontend zeigt die Differenz zu den gelieferten Kanten an.
    for node in result["nodes"]:
        node["degree"] = degree.get(node["id"], 0)
    result["focus_source_id"] = focus_source_id
    # `edges_sampled` trennt die Auswahl der Code-Beziehungen (Grundgerüst) von der Knotenkappung:
    # Alle Knoten sind da, nur nicht alle ihre Kanten -- das darf nicht als "n von n Knoten" wirken.
    result["edges_sampled"] = code_graph.backbone
    if code_graph.backbone:
        result["truncated"] = True
    result["graph_revision"] = f"proj:{project_id or 'global'}:overview"
    result["has_more"] = result.get("truncated", False)
    result["next_cursor"] = None
    _attach_graph_analysis_status(db, result["nodes"])
    return result


@router.get("/overview")
def get_graph_overview(
    project_id: Optional[int] = None,
    status: str = "approved",
    group_by: Optional[str] = Query(None),
    limit: Optional[int] = Query(None, ge=1),
    cursor: Optional[str] = Query(None),
    include_isolated: bool = Query(False),
    focus_source_id: Optional[int] = None,
    min_per_kind: int = Query(3, ge=0, le=20),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Alias for GET /graph with explicit overview query parameters (O-298)."""
    return get_graph(
        project_id=project_id,
        status=status,
        include_isolated=include_isolated,
        limit=limit,
        cursor=cursor,
        focus_source_id=focus_source_id,
        min_per_kind=min_per_kind,
        db=db,
        user=user,
    )


def _capped_overview(
    nodes: dict[str, dict],
    edges: list[dict],
    include_isolated: bool = False,
    preserved_node_ids: Optional[set[str]] = None,
    limit: Optional[int] = None,
    min_per_kind: int = 0,
    focus_source_id: Optional[int] = None,
) -> dict:
    """O-053 / O-285 / O-298: Harter Deckel für die Übersicht mit Erhalt aller Beziehungsklassen.
    O-285: Isolierte Knoten (Grad 0) werden standardmäßig vor dem Capping gefiltert
    (include_isolated=False), sodass das KNOWLEDGE_GRAPH_OVERVIEW_MAX_NODES-Budget
    ausschließlich für das vernetzte Beziehungsgeflecht genutzt wird.
    O-298: Dokumentierte Entities und Knowledge-Link-Endpunkte werden vor beliebigen
    Code-Knoten geschützt, damit keine Beziehungsklassen durch Capping verloren gehen.
    """
    degree = compute_degree(nodes, edges)

    if not include_isolated:
        nodes = {
            nid: node
            for nid, node in nodes.items()
            if degree[nid] > 0 or node.get("type") == "insight" or node.get("web_entry")
        }

    total_nodes = len(nodes)
    total_edges = len(edges)
    max_nodes = overview_node_limit(limit)
    if total_nodes <= max_nodes:
        return {
            "nodes": list(nodes.values()),
            "edges": edges,
            "truncated": False,
            "total_nodes": total_nodes,
            "total_edges": total_edges,
        }

    kept_ids = set(
        select_overview_nodes(
            nodes,
            edges,
            degree,
            max_nodes,
            preserved_node_ids=preserved_node_ids,
            min_per_kind=min_per_kind,
            focus_source_id=focus_source_id,
        )
    )
    kept_nodes = [n for nid, n in nodes.items() if nid in kept_ids]
    kept_edges = [
        e
        for e in edges
        if (e["source"] if isinstance(e["source"], str) else e["source"]["id"]) in kept_ids
        and (e["target"] if isinstance(e["target"], str) else e["target"]["id"]) in kept_ids
    ]
    return {
        "nodes": kept_nodes,
        "edges": kept_edges,
        "truncated": True,
        "total_nodes": total_nodes,
        "total_edges": total_edges,
    }


@router.get("/neighborhood")
def get_graph_neighborhood(
    node_id: str = Query(
        ..., description="Graph node ID (e.g. 'entity:123', '123', or 'doc:Runbook.md')"
    ),
    project_id: Optional[int] = Query(None, description="Project ID"),
    relationships: Optional[str] = Query(
        None, description="Comma-separated relationship types: code_dependency, documented, manual"
    ),
    status: str = Query("approved"),
    direction: str = Query("both", pattern="^(incoming|outgoing|both)$"),
    hops: int = Query(1, ge=1, le=5),
    limit: int = Query(150, ge=1, le=500),
    cursor: Optional[str] = Query(None, description="Pagination cursor for neighborhood expansion"),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """O-298: Cursorbasierte Ein-Hop-Nachbarschaft für Code-Entities und Dokumentknoten.
    Erlaubt die schrittweise Erweiterung (has_more, next_cursor) ohne Vollmaterialisierung.
    """
    if not isinstance(limit, int):
        limit = 150
    if direction not in {"incoming", "outgoing", "both"}:
        direction = "both"
    if not isinstance(hops, int):
        hops = 1
    if not isinstance(cursor, str):
        cursor = None
    if not isinstance(relationships, str):
        relationships = None
    if not isinstance(status, str):
        status = "approved"

    visible_project_ids = get_visible_project_ids(user, db)
    team_ids = get_visible_team_ids(user, db)
    offset = int(cursor) if (cursor and cursor.isdigit()) else 0
    allowed_rels = (
        {r.strip() for r in relationships.split(",") if r.strip()}
        if relationships
        else {"code_dependency", "documented", "manual"}
    )
    request = NeighborhoodRequest(
        project_id=project_id,
        allowed_rels=allowed_rels,
        status=status,
        direction=direction,
        limit=limit,
        offset=offset,
    )

    if node_id.startswith("doc:") or node_id.startswith("document:"):
        return document_neighborhood(db, user, node_id, request, (team_ids, visible_project_ids))
    if node_id.startswith("file:"):
        return file_neighborhood(db, user, node_id, request, (team_ids, visible_project_ids))
    # Alte Entity-URLs zeigen auf ihre Datei: die API liefert nie Code-Objekt-Knoten.
    if node_id.startswith("entity:") or node_id.isdigit():
        raw_entity_id = node_id[len("entity:") :] if node_id.startswith("entity:") else node_id
        try:
            entity_id = int(raw_entity_id)
        except ValueError:
            raise HTTPException(status_code=400, detail=f"Ungültige entity ID in {node_id}")
        entity = db.query(CodeEntity).filter(CodeEntity.id == entity_id).first()
        if not entity:
            raise HTTPException(status_code=404, detail="Datei nicht gefunden")
        return get_graph_neighborhood(
            node_id=_code_file_id(entity.project_id, entity.source_id, entity.file_path),
            project_id=project_id,
            relationships=relationships,
            status=status,
            direction=direction,
            hops=hops,
            limit=limit,
            cursor=cursor,
            db=db,
            user=user,
        )
    raise HTTPException(status_code=400, detail=f"Ungültige node_id: {node_id}")


@router.get("/locate")
def locate_in_groups(
    project_id: int = Query(..., ge=1),
    entity_id: Optional[int] = Query(None),
    file_path: Optional[str] = Query(None),
    source_id: Optional[int] = Query(None),
    chunk_id: Optional[int] = Query(None),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Wo ein Fokusobjekt in der gruppierten Übersicht steckt: Knoten-ID und die Gruppen von oben
    nach unten, die das Frontend nacheinander aufklappt, um es zu zeigen."""
    proj = db.query(Project).filter(Project.id == project_id).first()
    if not proj:
        raise HTTPException(status_code=404, detail="Projekt nicht gefunden")
    assert_team_visible(proj.team_id, user, db, "Projekt nicht gefunden")
    assert_project_visible(project_id, user, db)

    chunk = None
    if chunk_id is not None:
        chunk = (
            db.query(DocumentChunk)
            .filter(DocumentChunk.id == chunk_id, DocumentChunk.project_id == project_id)
            .first()
        )
        if not chunk:
            raise HTTPException(status_code=404, detail="Dokument nicht gefunden")
    elif file_path and entity_id is None:
        has_code = (
            db.query(CodeEntity.id)
            .filter(CodeEntity.project_id == project_id, CodeEntity.file_path == file_path)
            .first()
        )
        if has_code is None:
            # Dokumente kommen aus anderen Ansichten oft nur mit Pfad oder Schlüssel an
            # (Jira: Ticketschlüssel, Confluence: Seiten-ID, Dateien: Pfad).
            chunk = (
                db.query(DocumentChunk)
                .filter(
                    DocumentChunk.project_id == project_id,
                    or_(
                        DocumentChunk.file_path == file_path,
                        DocumentChunk.metadata_json["issue_key"].as_string() == file_path,
                        DocumentChunk.metadata_json["page_id"].as_string() == file_path,
                        DocumentChunk.metadata_json["url"].as_string() == file_path,
                        DocumentChunk.metadata_json["title"].as_string() == file_path,
                    ),
                )
                .order_by(DocumentChunk.id)
                .first()
            )
    if chunk is not None:
        meta = chunk.metadata_json or {}
        node_id = _document_node_id(
            meta.get("title") or chunk.file_path, meta.get("source_type"), meta.get("url"), chunk
        )
        return {
            "node_id": node_id,
            "label": meta.get("title") or chunk.file_path,
            "group_path": group_path(db, project_id, locate_topic_document(db, project_id, chunk)),
        }

    if entity_id is not None:
        entity = (
            db.query(CodeEntity)
            .filter(CodeEntity.id == entity_id, CodeEntity.project_id == project_id)
            .first()
        )
        if not entity:
            raise HTTPException(status_code=404, detail="Element nicht gefunden")
        file_path, source_id = entity.file_path, entity.source_id
    if not file_path:
        raise HTTPException(status_code=422, detail="entity_id, file_path oder chunk_id angeben")
    leaf = locate_file(db, project_id, file_path, source_id)
    if leaf is not None and source_id is None:
        source_id = db.execute(
            text(
                "SELECT file_source_id FROM code_file_group_members "
                "WHERE project_id = :p AND file_path = :path AND group_key = :key LIMIT 1"
            ),
            {"p": project_id, "path": file_path, "key": leaf},
        ).scalar()
    return {
        "node_id": _code_file_id(project_id, source_id, file_path),
        "label": file_path.rsplit("/", 1)[-1],
        "group_path": group_path(db, project_id, leaf),
    }


@router.get("/focus")
def get_graph_focus(
    project_id: int,
    entity_id: int,
    status: str = "approved",
    direction: str = Query("both", pattern="^(incoming|outgoing|both)$"),
    hops: int = Query(1, ge=1, le=5),
    limit: int = Query(500, ge=1, le=1000),
    cursor: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Compatibility endpoint: resolve an entity ID and focus its source file."""
    if not isinstance(limit, int):
        limit = 500
    if not isinstance(cursor, str):
        cursor = None
    if not isinstance(status, str):
        status = "approved"
    entity = (
        db.query(CodeEntity)
        .filter(CodeEntity.id == entity_id, CodeEntity.project_id == project_id)
        .first()
    )
    if not entity:
        raise HTTPException(status_code=404, detail="Code-Datei nicht gefunden")
    return get_graph_neighborhood(
        node_id=_code_file_id(entity.project_id, entity.source_id, entity.file_path),
        project_id=project_id,
        status=status,
        direction=direction,
        hops=hops,
        limit=limit,
        cursor=cursor,
        db=db,
        user=user,
    )


@router.get("/export")
def export_graph(
    format: str = Query(..., pattern="^(csv|graphml)$"),
    project_id: Optional[int] = None,
    status: str = "approved",
    include_isolated: bool = Query(
        False, description="Whether to include degree-0 isolated nodes in the export"
    ),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Neutraler CSV-/GraphML-Export des Wissensgraphen (O-034), analog zu
    /callgraph/export -- anders als /export/neo4j (Cypher, an Neo4j gebunden)
    ist das Ergebnis in jedem generischen Graph-Werkzeug importierbar."""
    graph = get_graph(
        project_id=project_id,
        status=status,
        include_isolated=include_isolated,
        db=db,
        user=user,
    )
    nodes = graph["nodes"]
    edges = graph["edges"]

    if format == "csv":
        out = io.StringIO()
        writer = csv.writer(out)
        writer.writerow(["source", "target", "link_type", "score", "context", "direction"])
        for edge in edges:
            writer.writerow(
                [
                    edge["source"],
                    edge["target"],
                    edge["link_type"],
                    edge["score"] if edge.get("score") is not None else "",
                    edge.get("context") or "",
                    edge.get("direction") or "undirected",
                ]
            )
        return Response(
            out.getvalue(),
            media_type="text/csv",
            headers={"Content-Disposition": "attachment; filename=knowledge_graph.csv"},
        )

    root = Element("graphml", xmlns="http://graphml.graphdrawing.org/xmlns")
    xml_graph = SubElement(root, "graph", edgedefault="directed")
    for node in nodes:
        xml_node = SubElement(xml_graph, "node", id=str(node["id"]))
        SubElement(xml_node, "data", key="label").text = node["label"]
        SubElement(xml_node, "data", key="type").text = node["type"]
        if node.get("entity_type"):
            SubElement(xml_node, "data", key="entity_type").text = node["entity_type"]
    for edge in edges:
        is_directed = (edge.get("direction") or "undirected") in ("directed", "bidirectional")
        xml_edge = SubElement(
            xml_graph,
            "edge",
            id=str(edge["id"]),
            source=str(edge["source"]),
            target=str(edge["target"]),
            directed="true" if is_directed else "false",
        )
        SubElement(xml_edge, "data", key="link_type").text = edge["link_type"]
        if edge.get("score") is not None:
            SubElement(xml_edge, "data", key="score").text = str(edge["score"])
        SubElement(xml_edge, "data", key="direction").text = edge.get("direction") or "undirected"
    return Response(
        tostring(root, encoding="unicode"),
        media_type="application/graphml+xml",
        headers={"Content-Disposition": "attachment; filename=knowledge_graph.graphml"},
    )


@router.get("/export/neo4j")
def export_neo4j_cypher(
    project_id: Optional[int] = None,
    status: str = "approved",
    include_isolated: bool = Query(
        False, description="Whether to include degree-0 isolated nodes in the export"
    ),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    graph = get_graph(
        project_id=project_id,
        status=status,
        include_isolated=include_isolated,
        db=db,
        user=user,
    )
    nodes = graph["nodes"]
    edges = graph["edges"]

    lines: list[str] = [
        "// Codena Knowledge Graph — Neo4j Cypher import",
        f"// Nodes: {len(nodes)}  Edges: {len(edges)}",
        "// Run in Neo4j Browser or cypher-shell",
        "",
    ]

    for n in nodes:
        label = "Entity" if n["type"] == "entity" else "Document"
        props: dict = {"id": n["id"], "label": n["label"]}
        if n.get("source_type"):
            props["source_type"] = n["source_type"]
        if n.get("entity_type"):
            props["entity_type"] = n["entity_type"]
        if n.get("file_path"):
            props["file_path"] = n["file_path"]
        if n.get("url"):
            props["url"] = n["url"]
        prop_str = ", ".join(f"{k}: {repr(v)}" for k, v in props.items())
        lines.append(f"MERGE (n_{_safe_id(n['id'])}:{label} {{{prop_str}}});")

    lines.append("")

    for e in edges:
        src_id = e["source"] if isinstance(e["source"], str) else e["source"]["id"]
        tgt_id = e["target"] if isinstance(e["target"], str) else e["target"]["id"]
        rel = e["link_type"].upper().replace("-", "_")
        score_prop = f" {{score: {round(e['score'], 4)}}}" if e.get("score") is not None else ""
        direction = e.get("direction") or "undirected"
        if direction in ("undirected", "bidirectional"):
            lines.append(
                f"MATCH (a {{id: {repr(src_id)}}}), (b {{id: {repr(tgt_id)}}})"
                f" MERGE (a)-[:{rel}{score_prop}]->(b)"
                f" MERGE (b)-[:{rel}{score_prop}]->(a);"
            )
        else:
            lines.append(
                f"MATCH (a {{id: {repr(src_id)}}}), (b {{id: {repr(tgt_id)}}})"
                f" MERGE (a)-[:{rel}{score_prop}]->(b);"
            )

    return {"cypher": "\n".join(lines), "node_count": len(nodes), "edge_count": len(edges)}


def _safe_id(raw: str) -> str:
    return "".join(c if c.isalnum() else "_" for c in raw)
