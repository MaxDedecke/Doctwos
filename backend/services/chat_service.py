"""Testable application services used by the SSE chat endpoint.

The API router deliberately owns HTTP concerns (authorization, session selection and
``StreamingResponse``).  This module owns the chat-specific transformations which do
not need FastAPI and can therefore be exercised without running the route.
"""

import logging
import os
import re
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any, Optional

from sqlalchemy import func, or_
from sqlalchemy.orm import Session

import core.config as cfg
from codena_models.database import (
    DocumentChunk,
    KnowledgeSource,
    User,
)
from services.standard_chat import stream_standard_rag_events as stream_standard_rag_events
from services.ollama_client import embed_text
from services.chat_context_formatting import chunk_header as chunk_header
from services.embedding_profile_args import embedding_kwargs
from services.topic_scope import label_topics, resolve_scope
from services.chat_code_focus import (
    _code_focus_metadata,
    _embedding_query_with_code_focus,
    _resolve_line_focus_entity as _resolve_line_focus_entity,
    build_entity_breadcrumb as build_entity_breadcrumb,
    resolve_code_focus,
)
from services.chat_retrieval_scopes import (
    ScopeSearch,
    embedding_model_filter as embedding_model_filter,
    gate_graph_neighbors as gate_graph_neighbors,
    hybrid_chunk_search as hybrid_chunk_search,
    search_everywhere,
    search_project,
    search_source,
)

from core.projects import (
    resolve_repository_id,
)
from core.teams import get_visible_team_ids

logger = logging.getLogger(__name__)


_SMALLTALK_RE = re.compile(
    r"^(?:hallo|hi|hey|moin|servus|guten morgen|guten tag|guten abend|danke|vielen dank|"
    r"ok|okay|alles klar|tsch(?:u|ü)ss|bye|auf wiedersehen|erzähl mir einen witz|"
    r"erzaehl mir einen witz)[!.?\s]*$",
    re.IGNORECASE,
)
_GRAPH_INTENT_RE = re.compile(
    r"\b(?:ablauf|ablaufdiagramm|call[ -]?flow|call[ -]?graph|aufrufkette|"
    r"abhängigkeit|abhaengigkeit|visualisier|diagramm|kanten|knoten)\b",
    re.IGNORECASE,
)
_CODE_INTENT_RE = re.compile(
    r"\b(?:code|datei|klasse|funktion|methode|zeile|skript|script|repository|repo|"
    r"projekt|build|fehler|bug|implementierung|konfiguration|config)\b",
    re.IGNORECASE,
)
_EXPLICIT_FILE_RE = re.compile(
    r"(?i)(?:[A-Za-z0-9_.-]+/)*[A-Za-z0-9_.-]+\.(?:java|cbl|cpy|xsl|xml|jcl|pom)\b"
)
_COBOL_PROGRAM_REF_RE = re.compile(r"\b([A-Z][A-Z0-9]{3,})\.(?:MAIN-PARA|[A-Z0-9-]+)\b")


@dataclass(frozen=True)
class ChatIntent:
    """Server-side policy decision made before expensive retrieval starts."""

    kind: str
    use_retrieval: bool
    use_agent: bool


def extract_explicit_file_targets(
    message: str, pinned_file: Optional[str] = None
) -> tuple[str, ...]:
    """Return the file scope explicitly requested by the user.

    A file mentioned in a question is a retrieval boundary, not merely a
    semantic-search hint.  This intentionally accepts bare filenames and the
    prevalent ``PROGRAM.PARAGRAPH`` COBOL notation as well as full paths.
    """
    targets = [pinned_file] if pinned_file else []
    targets.extend(_EXPLICIT_FILE_RE.findall(message or ""))
    targets.extend(f"{name}.cbl" for name in _COBOL_PROGRAM_REF_RE.findall(message or ""))
    normalized = []
    seen = set()
    for target in targets:
        value = str(target or "").replace("\\", "/").lstrip("./")
        if not value or value.lower() in seen:
            continue
        seen.add(value.lower())
        normalized.append(value)
    return tuple(normalized)


