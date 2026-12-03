"""
backend/services/chat_sessions.py
=================================
Sitzungsverwaltung des Chats: Sichtbarkeit, Anlegen/Fortsetzen, Start einer
Gesprächsrunde und Serialisierung.

Zugriffsregel (O-032): Der Besitzer hat immer Zugriff; alle anderen nur, wenn
die Sitzung über „Chat teilen" freigegeben wurde (``is_public``). Teilen und
Löschen bleibt dem Besitzer vorbehalten.

Fehler kommen als ``services.chat_errors``-Ausnahmen; Team-/Projekt-Sichtbarkeit prüfen die gemeinsamen Helfer aus
``core.teams``/``core.projects``.
"""

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Optional

from sqlalchemy.orm import Session

from core.projects import assert_knowledge_source_visible, assert_project_visible
from core.teams import assert_team_visible, is_admin
from codena_models.database import (
    ChatFeedbackDiagnosticCase,
    ChatLinkFeedbackSignal,
    ChatMessage,
    ChatSession,
    KnowledgeSource,
    Project,
    User,
)
from services import chat_attachments
from services.chat_errors import ChatForbidden, ChatInvalid, ChatNotFound
from services.chat_session_topics import (
    KEEP,
    checked_session_topic,
    session_topic_fields,
    session_topic_ids,
)

if TYPE_CHECKING:
    from api.schemas import ChatRequest

HISTORY_LIMIT = 6
_SESSION_NOT_FOUND = "Session nicht gefunden"


def session_accessible(session: ChatSession, user: User) -> bool:
    return session.owner_id == user.id or session.is_public


def assert_scope_visible(
    db: Session,
    user: User,
    *,
    project_id: Optional[int] = None,
    source_id: Optional[int] = None,
    pinned_source_id: Optional[int] = None,
) -> None:
    """Projekt, Wissensquelle und gepinnte Quelle einer Anfrage müssen für den Nutzer sichtbar sein."""
    if project_id:
        project = db.query(Project).filter(Project.id == project_id).first()
        if not project:
            raise ChatNotFound("Projekt nicht gefunden")
        assert_team_visible(project.team_id, user, db, "Projekt nicht gefunden")
        assert_project_visible(project_id, user, db)
    if source_id:
        source = db.query(KnowledgeSource).filter(KnowledgeSource.id == source_id).first()
        if not source:
            raise ChatNotFound("Wissensquelle nicht gefunden")
        assert_knowledge_source_visible(source, user, db)
    if pinned_source_id and pinned_source_id != source_id:
        pinned = db.query(KnowledgeSource).filter(KnowledgeSource.id == pinned_source_id).first()
        if not pinned:
            raise ChatNotFound("Wissensquelle nicht gefunden")
        assert_knowledge_source_visible(pinned, user, db)
        if project_id and pinned.project_id not in (None, project_id):
            raise ChatNotFound("Wissensquelle nicht gefunden")


def get_accessible_session(
    db: Session, user: User, *, session_id: Optional[int] = None, uuid: Optional[str] = None
) -> ChatSession:
    query = db.query(ChatSession)
    query = (
        query.filter(ChatSession.uuid == uuid)
        if uuid is not None
        else query.filter(ChatSession.id == session_id)
    )
    session = query.first()
    # Eine nie geteilte Sitzung bleibt auch über ihre UUID unerreichbar.
    if not session or not session_accessible(session, user):
        raise ChatNotFound(_SESSION_NOT_FOUND)
    return session


def get_accessible_assistant_message(db: Session, user: User, message_id: int) -> ChatMessage:
    message = (
        db.query(ChatMessage)
        .filter(ChatMessage.id == message_id, ChatMessage.role == "assistant")
        .first()
    )
    if not message or not message.session or not session_accessible(message.session, user):
        raise ChatNotFound("Nachricht nicht gefunden")
    return message


def _owned_session(db: Session, user: User, session_id: int, action: str) -> ChatSession:
    session = db.query(ChatSession).filter(ChatSession.id == session_id).first()
    if not session:
        raise ChatNotFound(_SESSION_NOT_FOUND)
    if session.owner_id != user.id:
        raise ChatForbidden(f"Nur der Besitzer kann diese Sitzung {action}")
    return session


