"""Plattformneutraler Kern des Bots: Nutzer zuordnen, Befehle, eine Chat-Runde, Feedback.

Eine Unterhaltung im Werkzeug entspricht einer Codena-Chatsitzung mit den Rechten des zugeordneten Nutzers.
Der Bot antwortet nur in persönlichen Unterhaltungen; in Kanälen lesen andere mit, deren Rechte er nicht kennt
(E-24). Ohne gebundenes Projekt sucht die Runde wie der Web-Chat über alle sichtbaren Projekte.
"""

import logging
from time import monotonic
from typing import Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

import core.config as cfg
from codena_models.database import BotConversation, ChatMessage, ChatSession, Project, User
from core.projects import get_visible_project_ids
from services import chat_sessions as sessions
from services.chat_bot.render import BotReply, render_answer
from services.chat_errors import ChatForbidden, ChatInvalid, ChatNotFound
from services.chat_feedback import set_message_feedback
from services.chat_turn import run_chat_turn, select_chat_profile

logger = logging.getLogger(__name__)

MAX_QUESTION_CHARS = 4000
MAX_LISTED_PROJECTS = 25

HELP_TEXT = (
    "Stellen Sie einfach Ihre Frage. Antworten nennen ihre Quellen; der Link öffnet das Gespräch in Codena.\n\n"
    "- **projekt** – zeigt das gewählte und die verfügbaren Projekte\n"
    "- **projekt** *Name* – beschränkt die Fragen auf ein Projekt\n"
    "- **projekt alle** – sucht wieder in allen Projekten\n"
    "- **neu** – beginnt ein neues Gespräch"
)


def find_user_by_email(db: Session, email: Optional[str]) -> Optional[User]:
    """Genau ein aktiver Nutzer mit dieser E-Mail-Adresse, sonst keiner (kein Raten bei Dubletten)."""
    address = (email or "").strip().lower()
    if not address or "@" not in address:
        return None
    users = (
        db.query(User)
        .filter(func.lower(User.email) == address, User.is_active.is_(True))
        .limit(2)
        .all()
    )
    return users[0] if len(users) == 1 else None


def get_conversation(db: Session, platform: str, conversation_id: str) -> Optional[BotConversation]:
    return (
        db.query(BotConversation)
        .filter(
            BotConversation.platform == platform,
            BotConversation.conversation_id == conversation_id,
        )
        .first()
    )


def save_conversation(
    db: Session, platform: str, conversation_id: str, **fields
) -> BotConversation:
    conv = get_conversation(db, platform, conversation_id)
    if conv is None:
        conv = BotConversation(platform=platform, conversation_id=conversation_id)
        db.add(conv)
    for key, value in fields.items():
        setattr(conv, key, value)
    db.commit()
    db.refresh(conv)
    return conv


def _visible_projects(db: Session, user: User) -> list[Project]:
    ids = get_visible_project_ids(user, db)
    query = db.query(Project)
    if ids is not None:
        query = query.filter(Project.id.in_(ids or [-1]))
    return query.order_by(Project.name).all()


def _project_command(db: Session, conv: BotConversation, user: User, argument: str) -> str:
    projects = _visible_projects(db, user)
    if not argument:
        current = next((p.name for p in projects if p.id == conv.project_id), None)
        names = ", ".join(p.name for p in projects[:MAX_LISTED_PROJECTS]) or "keine"
        more = (
            f" (und {len(projects) - MAX_LISTED_PROJECTS} weitere)"
            if len(projects) > MAX_LISTED_PROJECTS
            else ""
        )
        return f"Gewählt: **{current or 'alle Projekte'}**\n\nVerfügbar: {names}{more}"
    if argument.lower() == "alle":
        conv.project_id = None
        conv.session_id = None
        db.commit()
        return "Fragen gehen wieder an alle Projekte. Ein neues Gespräch beginnt."
    wanted = argument.lower()
    exact = [p for p in projects if p.name.lower() == wanted]
    matches = exact or [p for p in projects if wanted in p.name.lower()]
    if len(matches) != 1:
        if not matches:
            return f"Kein sichtbares Projekt heißt „{argument}“. **projekt** zeigt die verfügbaren."
        names = ", ".join(p.name for p in matches[:MAX_LISTED_PROJECTS])
        return f"Mehrere Projekte passen: {names}. Bitte genauer angeben."
    conv.project_id = matches[0].id
    conv.session_id = None
    db.commit()
    return f"Fragen gehen jetzt an **{matches[0].name}**. Ein neues Gespräch beginnt."