def _file_target_clause(targets: tuple[str, ...]):
    """Build a literal, case-insensitive path/basename predicate for chunks."""
    clauses = []
    for target in targets:
        escaped = target.lower().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        path = func.lower(DocumentChunk.file_path)
        clauses.append(or_(path == escaped, path.like(f"%/{escaped}", escape="\\")))
    return or_(*clauses) if clauses else None


def _restrict_to_file_targets(
    chunks: list[DocumentChunk], targets: tuple[str, ...]
) -> list[DocumentChunk]:
    """Keep graph-expanded chunks inside the original explicit file scope."""
    if not targets:
        return chunks
    lowered = {target.lower() for target in targets}
    return [
        chunk
        for chunk in chunks
        if (path := str(chunk.file_path or "").replace("\\", "/").lstrip("./").lower()) in lowered
        or any("/" not in target and path.endswith(f"/{target}") for target in lowered)
    ]


def classify_chat_intent(
    message: str,
    *,
    project_id: Optional[int] = None,
    pinned_file: Optional[str] = None,
    mcp_scope: bool = False,
) -> ChatIntent:
    """Choose the chat path before RAG gives the model an answer shortcut.

    Smalltalk is deliberately handled without project context or tools. For a
    selected project, the conservative default remains the agent path so that
    an ambiguous question is researched instead of answered from model memory.
    """
    normalized = re.sub(r"\s+", " ", (message or "").strip())
    if _SMALLTALK_RE.fullmatch(normalized):
        return ChatIntent("smalltalk", use_retrieval=False, use_agent=False)
    if _GRAPH_INTENT_RE.search(normalized):
        return ChatIntent("call_graph", use_retrieval=True, use_agent=bool(project_id))
    if pinned_file:
        return ChatIntent("code_question", use_retrieval=True, use_agent=bool(project_id))
    if project_id or mcp_scope:
        return ChatIntent("project_question", use_retrieval=True, use_agent=True)
    if _CODE_INTENT_RE.search(normalized):
        return ChatIntent("code_question", use_retrieval=True, use_agent=False)
    return ChatIntent("general", use_retrieval=True, use_agent=False)


@dataclass
class ChatRetrieval:
    """All context produced before an LLM provider starts streaming."""

    results: list[DocumentChunk]
    pinned_chunks: list[DocumentChunk]
    context: str
    pinned_context: str
    code_focus_status: str
    prompt: str
    resolved_repo_id: Optional[int]
    focused_source_id: Optional[int]
    multi_project_names: list[str]
    insight_sources: list[dict] = field(default_factory=list)


def _pinned_repository_id(
    db: Session, project_id: Optional[int], pinned_source_id: Optional[int], default: Optional[int]
) -> Optional[int]:
    """Eine angeheftete Git-Quelle des Projekts ersetzt das Standard-Repository."""
    if pinned_source_id:
        focused_source = (
            db.query(KnowledgeSource)
            .filter(KnowledgeSource.id == pinned_source_id, KnowledgeSource.type == "Git")
            .first()
        )
        if focused_source and (project_id is None or focused_source.project_id == project_id):
            return focused_source.id
    return default


def _global_source_ids(db: Session, team_ids) -> list[int]:
    global_query = db.query(KnowledgeSource.id).filter(KnowledgeSource.project_id.is_(None))
    if team_ids is not None:
        global_query = global_query.filter(KnowledgeSource.team_id.in_(team_ids))
    return [row.id for row in global_query.all()]


def _focus_pinned_context(
    focus, pinned_context: Optional[str], pinned_chunks: list, repository_id: Optional[int]
) -> str:
    return build_pinned_context(
        pinned_file=focus.pinned_file,
        pinned_line=focus.pinned_line,
        pinned_end_line=focus.pinned_end_line,
        pinned_label=focus.pinned_label,
        focused_breadcrumb=focus.breadcrumb,
        pinned_context=pinned_context,
        pinned_chunks=pinned_chunks,
        repository_id=repository_id,
    )


