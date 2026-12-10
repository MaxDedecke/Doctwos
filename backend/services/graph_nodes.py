"""Knoten- und Kantenbausteine des Wissensgraphen.

Gemeinsam genutzt von der Übersicht (`api/graph.py`) und der Nachbarschaft
(`services/graph_neighborhood.py`). Code erscheint im Graphen nur als Datei-Knoten;
Parser-Entities bleiben Belege an Knoten und Kanten.
"""

from bisect import insort
from functools import lru_cache
from typing import Optional
from urllib.parse import quote

from sqlalchemy.orm import Session

from codena_models.database import (
    CodeEdge,
    CodeEntity,
    DocumentChunk,
    EntityDocLink,
    KnowledgeLink,
    KnowledgeSource,
    Project,
)
from core.analysis_status import load_analysis_status
from core.projects import (
    is_document_chunk_code_visible_in_context,
    is_project_code_visible_in_context,
)
from services.web_documents import is_web_source


@lru_cache(maxsize=65536)
def _code_file_id(project_id: Optional[int], source_id: Optional[int], file_path: str) -> str:
    """Stable knowledge-graph identity for a source file."""
    return f"file:{project_id or 'global'}:{source_id or 'none'}:{quote(file_path, safe='')}"


def _code_file_node(
    project_id: Optional[int],
    source_id: Optional[int],
    file_path: str,
    entities: Optional[list[CodeEntity]] = None,
) -> dict:
    entities = entities or []
    languages = sorted(
        {
            str((entity.meta_json or {}).get("language"))
            for entity in entities
            if (entity.meta_json or {}).get("language")
        }
    )
    return {
        "id": _code_file_id(project_id, source_id, file_path),
        "type": "code_file",
        "label": file_path,
        "file_path": file_path,
        "project_id": project_id,
        "source_type": "Git",
        "url": None,
        "source_id": source_id,
        "language": languages[0] if len(languages) == 1 else None,
        # Keep parser entities as drill-down evidence, never as graph nodes.
        "entity_ids": [entity.id for entity in entities],
    }


def _entity_file_node(entity: CodeEntity) -> dict:
    return _code_file_node(entity.project_id, entity.source_id, entity.file_path, [entity])


def _ensure_entity_file_node(nodes: dict[str, dict], entity: CodeEntity) -> str:
    node_id = _code_file_id(entity.project_id, entity.source_id, entity.file_path)
    node = nodes.get(node_id)
    if node is None:
        nodes[node_id] = _entity_file_node(entity)
        return node_id
    ids = node.setdefault("entity_ids", [])
    if entity.id not in ids:
        insort(ids, entity.id)
    return node_id


def _document_resource_type(
    source_type: Optional[str], title: str, metadata: Optional[dict] = None
) -> str:
    source = (source_type or "").strip().lower()
    metadata = metadata or {}
    if source == "confluence":
        return "confluence_attachment" if metadata.get("attachment_filename") else "confluence_page"
    if source == "notion":
        return "notion_page"
    if source == "jira":
        return "jira_issue"
    if title.lower().endswith(".pdf"):
        return "pdf_document"
    # Jedes weitere Web-System (GitLab Issues, ServiceNow …): ein Eintrag, keine Datei.
    if is_web_source(source_type):
        return "web_entry"
    return "document"


def _document_node_id(
    title: str,
    source_type: Optional[str],
    url: Optional[str],
    chunk: Optional[DocumentChunk] = None,
) -> str:
    """Identify a source-native resource (page/issue/file), not a chunk title."""
    metadata = chunk.metadata_json if chunk and isinstance(chunk.metadata_json, dict) else {}
    resource_key = (
        metadata.get("attachment_filename")
        and f"{metadata.get('page_id', '')}/attachment/{metadata['attachment_filename']}"
    ) or (
        metadata.get("page_id")
        or metadata.get("notion_page_id")
        or metadata.get("issue_key")
        or metadata.get("id")
        or (url or metadata.get("url"))
        or (chunk.file_path if chunk else None)
        or title
    )
    source_key = chunk.source_id if chunk and chunk.source_id is not None else "none"
    return f"doc:{source_key}:{quote(str(resource_key), safe='')}"


def _attach_graph_analysis_status(db: Session, nodes: list[dict]) -> None:
    """Expose file-level parser limitations on knowledge-graph code nodes."""
    status_by_key = load_analysis_status(
        db,
        {
            (node.get("source_id"), node.get("file_path"))
            for node in nodes
            if node.get("type") == "code_file"
        },
    )
    for node in nodes:
        info = status_by_key.get((node.get("source_id"), node.get("file_path")))
        if info:
            node["analysis_status"] = info["status"]
            node["analysis_reasons"] = info["reasons"]