def handle_command(db: Session, conv: BotConversation, user: User, text: str) -> Optional[str]:
    """Antwort auf einen Befehl, oder None, wenn der Text eine Frage ist."""
    word, _, rest = text.strip().partition(" ")
    command = word.lower().lstrip("/")
    if command in ("hilfe", "help", "?"):
        return HELP_TEXT
    if command in ("neu", "new") and not rest.strip():
        conv.session_id = None
        db.commit()
        return "Ein neues Gespräch beginnt mit Ihrer nächsten Frage."
    if command in ("projekt", "project"):
        return _project_command(db, conv, user, rest.strip())
    return None


def web_url_for(session: ChatSession) -> Optional[str]:
    if not session.uuid:
        return None
    return f"{cfg.FRONTEND_URL.rstrip('/')}/?chat={session.uuid}"


async def answer_question(
    db: Session, conv: BotConversation, user: User, question: str, *, allow_code: bool
) -> BotReply:
    """Eine gewöhnliche Chat-Runde (Evidenzmodus, aktives KI-Profil) mit den Rechten des Nutzers."""
    from api.schemas import ChatRequest

    request = ChatRequest(
        message=question[:MAX_QUESTION_CHARS],
        mode="evidence",
        session_id=conv.session_id,
        project_id=conv.project_id,
        metadata={"channel": conv.platform},
    )
    try:
        profile = select_chat_profile(db, None)
        sessions.assert_scope_visible(db, user, project_id=request.project_id)
        session = sessions.open_session_for_turn(db, user, request)
        turn = sessions.begin_turn(db, session, request)
    except ChatNotFound:
        conv.project_id = None
        conv.session_id = None
        db.commit()
        return BotReply(
            text="Das gewählte Projekt oder Gespräch ist nicht mehr sichtbar. Bitte erneut fragen."
        )
    except (ChatForbidden, ChatInvalid) as exc:
        return BotReply(text=f"Die Frage kann nicht beantwortet werden: {exc}")
    if conv.session_id != session.id:
        conv.session_id = session.id
        db.commit()

    answer, sources, message_id, error = "", [], None, None
    events = run_chat_turn(db, user, request, profile, turn, monotonic())
    try:
        async for event in events:
            kind = event.get("type")
            if kind == "answer":
                answer = event.get("content") or ""
            elif kind == "sources":
                sources = event.get("sources") or []
            elif kind == "message_saved":
                message_id = event.get("message_id")
            elif kind == "error":
                error = event.get("error") or "unbekannter Fehler"
    except Exception:
        logger.exception("Bot-Chatrunde abgebrochen")
        error = "interner Fehler"
    finally:
        await events.aclose()
    if error or message_id is None:
        return BotReply(
            text=f"Codena konnte die Frage gerade nicht beantworten ({error or 'keine Antwort'}).",
            web_url=web_url_for(session),
        )
    return render_answer(
        answer, sources, allow_code=allow_code, web_url=web_url_for(session), message_id=message_id
    )


def apply_feedback(db: Session, user: User, message_id: int, vote: str) -> str:
    """Daumen hoch/runter für eine eigene Antwort; landet in derselben Auswertung wie im Web-Chat."""
    message = db.query(ChatMessage).filter(ChatMessage.id == message_id).first()
    if message is None or message.role != "assistant":
        return "Diese Antwort gibt es nicht mehr."
    if message.session is None or message.session.owner_id != user.id:
        return "Diese Antwort gehört zu einem anderen Gespräch."
    try:
        set_message_feedback(db, message, vote, user)
    except ChatInvalid:
        return "Unbekannte Bewertung."
    return "Danke für die Bewertung." if vote == "up" else "Danke, die Antwort wird geprüft."
