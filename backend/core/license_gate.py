"""Sperre bei abgelaufener oder fehlender Lizenz (codena_models/licensing.py).

Gesperrt bleiben nur Anmeldung, Lizenz-Upload, Branding und Healthchecks erreichbar sowie
DELETE, damit der Kunde seine Daten entfernen kann. Die Middleware sitzt innerhalb von CORS,
damit das Frontend die Antwort lesen und die Sperrseite zeigen kann. Sie deckt auch /mcp und
die CI-Schnittstelle ab, weil sie vor allen Routern und Mounts läuft.
"""

import logging

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from codena_models.license_state import CachedLicenseStatus
from core.db_setup import SessionLocal

logger = logging.getLogger(__name__)

LOCKED_CODE = "license_locked"
_OPEN_PATHS = {
    "/",
    "/health",
    "/health/live",
    "/version",
    "/config/features",
    "/diagnostics/client-error",
}
_OPEN_PREFIXES = ("/auth/", "/license", "/config/branding")

license_cache = CachedLicenseStatus(SessionLocal)


def _open_when_locked(request: Request) -> bool:
    path = request.url.path
    if request.method in ("OPTIONS", "DELETE"):
        return True
    return path in _OPEN_PATHS or path.startswith(_OPEN_PREFIXES)


async def license_gate_middleware(request: Request, call_next):
    if _open_when_locked(request):
        return await call_next(request)
    try:
        status = await run_in_threadpool(license_cache.get)
    except Exception:
        # Ohne Datenbank läuft ohnehin nichts; die Lizenzprüfung soll dann nicht den eigentlichen Fehler verdecken.
        logger.warning("Lizenzstatus nicht lesbar", exc_info=True)
        return await call_next(request)
    if status.locked:
        return JSONResponse(
            status_code=403,
            content={"detail": status.message, "code": LOCKED_CODE, "license": status.to_public()},
        )
    return await call_next(request)
