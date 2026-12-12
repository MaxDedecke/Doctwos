"""Eingang des Teams-Bots (O-049, E-24): nimmt Aktivitäten des Bot Connectors an.

Ohne Sitzungs-Cookie: Die Anfrage weist sich mit dem signierten Token des Bot Connectors aus
(`services/chat_bot/teams_auth.py`). Die Antwort kommt sofort, die Frage läuft im Hintergrund weiter und
wird über den Bot Connector beantwortet, weil Teams nur wenige Sekunden auf die Quittung wartet.
"""

import logging

from fastapi import APIRouter, HTTPException, Request, Response

from services.chat_bot import teams
from services.chat_bot.settings import teams_settings
from services.chat_bot.teams_auth import TeamsAuthError, verify_inbound_token

logger = logging.getLogger(__name__)
router = APIRouter(tags=["bot"])

MAX_ACTIVITY_BYTES = 256 * 1024


@router.post("/bot/teams/messages")
async def teams_messages(request: Request) -> Response:
    settings = teams_settings()
    if not settings.enabled or not settings.complete:
        raise HTTPException(status_code=404, detail="Teams-Bot ist nicht eingeschaltet")
    raw = await request.body()
    if len(raw) > MAX_ACTIVITY_BYTES:
        raise HTTPException(status_code=413, detail="Aktivität zu groß")
    try:
        activity = await request.json()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Kein JSON") from exc
    if not isinstance(activity, dict):
        raise HTTPException(status_code=400, detail="Keine Aktivität")
    service_url = str(activity.get("serviceUrl") or "")
    if not service_url.startswith("https://"):
        raise HTTPException(status_code=400, detail="Antwortadresse fehlt")
    try:
        await verify_inbound_token(
            request.headers.get("authorization"),
            settings,
            channel_id=str(activity.get("channelId") or ""),
            service_url=service_url,
        )
    except TeamsAuthError as exc:
        logger.warning("Teams-Aktivität abgewiesen: %s", exc)
        raise HTTPException(status_code=401, detail="Nicht autorisiert") from exc
    teams.schedule_activity(settings, activity)
    return Response(status_code=200)
