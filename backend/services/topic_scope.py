"""Themen als Abrufgrenze und Klassifizierung im Chat (DRV-Abgleich S3).

Ein gewähltes Thema schließt seine Unterthemen ein. Es grenzt Dokumente nur ein, wenn es Dokumente enthält
(Seiten, Wissensquellen, Projekte), und Code nur, wenn es Code enthält (Code-Elemente, Repositories, Projekte):
Ein reines Dokumenttyp-Thema wie „Urteil“ filtert die Doku, nicht den Code.

Dieselben Mitgliedschaften beschriften gefundene Abschnitte mit ihren Themen, damit das Modell den Dokumenttyp
einer Quelle kennt („Thema: Urteile“). Seite und Unterseiten erkennt der Dienst über den Index-Schlüssel und den
Seitenbaum (``ancestors``), nicht über Titelpräfixe.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable, Optional

from sqlalchemy import and_, cast, false, not_, or_, true
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Session

from codena_models.database import CodeEntity, DocumentChunk, KnowledgeSource, Topic, TopicNode

MAX_LABELS_PER_CHUNK = 3


@dataclass(frozen=True)
class PageRef:
    source_id: int
    key: str
    title: Optional[str]
    include_children: bool


@dataclass
class _Members:
    projects: set[int] = field(default_factory=set)
    repo_projects: set[int] = field(default_factory=set)
    sources: set[int] = field(default_factory=set)
    pages: list[PageRef] = field(default_factory=list)
    code_files: set[tuple[Optional[int], Optional[int], str]] = field(default_factory=set)


def visible_topics(db: Session, project_id: Optional[int]) -> list[Topic]:
    """Themen eines Projekts und die projektlosen (globalen) Themen."""
    query = db.query(Topic)
    if project_id is not None:
        query = query.filter(or_(Topic.project_id == project_id, Topic.project_id.is_(None)))
    else:
        query = query.filter(Topic.project_id.is_(None))
    return query.all()


def with_descendants(topics: Iterable[Topic], ids: Iterable[int]) -> set[int]:
    children: dict[Optional[int], list[int]] = {}
    for topic in topics:
        children.setdefault(topic.parent_id, []).append(topic.id)
    known = {topic.id for topic in topics}
    found: set[int] = set()
    pending = [topic_id for topic_id in ids if topic_id in known]
    while pending:
        current = pending.pop()
        if current in found:
            continue
        found.add(current)
        pending.extend(children.get(current, []))
    return found


def topic_path(topics_by_id: dict[int, Topic], topic_id: int) -> str:
    """„Eltern / Kind“; Zyklen in Altdaten brechen ab, statt endlos zu laufen."""
    names, seen, current = [], set(), topics_by_id.get(topic_id)
    while current is not None and current.id not in seen:
        seen.add(current.id)
        names.append(current.name)
        current = topics_by_id.get(current.parent_id) if current.parent_id else None
    return " / ".join(reversed(names))


def page_ref(node: TopicNode) -> Optional[PageRef]:
    meta = node.node_meta or {}
    source_id, key = meta.get("source_id"), meta.get("file_path")
    if not source_id or not key:
        return None
    return PageRef(int(source_id), str(key), meta.get("title"), bool(meta.get("include_children")))


def _collect(db: Session, nodes: Iterable[TopicNode]) -> _Members:
    members = _Members()
    entity_ids = []
    for node in nodes:
        if node.node_type == "project":
            members.projects.add(node.node_id)
        elif node.node_type == "repository":
            members.repo_projects.add(node.node_id)
        elif node.node_type == "knowledge_source":
            members.sources.add(node.node_id)
        elif node.node_type == "entity":
            entity_ids.append(node.node_id)
        elif node.node_type == "document":
            ref = page_ref(node)
            if ref is not None:
                members.pages.append(ref)
    if entity_ids:
        for project_id, source_id, file_path in db.query(
            CodeEntity.project_id, CodeEntity.source_id, CodeEntity.file_path
        ).filter(CodeEntity.id.in_(entity_ids)):
            if file_path:
                members.code_files.add((project_id, source_id, file_path))
    return members


def _git_source_ids(db: Session) -> set[int]:
    return {row[0] for row in db.query(KnowledgeSource.id).filter(KnowledgeSource.type == "Git")}


def _is_page_chunk(file_path: str, key: str) -> bool:
    return file_path == key or file_path.startswith((f"{key}#", f"{key}/attachments/"))


def _page_matches(chunk: DocumentChunk, ref: PageRef) -> bool:
    if chunk.source_id != ref.source_id:
        return False
    if _is_page_chunk(chunk.file_path or "", ref.key):
        return True
    ancestors = (chunk.metadata_json or {}).get("ancestors") or []
    return bool(ref.include_children and ref.title and ref.title in ancestors)


def _page_clause(ref: PageRef):
    path = DocumentChunk.file_path
    own = or_(
        path == ref.key,
        path.startswith(f"{ref.key}#", autoescape=True),
        path.startswith(f"{ref.key}/attachments/", autoescape=True),
    )
    if ref.include_children and ref.title:
        own = or_(own, cast(DocumentChunk.metadata_json, JSONB)["ancestors"].contains([ref.title]))
    return and_(DocumentChunk.source_id == ref.source_id, own)


def _code_file_clause(project_id, source_id, file_path):
    owner = (
        DocumentChunk.source_id == source_id
        if source_id
        else and_(DocumentChunk.source_id.is_(None), DocumentChunk.project_id == project_id)
    )
    return and_(
        owner,
        or_(
            DocumentChunk.file_path == file_path,
            DocumentChunk.file_path.startswith(f"{file_path}#", autoescape=True),
        ),
    )


@dataclass
class TopicScope:
    names: list[str]
    members: _Members
    git_source_ids: set[int]

    @property
    def _doc_sources(self) -> set[int]:
        return self.members.sources - self.git_source_ids

    @property
    def _code_sources(self) -> set[int]:
        return self.members.sources & self.git_source_ids

    @property
    def limits_documents(self) -> bool:
        m = self.members
        return bool(m.projects or self._doc_sources or m.pages)

    @property
    def limits_code(self) -> bool:
        m = self.members
        return bool(m.projects or m.repo_projects or self._code_sources or m.code_files)

    def _is_code(self, chunk: DocumentChunk) -> bool:
        return chunk.source_id is None or chunk.source_id in self.git_source_ids

    def clause(self):
        m = self.members
        is_code = or_(
            DocumentChunk.source_id.is_(None),
            DocumentChunk.source_id.in_(self.git_source_ids or {-1}),
        )
        doc_ok = true()
        if self.limits_documents:
            doc_ok = or_(
                DocumentChunk.project_id.in_(m.projects or {-1}),
                DocumentChunk.source_id.in_(self._doc_sources or {-1}),
                *(_page_clause(ref) for ref in m.pages),
            )
        code_ok = true()
        if self.limits_code:
            code_ok = or_(
                DocumentChunk.project_id.in_((m.projects | m.repo_projects) or {-1}),
                DocumentChunk.source_id.in_(self._code_sources or {-1}),
                *(_code_file_clause(*member) for member in m.code_files),
                false(),
            )
        return or_(and_(is_code, code_ok), and_(not_(is_code), doc_ok))

    def matches(self, chunk: DocumentChunk) -> bool:
        m = self.members
        if self._is_code(chunk):
            if not self.limits_code:
                return True
            path = (chunk.file_path or "").split("#", 1)[0]
            return (
                chunk.project_id in (m.projects | m.repo_projects)
                or chunk.source_id in self._code_sources
                or any(
                    path == file_path
                    and (
                        chunk.source_id == source_id
                        if source_id
                        else chunk.source_id is None and chunk.project_id == project_id
                    )
                    for project_id, source_id, file_path in m.code_files
                )
            )
        if not self.limits_documents:
            return True
        return (
            chunk.project_id in m.projects
            or chunk.source_id in self._doc_sources
            or any(_page_matches(chunk, ref) for ref in m.pages)
        )

    def prompt_note(self) -> str:
        names = ", ".join(f"„{name}“" for name in self.names)
        return (
            f"[Hinweis: Der Nutzer hat die Recherche auf das Thema {names} (mit Unterthemen) eingeschränkt. "
            "Gefundene Abschnitte stammen nur aus diesem Thema; was dort fehlt, als Lücke benennen.]\n\n"
        )


def resolve_scope(
    db: Session, project_id: Optional[int], topic_ids: Optional[Iterable[int]]
) -> Optional[TopicScope]:
    """Abrufgrenze der gewählten Themen; None, wenn keines gewählt oder sichtbar ist."""
    wanted = [int(topic_id) for topic_id in (topic_ids or [])]
    if not wanted:
        return None
    topics = visible_topics(db, project_id)
    by_id = {topic.id: topic for topic in topics}
    chosen = [topic_id for topic_id in wanted if topic_id in by_id]
    if not chosen:
        return None
    ids = with_descendants(topics, chosen)
    nodes = db.query(TopicNode).filter(TopicNode.topic_id.in_(ids)).all()
    return TopicScope(
        names=[topic_path(by_id, topic_id) for topic_id in chosen],
        members=_collect(db, nodes),
        git_source_ids=_git_source_ids(db),
    )


def topic_labels(
    db: Session,
    project_id: Optional[int],
    chunks: Iterable[DocumentChunk],
    limit: Optional[int] = MAX_LABELS_PER_CHUNK,
) -> dict[int, list[str]]:
    """Themen je Abschnitt aus Seiten-, Quellen- und Code-Mitgliedschaften (nicht aus ganzen Projekten)."""
    chunks = [chunk for chunk in chunks if chunk.id is not None]
    if not chunks:
        return {}
    topics = visible_topics(db, project_id)
    if not topics:
        return {}
    by_id = {topic.id: topic for topic in topics}
    nodes = (
        db.query(TopicNode)
        .filter(
            TopicNode.topic_id.in_(by_id),
            TopicNode.node_type.in_(("document", "knowledge_source", "entity")),
        )
        .all()
    )
    git_ids = _git_source_ids(db) if nodes else set()
    scopes: dict[int, TopicScope] = {}
    for node in nodes:
        scopes.setdefault(node.topic_id, TopicScope([], _Members(), git_ids))
    for topic_id in scopes:
        scopes[topic_id].members = _collect(
            db, [node for node in nodes if node.topic_id == topic_id]
        )
    labels: dict[int, list[str]] = {}
    for chunk in chunks:
        names = sorted(
            topic_path(by_id, topic_id)
            for topic_id, scope in scopes.items()
            if (scope.limits_code if scope._is_code(chunk) else scope.limits_documents)
            and scope.matches(chunk)
        )
        if names:
            labels[chunk.id] = names[:limit] if limit else names
    return labels


TOPICS_ATTRIBUTE = "codena_topics"


def label_topics(
    db: Session, project_id: Optional[int], chunks: list[DocumentChunk]
) -> list[DocumentChunk]:
    """Hängt die Themen je Abschnitt an (für den Kontextkopf, ``chat_context_formatting``)."""
    labels = topic_labels(db, project_id, chunks)
    for chunk in chunks:
        setattr(chunk, TOPICS_ATTRIBUTE, labels.get(chunk.id, []))
    return chunks


def document_topics(db: Session, project_id: Optional[int], source_id: int, key: str) -> list[dict]:
    """Topics einer Seite (direkt, als Unterseite oder über ihre Quelle) für Webansicht und Topic-Baum."""
    chunk = (
        db.query(DocumentChunk)
        .filter(DocumentChunk.source_id == source_id, DocumentChunk.file_path == key)
        .first()
    )
    if chunk is None:
        return []
    topics = visible_topics(db, project_id)
    by_id = {topic.id: topic for topic in topics}
    names = set(topic_labels(db, project_id, [chunk], limit=None).get(chunk.id, []))
    return [
        {
            "id": topic.id,
            "name": topic.name,
            "color": topic.color,
            "parent_id": topic.parent_id if topic.parent_id in by_id else None,
            "project_id": topic.project_id,
            "path": topic_path(by_id, topic.id),
        }
        for topic in topics
        if topic_path(by_id, topic.id) in names
    ]
