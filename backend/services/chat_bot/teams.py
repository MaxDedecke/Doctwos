"""Teams-Adapter: Aktivitäten des Bot Connectors annehmen, beantworten und Antworten als Adaptive Card senden.

Ablauf einer Frage: sofort eine Platzhalternachricht („Codena sucht …“), dann die Chat-Runde, dann wird der
Platzhalter durch die Antwort ersetzt. Der Bot antwortet nur im persönlichen Chat und nur Nutzern seines
Tenants, die über ihre E-Mail-Adresse genau einem aktiven Codena-Nutzer zugeordnet sind (E-24).
"""

import asyncio
import logging
import re
from typing import Optional
from urllib.parse import quote, urlparse

import httpx
from sqlalchemy.orm import Session

from codena_models.database import BotConversation, User
from services.chat_bot import core
from services.chat_bot.render import BotReply
from services.chat_bot.settings import TeamsSettings
from services.chat_bot.teams_auth import TeamsAuthError, outbound_token

logger = logging.getLogger(__name__)

PLATFORM = "teams"
THINKING_TEXT = "Codena sucht …"
PERSONAL_ONLY_TEXT = (
    "Codena antwortet nur im persönlichen Chat, weil hier andere mitlesen, "
    "deren Berechtigungen der Bot nicht kennt."
)
UNKNOWN_USER_TEXT = (
    "Ihr Teams-Konto ist keinem Codena-Nutzer zugeordnet. Zugeordnet wird über die E-Mail-Adresse; "
    "bitte wenden Sie sich an Ihre Codena-Administration."
)
BUSY_TEXT = "Ich arbeite noch an Ihrer letzten Frage."
_TAG = re.compile(r"<[^>]+>")
# Je Unterhaltung höchstens eine laufende Frage (je Backend-Prozess).
_busy: set[str] = set()


def _conversation_url(service_url: str, conversation_id: str, suffix: str = "") -> str:
    return f"{service_url.rstrip('/')}/v3/conversations/{quote(conversation_id, safe='')}{suffix}"


async def _connector(
    settings: TeamsSettings, method: str, url: str, body: Optional[dict] = None
) -> Optional[dict]:
    headers = {"Authorization": f"Bearer {await outbound_token(settings)}"}
    async with httpx.AsyncClient(timeout=20.0) as client:
        resp = await client.request(method, url, json=body, headers=headers)
    if resp.status_code >= 400:
        logger.warning(
            "Bot Connector %s %s lieferte %s", method, urlparse(url).path, resp.status_code
        )
        return None
    return resp.json() if resp.content else {}


async def send_activity(
    settings: TeamsSettings, service_url: str, conversation_id: str, activity: dict
) -> Optional[str]:
    result = await _connector(
        settings, "POST", _conversation_url(service_url, conversation_id, "/activities"), activity
    )
    return (result or {}).get("id")


async def update_activity(
    settings: TeamsSettings,
    service_url: str,
    conversation_id: str,
    activity_id: str,
    activity: dict,
) -> bool:
    url = _conversation_url(
        service_url, conversation_id, f"/activities/{quote(activity_id, safe='')}"
    )
    return await _connector(settings, "PUT", url, {**activity, "id": activity_id}) is not None


async def member_email(
    settings: TeamsSettings, service_url: str, conversation_id: str, member_id: str
) -> Optional[str]:
    url = _conversation_url(service_url, conversation_id, f"/members/{quote(member_id, safe='')}")
    member = await _connector(settings, "GET", url) or {}
    return member.get("email") or member.get("userPrincipalName")


def text_activity(text: str) -> dict:
    return {"type": "message", "text": text, "textFormat": "markdown"}


def answer_card(reply: BotReply) -> dict:
    body: list[dict] = [{"type": "TextBlock", "text": reply.text, "wrap": True}]
    if reply.truncated:
        body.append(
            {
                "type": "TextBlock",
                "text": "_Gekürzt – die ganze Antwort steht in Codena._",
                "wrap": True,
                "isSubtle": True,
                "size": "Small",
            }
        )
    if reply.sources:
        body.append(
            {
                "type": "TextBlock",
                "text": "Quellen",
                "weight": "Bolder",
                "size": "Small",
                "spacing": "Medium",
            }
        )
        body.append(
            {
                "type": "TextBlock",
                "text": "\n".join(f"- {label}" for label in reply.sources),
                "wrap": True,
                "size": "Small",
                "isSubtle": True,
            }
        )
    actions: list[dict] = []
    if reply.web_url:
        actions.append(
            {"type": "Action.OpenUrl", "title": "In Codena öffnen", "url": reply.web_url}
        )
    if reply.message_id:
        for title, vote in (("👍 Hilfreich", "up"), ("👎 Nicht hilfreich", "down")):
            actions.append(
                {
                    "type": "Action.Submit",
                    "title": title,
                    "data": {"codena": "feedback", "message_id": reply.message_id, "vote": vote},
                }
            )
    card = {
        "type": "AdaptiveCard",
        "$schema": "http://adaptivecards.io/schemas/adaptive-card.json",
        "version": "1.5",
        "body": body,
        "actions": actions,
        "msteams": {"width": "Full"},
    }
    return {
        "type": "message",
        "attachments": [
            {"contentType": "application/vnd.microsoft.card.adaptive", "content": card}
        ],
    }