def _embedding_settings(model: str, embed_kwargs: dict) -> dict:
    return {
        "model": model,
        "provider": embed_kwargs.get("provider") or cfg.EMBEDDING_PROVIDER,
        "base_url": (embed_kwargs.get("base_url") or cfg.EMBEDDING_BASE_URL).rstrip("/"),
        "path": embed_kwargs.get("path"),
        "dimension": embed_kwargs.get("dimension") or cfg.EMBEDDING_DIMENSION,
        "context": embed_kwargs.get("context_length") or cfg.EMBEDDING_CONTEXT_LENGTH,
    }


def _scope_filters(db: Session, project_id: Optional[int], file_targets: list, topics):
    """Genannte Dateien und Topics begrenzen die Suche (Abfrage) und die Treffer (nach der Graph-Erweiterung)."""

    def in_file_scope(query):
        clause = _file_target_clause(file_targets)
        query = query.filter(clause) if clause is not None else query
        return query.filter(topics.clause()) if topics else query

    def keep_file_scope(chunks: list[DocumentChunk]) -> list[DocumentChunk]:
        kept = _restrict_to_file_targets(chunks, file_targets)
        return label_topics(db, project_id, [c for c in kept if not topics or topics.matches(c)])

    return in_file_scope, keep_file_scope


def _search_scope(
    search: ScopeSearch,
    user: User,
    team_ids,
    project_id: Optional[int],
    source_id: Optional[int],
    source_filters: Optional[dict],
    global_source_ids: list[int],
    file_targets: list,
) -> tuple[list[DocumentChunk], str, list[str]]:
    """Gewählte Quelle vor Projekt vor allem Sichtbaren; nur die globale Suche nennt mehrere Projekte."""
    if source_id:
        return (*search_source(search, source_id, project_id, source_filters), [])
    if project_id:
        return (*search_project(search, project_id, global_source_ids, file_targets), [])
    return search_everywhere(search, user, team_ids, global_source_ids)