def create_session(
    db: Session,
    user: User,
    *,
    title: str,
    project_id: Optional[int],
    source_id: Optional[int],
    snapshot: Optional[dict] = None,
) -> ChatSession:
    """Benannte Sitzung ohne Chat-Nachricht (O-038)."""
    title = (title or "").strip()
    if not title:
        raise ChatInvalid("Titel darf nicht leer sein")
    assert_scope_visible(db, user, project_id=project_id, source_id=source_id)
    session = ChatSession(
        title=title,
        project_id=project_id,
        source_id=source_id,
        owner_id=user.id,
        snapshot_json=sanitize_workspace_snapshot(snapshot, user),
    )
    db.add(session)
    db.commit()
    db.refresh(session)
    return session


def list_own_sessions(db: Session, user: User) -> list[ChatSession]:
    # Geteilte Sitzungen anderer werden nur über ihre UUID erreicht, nie gelistet.
    return (
        db.query(ChatSession)
        .filter(ChatSession.owner_id == user.id)
        .order_by(ChatSession.created_at.desc())
        .all()
    )


def page_own_sessions(
    db: Session,
    user: User,
    *,
    limit: int,
    before_id: Optional[int],
    project_id: Optional[int],
    general: bool,
    q: Optional[str] = None,
    pinned: Optional[bool] = None,
    topic_id: Optional[int] = None,
    status: Optional[str] = None,
) -> tuple[list[ChatSession], bool]:
    """Cursor-Seite (``before_id`` = kleinste bereits geladene ID), neueste zuerst.

    Cursor statt Offset, damit zwischenzeitlich angelegte oder gelöschte
    Sitzungen die folgenden Seiten nicht verschieben. ``q`` sucht im Titel (Titel sind
    unverschlüsselt, Nachrichteninhalte nicht), ``pinned`` filtert nach Anheften.
    """
    query = db.query(ChatSession).filter(ChatSession.owner_id == user.id)
    if project_id is not None:
        query = query.filter(ChatSession.project_id == project_id)
    elif general:
        query = query.filter(ChatSession.project_id.is_(None))
    if before_id is not None:
        query = query.filter(ChatSession.id < before_id)
    if q and q.strip():
        query = query.filter(ChatSession.title.ilike(f"%{_escape_like(q.strip())}%", escape="\\"))
    if pinned is not None:
        query = query.filter(ChatSession.is_pinned.is_(pinned))
    if topic_id is not None:
        query = query.filter(ChatSession.topic_id.in_(session_topic_ids(db, project_id, topic_id)))
    if status:
        query = query.filter(ChatSession.status == status)
    rows = query.order_by(ChatSession.id.desc()).limit(limit + 1).all()
    return rows[:limit], len(rows) > limit