def _doc_node(
    title: str,
    source_type: Optional[str],
    url: Optional[str],
    chunk: Optional[DocumentChunk] = None,
) -> dict:
    """Creates a graph node format for an external knowledge document.

    `chunk` carries the metadata_json und den echten file_path (der `#<suffix>`-Teil
    des storage_key wird hier abgeschnitten), damit das Frontend die Datei öffnen kann.
    """
    meta = (chunk.metadata_json or {}) if chunk else {}
    source_type = meta.get("source_type") or source_type
    url = meta.get("url") or url
    file_path = chunk.file_path.split("#")[0] if (chunk and chunk.file_path) else None
    return {
        "id": _document_node_id(title, source_type, url, chunk),
        "type": "document",
        "label": title,
        "source_type": source_type,
        "resource_type": _document_resource_type(source_type, title, meta),
        "resource_id": (
            f"{meta.get('page_id', '')}/attachment/{meta['attachment_filename']}"
            if meta.get("attachment_filename")
            else meta.get("page_id")
            or meta.get("notion_page_id")
            or meta.get("issue_key")
            or meta.get("id")
        ),
        "url": url,
        "file_path": file_path,
        "source_id": chunk.source_id if chunk else None,
        "project_id": chunk.project_id if chunk else None,
    }


def _document_locator(chunk: Optional[DocumentChunk], document_url: Optional[str]) -> dict:
    """Serialize the exact evidence location carried by an EntityDocLink."""
    if not chunk:
        return {
            "chunk_id": None,
            "document_file_path": None,
            "document_source_id": None,
            "document_start_line": None,
            "document_end_line": None,
            "document_page": None,
            "document_section": None,
            "document_url_anchor": None,
            "document_url": document_url,
        }
    metadata = chunk.metadata_json if isinstance(chunk.metadata_json, dict) else {}
    return {
        "chunk_id": chunk.id,
        "document_file_path": chunk.file_path,
        "document_source_id": chunk.source_id,
        "document_start_line": chunk.start_line,
        "document_end_line": chunk.end_line,
        "document_page": metadata.get("page"),
        "document_section": metadata.get("section"),
        "document_url_anchor": metadata.get("url_anchor") or metadata.get("anchor"),
        "document_url": document_url or metadata.get("url"),
    }


def _append_code_dependencies(
    nodes: dict[str, dict],
    edges: list[dict],
    code_edges: list[CodeEdge],
    entities: dict[int, CodeEntity],
    totals: Optional[dict[tuple[str, str], tuple[int, list[str]]]] = None,
) -> None:
    """Project parser relationships onto files, keeping element names as evidence.

    `totals` gives count and types of all relationships per file pair when `code_edges` are
    only sample evidence for it (overview backbone).
    """
    grouped: dict[tuple[str, str], dict] = {}
    for code_edge in code_edges:
        source_entity = entities.get(code_edge.src_entity_id)
        if not source_entity:
            continue
        target_entity = entities.get(code_edge.dst_entity_id) if code_edge.dst_entity_id else None
        # Unresolved names have no concrete destination file, and same-file calls
        # belong in the Process View rather than as self-loops in this graph.
        if not target_entity or (
            source_entity.project_id == target_entity.project_id
            and source_entity.source_id == target_entity.source_id
            and source_entity.file_path == target_entity.file_path
        ):
            continue
        source_id = _ensure_entity_file_node(nodes, source_entity)
        target_id = _ensure_entity_file_node(nodes, target_entity)
        bucket = grouped.setdefault(
            (source_id, target_id),
            {
                "types": set(),
                "evidence": [],
                "target_evidence": [],
                "edge_ids": [],
                "references": [],
            },
        )
        bucket["types"].add(code_edge.type)
        bucket["edge_ids"].append(code_edge.id)
        bucket["evidence"].append(source_entity.qualified_name or source_entity.name)
        bucket["target_evidence"].append(target_entity.qualified_name or target_entity.name)
        if len(bucket["references"]) < 5:
            bucket["references"].append(
                {
                    "edge_id": code_edge.id,
                    "project_id": source_entity.project_id,
                    "source_id": source_entity.source_id,
                    "file_path": source_entity.file_path,
                    "start_line": code_edge.src_start_line,
                    "end_line": code_edge.src_end_line,
                    "resolution": code_edge.resolution,
                }
            )

    for (source_id, target_id), bucket in grouped.items():
        edge_count, edge_types = (totals or {}).get(
            (source_id, target_id), (len(bucket["edge_ids"]), sorted(bucket["types"]))
        )
        examples = sorted(set(bucket["evidence"]))[:5]
        targets = sorted(set(bucket["target_evidence"]))[:5]
        reason = f"{', '.join(edge_types)}-Beziehung"
        if examples:
            reason += f": {', '.join(examples)}"
        if targets:
            reason += f" → {', '.join(targets)}"
        edges.append(
            {
                "id": f"code-files:{source_id}:{target_id}",
                "source": source_id,
                "target": target_id,
                "link_type": "code_dependency",
                "relation_type": "code_dependency",
                "direction": "directed",
                "score": None,
                "context": reason,
                "meta": {
                    "edge_count": edge_count,
                    "edge_types": edge_types,
                    "evidence": examples,
                    "target_evidence": targets,
                    "references": bucket["references"],
                },
            }
        )