def _tenant_of(activity: dict) -> Optional[str]:
    conversation = activity.get("conversation") or {}
    tenant = ((activity.get("channelData") or {}).get("tenant") or {}).get("id")
    return conversation.get("tenantId") or tenant


def question_text(activity: dict) -> str:
    text = _TAG.sub(" ", activity.get("text") or "")
    return re.sub(r"\s+", " ", text).strip()


async def _resolve_user(
    db: Session, settings: TeamsSettings, activity: dict, conv: Optional[BotConversation]
) -> tuple[Optional[User], Optional[BotConversation]]:
    sender = (activity.get("from") or {}).get("id") or ""
    conversation_id = activity["conversation"]["id"]
    if conv and conv.user_id and conv.external_user_id == sender:
        user = db.get(User, conv.user_id)
        if user and user.is_active:
            return user, conv
    email = await member_email(settings, activity["serviceUrl"], conversation_id, sender)
    user = core.find_user_by_email(db, email)
    if user is None:
        return None, conv
    same_user = conv is not None and conv.user_id == user.id
    conv = core.save_conversation(
        db,
        PLATFORM,
        conversation_id,
        tenant_id=_tenant_of(activity),
        service_url=activity["serviceUrl"],
        external_user_id=sender,
        user_id=user.id,
        **({} if same_user else {"session_id": None, "project_id": None}),
    )
    return user, conv


async def _answer(
    db: Session,
    settings: TeamsSettings,
    activity: dict,
    conv: BotConversation,
    user: User,
    text: str,
) -> None:
    service_url, conversation_id = activity["serviceUrl"], activity["conversation"]["id"]
    if conversation_id in _busy:
        await send_activity(settings, service_url, conversation_id, text_activity(BUSY_TEXT))
        return
    _busy.add(conversation_id)
    try:
        await send_activity(settings, service_url, conversation_id, {"type": "typing"})
        placeholder = await send_activity(
            settings, service_url, conversation_id, text_activity(THINKING_TEXT)
        )
        reply = await core.answer_question(db, conv, user, text, allow_code=settings.allow_code)
        card = answer_card(reply)
        if not placeholder or not await update_activity(
            settings, service_url, conversation_id, placeholder, card
        ):
            await send_activity(settings, service_url, conversation_id, card)
    finally:
        _busy.discard(conversation_id)


async def handle_activity(db: Session, settings: TeamsSettings, activity: dict) -> None:
    """Verarbeitet eine geprüfte Aktivität vollständig; Antworten gehen über den Bot Connector."""
    kind = activity.get("type")
    conversation = activity.get("conversation") or {}
    service_url, conversation_id = activity.get("serviceUrl") or "", conversation.get("id")
    if kind not in ("message", "conversationUpdate") or not conversation_id:
        return
    if _tenant_of(activity) != settings.tenant_id:
        logger.warning("Teams-Aktivität aus fremdem Tenant verworfen")
        return
    personal = conversation.get("conversationType") == "personal"
    if kind == "conversationUpdate":
        bot_id = (activity.get("recipient") or {}).get("id")
        added = {m.get("id") for m in activity.get("membersAdded") or []}
        if personal and bot_id in added:
            await send_activity(
                settings, service_url, conversation_id, text_activity(core.HELP_TEXT)
            )
        return
    if not personal:
        await send_activity(
            settings, service_url, conversation_id, text_activity(PERSONAL_ONLY_TEXT)
        )
        return

    conv = core.get_conversation(db, PLATFORM, conversation_id)
    user, conv = await _resolve_user(db, settings, activity, conv)
    if user is None or conv is None:
        await send_activity(
            settings, service_url, conversation_id, text_activity(UNKNOWN_USER_TEXT)
        )
        return
    if conv.service_url != service_url:
        conv.service_url = service_url
        db.commit()

    value = activity.get("value")
    if isinstance(value, dict) and value.get("codena") == "feedback":
        try:
            message_id = int(value.get("message_id"))
        except (TypeError, ValueError):
            return
        note = core.apply_feedback(db, user, message_id, str(value.get("vote")))
        await send_activity(settings, service_url, conversation_id, text_activity(note))
        return

    text = question_text(activity)
    if not text:
        return
    command_reply = core.handle_command(db, conv, user, text)
    if command_reply is not None:
        await send_activity(settings, service_url, conversation_id, text_activity(command_reply))
        return
    await _answer(db, settings, activity, conv, user, text)


async def run_activity(settings: TeamsSettings, activity: dict) -> None:
    """Hintergrundlauf mit eigener DB-Sitzung; Fehler landen im Log, nie beim Bot Connector."""
    from core.db_setup import SessionLocal

    db = SessionLocal()
    try:
        await handle_activity(db, settings, activity)
    except (TeamsAuthError, httpx.HTTPError) as exc:
        logger.warning("Teams-Antwort nicht zustellbar: %s", exc)
    except Exception:
        logger.exception("Teams-Aktivität fehlgeschlagen")
    finally:
        db.close()


_running: set[asyncio.Task] = set()


def schedule_activity(settings: TeamsSettings, activity: dict) -> None:
    task = asyncio.create_task(run_activity(settings, activity))
    _running.add(task)
    task.add_done_callback(_running.discard)