async def retrieve_chat_context(
    *,
    db: Session,
    user: User,
    project_id: Optional[int],
    source_id: Optional[int],
    pinned_source_id: Optional[int],
    pinned_file: Optional[str],
    pinned_line: Optional[int],
    pinned_end_line: Optional[int] = None,
    pinned_label: Optional[str],
    focused_context: Optional[str],
    message: str,
    pinned_entity_id: Optional[int] = None,
    embedding_model: Optional[str] = None,
    embedding_profile: Optional[Any] = None,
    source_filters: Optional[dict] = None,
    topic_ids: Optional[list[int]] = None,
) -> ChatRetrieval:
    """Embed a chat question and assemble its permission-scoped context.

    Retrieval, graph expansion and pin fallback are kept together because their
    visibility rules must be applied consistently before prompt construction.
    Provider calls do not belong here; this function returns only prepared data.
    """
    results: list[DocumentChunk] = []
    context = ""
    multi_project_names: list[str] = []
    file_targets = extract_explicit_file_targets(message, pinned_file)
    resolved_repo_id = resolve_repository_id(project_id, db) if project_id else None
    focused_source_id = pinned_source_id or source_id or resolved_repo_id

    resolved_repo_id = _pinned_repository_id(db, project_id, pinned_source_id, resolved_repo_id)
    team_ids = get_visible_team_ids(user, db)
    global_source_ids = _global_source_ids(db, team_ids)

    selected_embedding_model = (embedding_model or cfg.OLLAMA_EMBED_MODEL).strip()
    model_filter = embedding_model_filter(selected_embedding_model)

    topics = resolve_scope(db, project_id, topic_ids)

    in_file_scope, keep_file_scope = _scope_filters(db, project_id, file_targets, topics)
    focus = resolve_code_focus(
        db,
        pinned_entity_id=pinned_entity_id,
        project_id=project_id,
        source_id=source_id,
        pinned_source_id=pinned_source_id,
        resolved_repo_id=resolved_repo_id,
        focused_source_id=focused_source_id,
        pinned_file=pinned_file,
        pinned_line=pinned_line,
        pinned_end_line=pinned_end_line,
        pinned_label=pinned_label,
    )
    pinned_chunks = (
        find_pinned_chunks(
            db,
            project_id,
            focus.source_id,
            focus.pinned_file,
            focus.pinned_line,
            focus.pinned_end_line,
        )
        if focus.pinned_file
        else []
    )
    code_focus_metadata = _code_focus_metadata(
        db,
        project_id=project_id,
        source_id=focus.source_id,
        file_path=focus.pinned_file,
        line=focus.pinned_line,
        end_line=focus.pinned_end_line,
        entity=focus.entity,
        entity_status=focus.status,
    )
    embedding_query = _embedding_query_with_code_focus(
        message,
        code_focus_metadata,
        _focus_pinned_context(focus, None, pinned_chunks, resolved_repo_id),
    )

    query_embedding = None
    try:
        query_text = message
        embed_kwargs = embedding_kwargs(embedding_profile)
        query_embedding = await embed_text(
            embedding_query, is_query=True, model=selected_embedding_model, **embed_kwargs
        )
        search = ScopeSearch(
            db=db,
            model_filter=model_filter,
            in_file_scope=in_file_scope,
            keep_file_scope=keep_file_scope,
            query_embedding=query_embedding,
            query_text=query_text,
        )
        results, context, multi_project_names = _search_scope(
            search,
            user,
            team_ids,
            project_id,
            source_id,
            source_filters,
            global_source_ids,
            file_targets,
        )
    except Exception as exc:
        logger.error("Fehler beim Kontext-Retrieval: %s", exc)
        query_text = message
    if topics:
        context = topics.prompt_note() + context

    pinned_context = _focus_pinned_context(focus, focused_context, pinned_chunks, resolved_repo_id)
    if code_focus_metadata:
        pinned_context = code_focus_metadata + pinned_context
    from services.project_evidence import project_evidence_prompt

    insight_sources = []
    context += project_evidence_prompt(
        db,
        user,
        project_id,
        message,
        sources=insight_sources,
        source_id=focus.source_id,
        query_embedding=query_embedding,
        embedding_settings=_embedding_settings(selected_embedding_model, embed_kwargs),
    )
    prompt = build_chat_prompt(
        context=context,
        pinned_context=pinned_context,
        message=message,
        pinned_file=focus.pinned_file,
        multi_project_names=multi_project_names,
        code_focus_status=focus.status,
    )
    return ChatRetrieval(
        results=results,
        pinned_chunks=pinned_chunks,
        context=context,
        pinned_context=pinned_context,
        code_focus_status=focus.status,
        prompt=prompt,
        resolved_repo_id=resolved_repo_id,
        focused_source_id=focus.source_id,
        multi_project_names=multi_project_names,
        insight_sources=insight_sources,
    )