def _escape_like(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def update_session(
    db: Session,
    user: User,
    session_id: int,
    *,
    title: Optional[str] = None,
    is_pinned: Optional[bool] = None,
    topic_id: Optional[int] | object = KEEP,
    status: Optional[str] = None,
) -> ChatSession:
    """Umbenennen, Anheften, Thema und Status; nur der Besitzer."""
    session = _owned_session(db, user, session_id, "ändern")
    if topic_id is not KEEP:
        session.topic_id = checked_session_topic(db, session, topic_id)
    if status is not None:
        session.status = status
    if title is not None:
        title = title.strip()
        if not title:
            raise ChatInvalid("Titel darf nicht leer sein")
        session.title = title[:200]
    if is_pinned is not None:
        session.is_pinned = is_pinned
    db.commit()
    return session


def share_session(db: Session, user: User, session_id: int) -> ChatSession:
    session = _owned_session(db, user, session_id, "teilen")
    if not session.is_public:
        session.is_public = True
        db.commit()
    return session


def update_snapshot(db: Session, user: User, session_id: int, snapshot: Optional[dict]) -> None:
    # Ein über den Share-Link fortgesetzter Chat darf den Snapshot ohne Besitzerrechte aktualisieren.
    session = get_accessible_session(db, user, session_id=session_id)
    session.snapshot_json = sanitize_workspace_snapshot(snapshot, user)
    db.commit()


def delete_session(db: Session, user: User, session_id: int) -> None:
    db.delete(_owned_session(db, user, session_id, "löschen"))
    db.commit()


@dataclass
class ChatTurn:
    """Eine Gesprächsrunde: Nutzerfrage, ggf. zu ersetzende Antwort und Verlauf davor."""

    session: ChatSession
    user_message: ChatMessage
    replaced_answer: Optional[ChatMessage]
    history: list[ChatMessage]


def open_session_for_turn(db: Session, user: User, request: "ChatRequest") -> ChatSession:
    """Setzt die angefragte Sitzung fort oder legt eine neue mit Titel aus der Frage an."""
    session = None
    if request.session_id:
        session = db.query(ChatSession).filter(ChatSession.id == request.session_id).first()
        if session and not session_accessible(session, user):
            raise ChatNotFound("Chat-Sitzung nicht gefunden")
    if session:
        if session.project_id:
            project = db.query(Project).filter(Project.id == session.project_id).first()
            if project:
                assert_team_visible(project.team_id, user, db, "Chat-Sitzung nicht gefunden")
                assert_project_visible(session.project_id, user, db)
        if session.source_id:
            source = (
                db.query(KnowledgeSource).filter(KnowledgeSource.id == session.source_id).first()
            )
            if source:
                assert_knowledge_source_visible(source, user, db, "Chat-Sitzung nicht gefunden")
        updated = False
        if not session.project_id and request.project_id:
            session.project_id = request.project_id
            updated = True
        if not session.source_id and request.source_id:
            session.source_id = request.source_id
            updated = True
        if updated:
            db.commit()
        return session

    title = request.message[:30] + ("..." if len(request.message) > 30 else "")
    session = ChatSession(
        title=title,
        project_id=request.project_id,
        source_id=request.source_id,
        owner_id=user.id,
    )
    db.add(session)
    db.commit()
    db.refresh(session)
    return session


def begin_turn(db: Session, session: ChatSession, request: "ChatRequest") -> ChatTurn:
    """Speichert die Nutzerfrage bzw. bereitet das Ersetzen einer Antwort vor.

    Beim Wiederholen (``retry_of_message_id``) bleibt die vorangehende
    Nutzerfrage unverändert an ihrer Position; nur die Antwort wird ersetzt.
    Der Verlauf endet in jedem Fall vor der Nutzerfrage: Eine wiederholte ältere
    Antwort sieht nichts, was im Gespräch erst danach kam.
    """
    replaced = None
    if getattr(request, "edit_of_message_id", None):
        user_message, replaced = _edit_last_question(db, session, request)
    elif getattr(request, "rerun_of_question_id", None):
        user_message, replaced = _question_to_answer_again(
            db, session, request.rerun_of_question_id
        )
    elif request.retry_of_message_id:
        replaced = (
            db.query(ChatMessage)
            .filter(
                ChatMessage.id == request.retry_of_message_id,
                ChatMessage.session_id == session.id,
                ChatMessage.role == "assistant",
            )
            .first()
        )
        if not replaced:
            raise ChatNotFound("Zu wiederholende Antwort nicht gefunden")
        user_message = (
            db.query(ChatMessage)
            .filter(
                ChatMessage.session_id == session.id,
                ChatMessage.role == "user",
                ChatMessage.id < replaced.id,
            )
            .order_by(ChatMessage.id.desc())
            .first()
        )
        if not user_message:
            raise ChatNotFound("Zugehörige Nutzer-Nachricht nicht gefunden")
    else:
        attachments = chat_attachments.validate(getattr(request, "attachments", None))
        user_message = ChatMessage(
            session_id=session.id,
            role="user",
            content=request.message,
            attachments=chat_attachments.dump(attachments),
            # Der Modus der ersten Nutzernachricht legt den Chat fest (Frontend: lockedChatMode).
            metadata_json={
                **(request.metadata or {}),
                "chat_mode": request.mode,
                **({"attachments": chat_attachments.summary(attachments)} if attachments else {}),
            },
        )
        db.add(user_message)
        db.commit()

    history = (
        db.query(ChatMessage)
        .filter(ChatMessage.session_id == session.id, ChatMessage.id < user_message.id)
        .order_by(ChatMessage.id.desc())
        .limit(HISTORY_LIMIT)
        .all()
    )
    history.reverse()
    return ChatTurn(session, user_message, replaced, history)


def _question_to_answer_again(
    db: Session, session: ChatSession, question_id: int
) -> tuple[ChatMessage, Optional[ChatMessage]]:
    """Gespeicherte Frage, deren Antwort fehlschlug; eine inzwischen doch gespeicherte Antwort wird ersetzt."""
    user_message = (
        db.query(ChatMessage)
        .filter(
            ChatMessage.id == question_id,
            ChatMessage.session_id == session.id,
            ChatMessage.role == "user",
        )
        .first()
    )
    if not user_message:
        raise ChatNotFound("Zu beantwortende Frage nicht gefunden")
    later = (
        db.query(ChatMessage)
        .filter(ChatMessage.session_id == session.id, ChatMessage.id > user_message.id)
        .order_by(ChatMessage.id.asc())
        .all()
    )
    # Eine neue Antwort wird angehängt; nach einer späteren Frage stünde sie an der falschen Stelle.
    if any(message.role == "user" for message in later):
        raise ChatInvalid("Nur die letzte Frage lässt sich erneut beantworten")
    return user_message, next((m for m in later if m.role == "assistant"), None)


def _edit_last_question(
    db: Session, session: ChatSession, request: "ChatRequest"
) -> tuple[ChatMessage, Optional[ChatMessage]]:
    """Neuer Text für die letzte Nutzerfrage; ihre Antwort (falls gespeichert) wird danach ersetzt.

    Nur die letzte Frage ist bearbeitbar: Bei einer früheren müsste alles danach verworfen oder verzweigt werden.
    """
    user_message = (
        db.query(ChatMessage)
        .filter(
            ChatMessage.id == request.edit_of_message_id,
            ChatMessage.session_id == session.id,
            ChatMessage.role == "user",
        )
        .first()
    )
    if not user_message:
        raise ChatNotFound("Zu bearbeitende Frage nicht gefunden")
    later = (
        db.query(ChatMessage)
        .filter(ChatMessage.session_id == session.id, ChatMessage.id > user_message.id)
        .order_by(ChatMessage.id.asc())
        .all()
    )
    if any(message.role == "user" for message in later):
        raise ChatInvalid("Nur die letzte Frage lässt sich bearbeiten")
    text = (request.message or "").strip()
    if not text:
        raise ChatInvalid("Die bearbeitete Frage ist leer")
    user_message.content = text
    if getattr(request, "attachments", None) is not None:
        attachments = chat_attachments.validate(request.attachments)
        user_message.attachments = chat_attachments.dump(attachments)
        request.metadata = {
            **(request.metadata or {}),
            "attachments": chat_attachments.summary(attachments),
        }
    user_message.metadata_json = {
        **(user_message.metadata_json or {}),
        **(request.metadata or {}),
        "chat_mode": request.mode,
        "edited": True,
    }
    db.commit()
    return user_message, next((m for m in later if m.role == "assistant"), None)


# So viele frühere Fassungen einer wiederholten Antwort bleiben zum Vergleichen erhalten.
MAX_ANSWER_VERSIONS = 5


def _with_previous_version(message: ChatMessage) -> list[dict]:
    """Frühere Fassungen samt der gerade ersetzten, älteste zuerst; ohne Arbeitsschritte, die blähen nur."""
    previous = message.metadata_json or {}
    versions = list(previous.get("versions") or [])
    versions.append(
        {
            "content": message.content,
            "sources": message.sources_json or [],
            "model": previous.get("model"),
            "replaced_at": datetime.now(timezone.utc).isoformat(),
        }
    )
    return versions[-MAX_ANSWER_VERSIONS:]


def persist_assistant_message(
    *,
    db: Session,
    session_id: int,
    answer: str,
    sources: list[dict],
    model: str,
    provider: str,
    agent_steps: list,
    previous_message: Optional[ChatMessage],
) -> ChatMessage:
    """Speichert die fertige Antwort; eine wiederholte ersetzt die alte an Ort und Stelle.

    Ersetzen statt Löschen und Neuanlegen: ID und Zeitstempel bestimmen die Gesprächsreihenfolge (Verlauf,
    Rückfrage-Zuordnung, Feedback-Auswertung). Eine neue Zeile rückte die Antwort ans Gesprächsende. Was beim
    Löschen per Fremdschlüssel mitging (Feedback-Signale, Diagnosefall), gehört zur alten Antwort und geht auch hier.
    """
    metadata: dict = {"model": model, "provider": provider, "agent_steps": agent_steps}
    if previous_message is None:
        message = ChatMessage(
            session_id=session_id,
            role="assistant",
            content=answer,
            sources_json=sources,
            metadata_json=metadata,
        )
        db.add(message)
    else:
        message = previous_message
        db.query(ChatLinkFeedbackSignal).filter(
            ChatLinkFeedbackSignal.chat_message_id == message.id
        ).delete(synchronize_session=False)
        db.query(ChatFeedbackDiagnosticCase).filter(
            ChatFeedbackDiagnosticCase.chat_message_id == message.id
        ).delete(synchronize_session=False)
        metadata["versions"] = _with_previous_version(message)
        message.content = answer
        message.sources_json = sources
        message.metadata_json = metadata
        message.feedback = None
    db.commit()
    db.refresh(message)
    return message


def sanitize_workspace_snapshot(snapshot: dict | None, user: User) -> dict | None:
    """Never disclose or restore the privileged Link-Manager panel to members.

    A shared admin session can contain any panel type. The server therefore
    strips the panel and all index-aligned state before returning it to a
    non-admin; frontend filtering is only a second defensive layer.
    """
    if not isinstance(snapshot, dict) or is_admin(user):
        return snapshot
    configs = snapshot.get("panelConfigs")
    if not isinstance(configs, list) or "linkmanager" not in configs:
        return snapshot
    keep = [index for index, panel_type in enumerate(configs) if panel_type != "linkmanager"]
    sanitized = dict(snapshot)
    sanitized["panelConfigs"] = [configs[index] for index in keep] or ["chat"]
    for key in ("panelFrozen", "panelSelections"):
        values = snapshot.get(key)
        if isinstance(values, list):
            sanitized[key] = [values[index] for index in keep if index < len(values)]
    if isinstance(sanitized.get("panelSelections"), list) and not sanitized["panelSelections"]:
        sanitized["panelSelections"] = [
            {
                "selectedFile": None,
                "selectedDoc": None,
                "selectedEntity": None,
                "selectedLine": None,
            }
        ]
    return sanitized


def serialize_session(s: ChatSession, user: User) -> dict:
    return {
        "id": s.id,
        "uuid": str(s.uuid) if s.uuid else None,
        "title": s.title,
        "project_id": s.project_id,
        "project": {
            "id": s.project.id,
            "name": s.project.name,
            "is_archived": s.project.is_archived,
            "color": s.project.color,
        }
        if s.project
        else None,
        "source_id": s.source_id,
        "source": {"id": s.source.id, "name": s.source.name, "type": s.source.type}
        if s.source
        else None,
        "snapshot_json": sanitize_workspace_snapshot(s.snapshot_json, user),
        "is_public": s.is_public,
        "is_pinned": bool(s.is_pinned),
        **session_topic_fields(s),
        "created_at": s.created_at.isoformat() if s.created_at else None,
    }


def _serialize_message(m: ChatMessage) -> dict:
    return {
        "id": m.id,
        "role": m.role,
        "content": m.content,
        "sources_json": m.sources_json,
        "metadata_json": m.metadata_json,
        "feedback": m.feedback,
        "created_at": m.created_at.isoformat() if m.created_at else None,
    }


def serialize_messages(session_id: int, db: Session) -> list[dict]:
    messages = (
        db.query(ChatMessage)
        .filter(ChatMessage.session_id == session_id)
        .order_by(ChatMessage.created_at.asc())
        .all()
    )
    return [_serialize_message(m) for m in messages]


def page_messages(
    db: Session, session_id: int, *, limit: int, before_id: Optional[int]
) -> tuple[list[dict], bool]:
    """Die jüngsten ``limit`` Nachrichten vor ``before_id`` in Gesprächsreihenfolge; dazu, ob ältere folgen.

    Eine Seite beginnt nie mit einer Antwort ohne ihre Frage: Fällt die Grenze zwischen Frage und
    Antwort, wird die Antwort auf die nächste Seite verschoben.
    """
    query = db.query(ChatMessage).filter(ChatMessage.session_id == session_id)
    if before_id is not None:
        query = query.filter(ChatMessage.id < before_id)
    rows = query.order_by(ChatMessage.id.desc()).limit(limit + 1).all()
    has_more = len(rows) > limit
    rows = rows[:limit]
    rows.reverse()
    if has_more and len(rows) > 1 and rows[0].role != "user":
        rows = rows[1:]
    return [_serialize_message(m) for m in rows], has_more
