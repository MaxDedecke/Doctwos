"""Tokens zwischen Microsoft Teams und Codena.

Eingehend: Der Bot Connector signiert jede Aktivität mit einem JWT. Geprüft werden Signatur (Schlüssel des
Bot Frameworks oder, bei Single-Tenant-Registrierungen, des eigenen Entra-Tenants), Aussteller, Zielgruppe
(App-ID), Ablauf, die Kanal-Freigabe des Schlüssels (`endorsements`) und die Antwortadresse (`serviceurl`).
Ausgehend: Client-Credentials gegen den eigenen Tenant, Scope des Bot Frameworks.

Algorithmus fest RS256 statt dem `alg`-Header zu folgen (Alg-Confusion-Schutz wie in `core/oidc.py`).
"""

import json
import logging
import time
from typing import Optional

import httpx
from joserfc import jwt as jose_jwt
from joserfc.errors import InvalidKeyIdError, JoseError
from joserfc.jwk import KeySet
from joserfc.jws import extract_compact
from joserfc.jwt import JWTClaimsRegistry

from services.chat_bot.settings import TeamsSettings

logger = logging.getLogger(__name__)

BOT_FRAMEWORK_ISSUER = "https://api.botframework.com"
BOT_FRAMEWORK_METADATA = "https://login.botframework.com/v1/.well-known/openidconfiguration"
BOT_FRAMEWORK_SCOPE = "https://api.botframework.com/.default"
# Der Bot Connector empfiehlt fünf Minuten Toleranz für Uhrabweichungen.
LEEWAY_SECONDS = 300
JWKS_TTL_SECONDS = 24 * 3600
JWKS_MIN_REFRESH_SECONDS = 60

_jwks_cache: dict[str, tuple[float, dict]] = {}
_token_cache: dict[str, tuple[float, str]] = {}


class TeamsAuthError(Exception):
    pass


def _tenant_issuers(tenant_id: str) -> set[str]:
    return {
        f"https://sts.windows.net/{tenant_id}/",
        f"https://login.microsoftonline.com/{tenant_id}/v2.0",
    }


def _metadata_url(issuer: str, tenant_id: str) -> str:
    if issuer == BOT_FRAMEWORK_ISSUER:
        return BOT_FRAMEWORK_METADATA
    return f"https://login.microsoftonline.com/{tenant_id}/v2.0/.well-known/openid-configuration"


async def _fetch_jwks(metadata_url: str, *, force: bool = False) -> dict:
    now = time.monotonic()
    cached = _jwks_cache.get(metadata_url)
    if cached and not force and now - cached[0] < JWKS_TTL_SECONDS:
        return cached[1]
    if cached and force and now - cached[0] < JWKS_MIN_REFRESH_SECONDS:
        return cached[1]
    async with httpx.AsyncClient(timeout=10.0) as client:
        meta = await client.get(metadata_url)
        meta.raise_for_status()
        keys = await client.get(meta.json()["jwks_uri"])
        keys.raise_for_status()
        jwks = keys.json()
    _jwks_cache[metadata_url] = (now, jwks)
    return jwks


def _unverified_issuer(token: str) -> str:
    try:
        payload = extract_compact(token.encode()).payload
        return str(json.loads(payload).get("iss") or "")
    except (JoseError, ValueError, AttributeError) as exc:
        raise TeamsAuthError("Token unlesbar") from exc


async def verify_inbound_token(
    authorization: Optional[str], settings: TeamsSettings, *, channel_id: str, service_url: str
) -> dict:
    """Prüft den Bearer-Token einer eingehenden Aktivität und liefert seine Claims."""
    if not authorization or not authorization.lower().startswith("bearer "):
        raise TeamsAuthError("Token fehlt")
    token = authorization[7:].strip()
    issuer = _unverified_issuer(token)
    allowed = {BOT_FRAMEWORK_ISSUER} | _tenant_issuers(settings.tenant_id)
    if issuer not in allowed:
        raise TeamsAuthError("Aussteller nicht erlaubt")
    metadata_url = _metadata_url(issuer, settings.tenant_id)
    try:
        key_set = KeySet.import_key_set(await _fetch_jwks(metadata_url))
        try:
            decoded = jose_jwt.decode(token, key_set, algorithms=["RS256"])
        except InvalidKeyIdError:
            key_set = KeySet.import_key_set(await _fetch_jwks(metadata_url, force=True))
            decoded = jose_jwt.decode(token, key_set, algorithms=["RS256"])
        JWTClaimsRegistry(
            leeway=LEEWAY_SECONDS,
            iss={"essential": True, "value": issuer},
            aud={"essential": True, "value": settings.app_id},
            exp={"essential": True},
        ).validate(decoded.claims)
    except httpx.HTTPError as exc:
        logger.warning("Schlüssel für Teams-Tokens nicht abrufbar: %s", exc)
        raise TeamsAuthError("Schlüssel nicht abrufbar") from exc
    except JoseError as exc:
        raise TeamsAuthError(f"Token ungültig: {exc}") from exc

    kid = decoded.header.get("kid")
    endorsements = key_set.get_by_kid(kid).as_dict().get("endorsements") if kid else None
    if endorsements is not None and channel_id not in endorsements:
        raise TeamsAuthError("Schlüssel ist für diesen Kanal nicht freigegeben")
    claimed_url = decoded.claims.get("serviceurl") or decoded.claims.get("serviceUrl")
    if claimed_url and claimed_url.rstrip("/") != service_url.rstrip("/"):
        raise TeamsAuthError("Antwortadresse passt nicht zum Token")
    return dict(decoded.claims)


async def outbound_token(settings: TeamsSettings) -> str:
    """Zugriffstoken für Antworten an den Bot Connector, bis kurz vor Ablauf zwischengespeichert."""
    now = time.monotonic()
    cached = _token_cache.get(settings.app_id)
    if cached and cached[0] > now:
        return cached[1]
    url = f"https://login.microsoftonline.com/{settings.tenant_id}/oauth2/v2.0/token"
    async with httpx.AsyncClient(timeout=15.0) as client:
        resp = await client.post(
            url,
            data={
                "grant_type": "client_credentials",
                "client_id": settings.app_id,
                "client_secret": settings.app_password,
                "scope": BOT_FRAMEWORK_SCOPE,
            },
        )
    if resp.status_code != 200:
        logger.warning("Teams-Token-Abruf lieferte %s", resp.status_code)
        raise TeamsAuthError("Anmeldung beim Bot Framework fehlgeschlagen")
    body = resp.json()
    token = body["access_token"]
    _token_cache[settings.app_id] = (now + max(60, int(body.get("expires_in", 3600)) - 300), token)
    return token