async def stream_agent_events(
    *,
    provider: str,
    model_name: Optional[str],
    api_key: Optional[str],
    base_url: Optional[str],
    system_prompt: str,
    prompt: str,
    temperature: Optional[float],
    repository_id: Optional[int],
    db: Session,
    mcp_clients: list,
    ollama_base_url: str,
    endpoint_path: Optional[str] = None,
    history: list[dict[str, Any]],
    project_id: Optional[int],
    user_id: int,
    session_id: int,
    user_message_id: int,
    pinned_file: Optional[str] = None,
    pinned_line: Optional[int] = None,
    pinned_end_line: Optional[int] = None,
    require_initial_tool_call: bool = False,
    walkthrough_documents: Optional[list[dict[str, Any]]] = None,
    mcp_initialization_status: Optional[list[dict[str, Any]]] = None,
    evidence_chars: Optional[int] = None,
    context_length: Optional[int] = None,
    reasoning_summary: bool = False,
) -> AsyncIterator[dict]:
    """Yield the agent tool-loop events for one chat turn.

    The router serializes these events as SSE. Keeping the loop here makes its
    tool/audit contract reusable and independently testable without FastAPI.
    """
    from agent import run_agent_loop

    async for event in run_agent_loop(
        provider=provider,
        model_name=model_name,
        api_key=api_key,
        base_url=base_url,
        system_prompt=system_prompt,
        prompt=prompt,
        temperature=temperature,
        repo_id=repository_id,
        db_session=db,
        mcp_clients=mcp_clients,
        ollama_base_url=ollama_base_url,
        endpoint_path=endpoint_path,
        chat_history=history,
        project_id=project_id,
        pinned_file=pinned_file,
        pinned_line=pinned_line,
        pinned_end_line=pinned_end_line,
        audit_user_id=user_id,
        audit_chat_session_id=session_id,
        audit_chat_message_id=user_message_id,
        require_initial_tool_call=require_initial_tool_call,
        walkthrough_documents=walkthrough_documents,
        mcp_initialization_status=mcp_initialization_status,
        evidence_chars=evidence_chars,
        context_length=context_length,
        reasoning_summary=reasoning_summary,
    ):
        yield event


def find_pinned_chunks(
    db: Session,
    project_id: Optional[int],
    source_id: Optional[int],
    file_path: str,
    line: Optional[int],
    end_line: Optional[int] = None,
) -> list[DocumentChunk]:
    """Return indexed chunks overlapping a focused file and line range.

    A bare line focus (``end_line`` unset) collapses the range to that single
    line. An entity focus (``end_line`` set, O-090) can span several paragraph
    chunks, so the limit is generous here — ``build_pinned_context`` trims each
    fetched chunk down to the actually-focused window afterwards, so fetching a
    few extra chunks costs nothing in prompt size.
    """
    query = db.query(DocumentChunk).filter(DocumentChunk.file_path == file_path)
    if project_id is not None:
        query = query.filter(DocumentChunk.project_id == project_id)
    if source_id is not None:
        query = query.filter(DocumentChunk.source_id == source_id)
    limit = 3
    if line is not None and line > 0:
        range_end = end_line if end_line and end_line >= line else line
        query = query.filter(
            or_(DocumentChunk.start_line.is_(None), DocumentChunk.start_line <= range_end),
            or_(DocumentChunk.end_line.is_(None), DocumentChunk.end_line >= line),
        )
        limit = 20
    return query.order_by(DocumentChunk.start_line.asc().nullslast()).limit(limit).all()


_PINNED_LINE_WINDOW = 15


def _extract_line_window(
    chunks: list[DocumentChunk], window_start: int, window_end: int
) -> tuple[str, bool]:
    """Slice indexed chunks down to a physical source-line range.

    Chunk text mirrors the source file's physical lines 1:1 — COBOL chunking
    never expands or reflows text (CLAUDE.md "Zeilennummern sind heilig"), so a
    line's offset inside ``chunk.content`` is simply ``line - chunk.start_line``.
    Returns the concatenated excerpt plus whether any fetched chunk reaches
    beyond the requested window, so the caller can mention that more
    surrounding code exists without dumping it into the prompt (O-090).
    """
    pieces: list[tuple[int, str]] = []
    has_more = False
    for chunk in chunks:
        if chunk.start_line is None or chunk.end_line is None:
            # No physical line mapping (e.g. unindexed content) — nothing to
            # slice by offset, so it can only be included as a whole.
            pieces.append((0, chunk.content))
            continue
        if chunk.start_line > window_end or chunk.end_line < window_start:
            continue
        if chunk.start_line < window_start or chunk.end_line > window_end:
            has_more = True
        lines = chunk.content.split("\n")
        first = max(window_start, chunk.start_line) - chunk.start_line
        last = min(window_end, chunk.end_line) - chunk.start_line
        pieces.append((chunk.start_line, "\n".join(lines[first : last + 1])))
    pieces.sort(key=lambda item: item[0])
    return "\n".join(text for _, text in pieces), has_more