def _is_project_visible(
    project_id: Optional[int],
    team_ids: Optional[list[int]],
    project_ids: Optional[list[int]],
    db: Session,
) -> bool:
    if project_id is None:
        return True
    if team_ids is None:
        return True
    proj = db.query(Project).filter(Project.id == project_id).first()
    return proj is not None and proj.team_id in team_ids and project_id in (project_ids or [])


def _is_source_visible(
    source_id: Optional[int],
    team_ids: Optional[list[int]],
    project_ids: Optional[list[int]],
    db: Session,
) -> bool:
    if source_id is None:
        return True
    if team_ids is None:
        return True
    source = db.query(KnowledgeSource).filter(KnowledgeSource.id == source_id).first()
    return (
        source is not None
        and source.team_id in team_ids
        and (source.project_id is None or source.project_id in (project_ids or []))
    )


def _side_node_id(
    nodes: dict,
    db: Session,
    side_type: str,
    entity_id: Optional[int],
    chunk_id: Optional[int],
    title: str,
    source_type: Optional[str],
    url: Optional[str],
) -> Optional[str]:
    """Resolves one side of a generic KnowledgeLink ('entity' | 'document') into a graph node,
    inserting it into `nodes` if not already present, and returns its node id."""
    if side_type == "entity" and entity_id is not None:
        entity = db.query(CodeEntity).filter(CodeEntity.id == entity_id).first()
        if not entity:
            return None
        return _ensure_entity_file_node(nodes, entity)
    chunk = (
        db.query(DocumentChunk).filter(DocumentChunk.id == chunk_id).first() if chunk_id else None
    )
    nid = _document_node_id(title, source_type, url, chunk)
    nodes.setdefault(nid, _doc_node(title, source_type, url, chunk))
    return nid


def _is_side_visible(
    source_type: str,
    entity_id: Optional[int],
    chunk_id: Optional[int],
    team_ids: Optional[list[int]],
    project_ids: Optional[list[int]],
    db: Session,
    requesting_project_id: Optional[int] = None,
) -> bool:
    if source_type == "entity" and entity_id is not None:
        ent = db.query(CodeEntity).filter(CodeEntity.id == entity_id).first()
        if not ent:
            return False
        if (
            requesting_project_id is not None
            and ent.project_id is not None
            and ent.project_id != requesting_project_id
        ):
            return False
        # Team-Sichtbarkeit ist die Basis; Code-Analyse-Objekte (Entities) brauchen
        # außerhalb ihres eigenen Projekt-Kontexts zusätzlich das explizite Opt-in
        # expose_code_analysis_globally (siehe core/projects.py).
        return (
            _is_project_visible(ent.project_id, team_ids, project_ids, db)
            and _is_source_visible(ent.source_id, team_ids, project_ids, db)
            and is_project_code_visible_in_context(ent.project_id, requesting_project_id, db)
        )
    elif source_type == "document" and chunk_id is not None:
        chunk = db.query(DocumentChunk).filter(DocumentChunk.id == chunk_id).first()
        if not chunk:
            return False
        # "Allgemein" zeigt nur wirklich globale Dokumente. Projektgebundene
        # PDFs/Confluence-/Jira-Chunks dürfen dort nicht über eine KnowledgeLink-
        # Kante wieder in den Graphen gelangen.
        if requesting_project_id is None and chunk.project_id is not None:
            return False
        if (
            requesting_project_id is not None
            and chunk.project_id is not None
            and chunk.project_id != requesting_project_id
        ):
            return False
        return (
            _is_project_visible(chunk.project_id, team_ids, project_ids, db)
            and _is_source_visible(chunk.source_id, team_ids, project_ids, db)
            and is_document_chunk_code_visible_in_context(chunk, requesting_project_id, db)
        )
    if team_ids is None:
        return True
    return True


def documented_edge(
    link: EntityDocLink,
    entity: CodeEntity,
    source: str,
    target: str,
    chunk: Optional[DocumentChunk],
) -> dict:
    """Kante „Dokument erklärt Code-Datei“; die Parser-Entität bleibt als Beleg an der Kante."""
    return {
        "id": f"edl:{link.id}",
        "source": source,
        "target": target,
        "link_type": link.link_type,
        "relation_type": "documented",
        "direction": "directed",
        "score": link.score,
        "context": link.context or f"Dokumentiert {entity.qualified_name or entity.name}.",
        "code_file_path": entity.file_path,
        "code_entity_id": entity.id,
        "code_entity_name": entity.qualified_name or entity.name,
        "code_entity_type": entity.type,
        "code_start_line": entity.start_line,
        **_document_locator(chunk, link.doc_url),
    }


def link_side(link: KnowledgeLink, side: str) -> tuple:
    """Eine Seite ('a' | 'b') einer KnowledgeLink in der Reihenfolge von `_side_node_id`."""
    return (
        getattr(link, f"source_{side}_type"),
        getattr(link, f"source_{side}_entity_id"),
        getattr(link, f"source_{side}_chunk_id"),
        getattr(link, f"source_{side}_title"),
        getattr(link, f"source_{side}_source_type"),
        getattr(link, f"source_{side}_url"),
    )