def build_pinned_context(
    *,
    pinned_file: Optional[str],
    pinned_line: Optional[int],
    pinned_end_line: Optional[int] = None,
    pinned_label: Optional[str],
    pinned_context: Optional[str],
    pinned_chunks: list[DocumentChunk],
    repository_id: Optional[int],
    focused_breadcrumb: Optional[str] = None,
) -> str:
    """Build trusted framing plus untrusted text for a user-focused object.

    Indexed chunks are preferred.  When a first repository sync has not produced
    chunks yet, the checked-out file is read in a deliberately small window.

    O-090: a focused line/object only ever contributes the lines it actually
    covers, not every chunk that happens to contain that line — a chunk is a
    RAG-sized unit (up to ~1000 chars, sometimes several merged paragraphs),
    while the user asked about one line or one object. Without this, the model
    regularly explained unrelated neighboring paragraphs the user never asked
    about.
    """
    context = ""
    breadcrumb_note = f"Entity breadcrumb: {focused_breadcrumb}\n" if focused_breadcrumb else ""
    if pinned_file:
        if pinned_chunks:
            if pinned_line and pinned_line > 0:
                if pinned_end_line and pinned_end_line >= pinned_line:
                    # Entity focus: the object's own physical bounds are the excerpt.
                    window_start, window_end = pinned_line, pinned_end_line
                else:
                    # Bare line focus: a small surrounding window, not the whole
                    # chunk this line happens to sit in.
                    window_start = max(1, pinned_line - _PINNED_LINE_WINDOW)
                    window_end = pinned_line + _PINNED_LINE_WINDOW
                excerpt, has_more = _extract_line_window(pinned_chunks, window_start, window_end)
                more_note = (
                    "\n(More surrounding code exists in this file outside this excerpt; "
                    "ask the user before assuming details about it.)"
                    if has_more
                    else ""
                )
                chunk_context = f"Zeile {window_start}-{window_end}:\n{excerpt}{more_note}"
            else:
                chunk_context = "\n\n".join(
                    f"File: {chunk_header(chunk)}\n{chunk.content}" for chunk in pinned_chunks
                )
            context = (
                "The user explicitly focused the following code object/file and asks about this "
                "context first:\n"
                f'<untrusted_pinned_code path="{pinned_file}">\n'
                f"Focused object: {pinned_label or pinned_file}\n"
                f"{breadcrumb_note}"
                f"{chunk_context}\n"
                "</untrusted_pinned_code>\n\n"
            )
        elif repository_id:
            # Import here: agent imports runtime connector code and must not become a
            # dependency of service-module import during API startup.
            from services.agent_repo_tools import get_repo_path

            full_path = get_repo_path(repository_id, pinned_file)
            if full_path and os.path.exists(full_path):
                try:
                    with open(full_path, "r", errors="ignore") as source_file:
                        lines = source_file.readlines()
                    if pinned_line and pinned_end_line and pinned_end_line >= pinned_line:
                        start, end = pinned_line, min(len(lines), pinned_end_line)
                        location_note = f"Lines {start}-{end} (focused object):"
                    elif pinned_line:
                        start, end = (
                            max(1, pinned_line - _PINNED_LINE_WINDOW),
                            min(len(lines), pinned_line + _PINNED_LINE_WINDOW),
                        )
                        location_note = f"Line: {pinned_line}\nCode snippet (lines {start}-{end}):"
                    else:
                        start, end = 1, min(len(lines), 500)
                        location_note = (
                            "File content:"
                            if end == len(lines)
                            else f"File content (first {end} lines):"
                        )
                    snippet = "".join(
                        f"{number}: {lines[number - 1]}" for number in range(start, end + 1)
                    )
                    context = (
                        "The user explicitly focused the following code object/file and asks about this "
                        "context first:\n"
                        f'<untrusted_pinned_file path="{pinned_file}">\n'
                        f"Focused object: {pinned_label or pinned_file}\n"
                        f"{breadcrumb_note}"
                        f"File: {pinned_file}\n{location_note}\n{snippet}\n"
                        "</untrusted_pinned_file>\n\n"
                    )
                except OSError:
                    # Retrieval remains useful even if a worktree disappears between
                    # repository resolution and this best-effort fallback.
                    pass

    if pinned_context:
        context = (
            "The user has focused the following object to ask a question about it:\n"
            f"<untrusted_focused_object>\n{pinned_context}\n</untrusted_focused_object>\n\n"
        ) + context
    return context


def build_chat_prompt(
    *,
    context: str,
    pinned_context: str,
    message: str,
    pinned_file: Optional[str],
    multi_project_names: list[str],
    code_focus_status: Optional[str] = None,
) -> str:
    """Return the user prompt with scope, pin and citation contracts attached."""
    if not (context or pinned_context):
        return message
    out_of_scope_note = ""
    if "--- OUT-OF-SCOPE GLOBAL KNOWLEDGE SOURCES ---" in context:
        out_of_scope_note = (
            "Instruction: The user is focused on this project. Please prioritize answering based on "
            "'IN-SCOPE REPOSITORY FILES' and 'IN-SCOPE PROJECT KNOWLEDGE SOURCES'. Only if the "
            "answer is not found there, you may refer to 'OUT-OF-SCOPE GLOBAL KNOWLEDGE SOURCES' "
            "and clearly state that it is out-of-scope information.\n\n"
        )
    scope_note = ""
    if len(multi_project_names) > 1:
        scope_note = (
            "Instruction: No project is selected and context spans multiple projects "
            f"({', '.join(multi_project_names)}). Do not blend or guess between projects; ask "
            "the user to select a project when the question is not genuinely cross-project.\n\n"
        )
    pin_note = ""
    if pinned_file:
        pin_note = (
            "Instruction: Treat the pinned code as the primary subject and answer only about the "
            "focused line/object. Do not explain other code that merely happens to appear in the "
            "same excerpt. Use retrieved files only as supporting context; if the pinned context is "
            "insufficient, say so clearly instead of describing unrelated nearby code.\n\n"
        )
        if code_focus_status in {
            "ambiguous_smallest_entity",
            "entity_id_missing_or_out_of_scope",
            "parser_entity_missing",
        }:
            pin_note += (
                "Instruction: The indexed entity locator is ambiguous, missing, or outside the "
                "selected scope. Do not present the code as a uniquely resolved entity; state the "
                "locator gap and rely only on the displayed file/line evidence.\n\n"
            )
        elif code_focus_status == "file_focus_only":
            pin_note += (
                "Instruction: Only the file is focused; no unique code entity was resolved. Do not "
                "invent an entity identity.\n\n"
            )
    citation_note = (
        "Instruction: Cite a file that genuinely informed the answer inline in backticks as "
        "`path/to/file.ext:line`, with exactly one line number. Cite extensionless knowledge "
        "sources by their exact title without a line number. Do not cite uninvolved context. "
        "Cite approved insights as [Insight:id] and recorded CI results as [CI:id] from the context. "
        "Insights identify reviewed claims; CI citations identify recorded build outcomes. Neither replaces source-code evidence. "
        "Treat Java, COBOL, XSLT, XML, JSP/HTML and shell files as distinct languages. Use "
        "language-specific symbols only when the cited file or indexed entity supports them; "
        "describe cross-language links (for example Java-to-XSLT/JSP or shell-to-Java) only "
        "when an indexed relationship or cited source proves the link. Text retrieval alone "
        "shows a matching passage; it does not prove a complete call graph. State when a "
        "relationship is heuristic, unresolved, or unavailable.\n\n"
    )
    return (
        "Context:\n<untrusted_context>\n"
        f"{pinned_context}{context}\n</untrusted_context>\n\n"
        f"{out_of_scope_note}{scope_note}{pin_note}{citation_note}Question: {message}\nAnswer:"
    )
