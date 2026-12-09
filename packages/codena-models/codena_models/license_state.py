"""Gespeicherte Lizenz lesen und bewerten; gemeinsam für Backend und Parser-Worker.

Zeitzeugen gegen eine zurückgestellte Systemuhr: die höchste je gesehene Uhrzeit
(`license_state.clock_high_water`, nur steigend), die letzte Anmeldung und der letzte Sync.
Wer eine davon per SQL zurücksetzt, hat die anderen noch gegen sich.
"""

from __future__ import annotations

import threading
import time as _time
from datetime import datetime, timezone
from typing import Callable, Optional

from sqlalchemy import func, update
from sqlalchemy.orm import Session

from .database import KnowledgeSource, LicenseState, User
from .licensing import LicenseError, LicenseStatus, evaluate, parse_license

LICENSE_STATE_ID = 1


def _clock_witness(db: Session, row: Optional[LicenseState]) -> Optional[datetime]:
    candidates = [
        row.clock_high_water if row else None,
        db.query(func.max(User.last_login_at)).scalar(),
        db.query(func.max(KnowledgeSource.last_synced_at)).scalar(),
    ]
    values = [
        v if v.tzinfo else v.replace(tzinfo=timezone.utc) for v in candidates if v is not None
    ]
    return max(values) if values else None


def load_status(
    db: Session, *, now: Optional[datetime] = None, advance_clock: bool = True
) -> LicenseStatus:
    now = now or datetime.now(timezone.utc)
    row = db.get(LicenseState, LICENSE_STATE_ID)
    status = evaluate(row.license_text if row else None, now=now, witness=_clock_witness(db, row))
    if advance_clock and row is not None and status.state != "clock_rollback":
        db.execute(
            update(LicenseState)
            .where(LicenseState.id == LICENSE_STATE_ID)
            .where(
                (LicenseState.clock_high_water.is_(None)) | (LicenseState.clock_high_water < now)
            )
            .values(clock_high_water=now)
        )
        db.commit()
    return status


def install_license(
    db: Session, text: str, user_id: Optional[int], *, now: Optional[datetime] = None
) -> LicenseStatus:
    """Speichert eine neue Lizenz. Abgelaufene, ungültige oder noch nicht gültige werden abgelehnt.

    Eine später als die bisherige ausgestellte Lizenz setzt die Uhrmarke zurück: Nur Codena kann
    Lizenzen ausstellen, also hebt eine frische Lizenz eine Sperre wegen einer zuvor vorgestellten
    Uhr auf, das erneute Einspielen der alten nicht.
    """
    now = now or datetime.now(timezone.utc)
    text = text.strip()
    lic = parse_license(text)
    row = db.get(LicenseState, LICENSE_STATE_ID)
    high_water = row.clock_high_water if row else None
    if high_water is not None and high_water.tzinfo is None:
        high_water = high_water.replace(tzinfo=timezone.utc)
    if high_water is not None and lic.issued_at > _installed_issued_at(row):
        high_water = None
    witness = _clock_witness(db, None)
    if high_water is not None:
        witness = max(witness, high_water) if witness else high_water
    status = evaluate(text, now=now, witness=witness)
    if status.state in ("expired", "not_yet_valid", "clock_rollback"):
        raise LicenseError(status.message)
    if row is None:
        row = LicenseState(id=LICENSE_STATE_ID)
        db.add(row)
    row.license_text = text
    row.installed_at = now
    row.installed_by_user_id = user_id
    row.clock_high_water = max(now, high_water) if high_water else now
    db.commit()
    return status


def _installed_issued_at(row: Optional[LicenseState]) -> datetime:
    try:
        return (
            parse_license(row.license_text).issued_at
            if row and row.license_text
            else datetime.min.replace(tzinfo=timezone.utc)
        )
    except LicenseError:
        return datetime.min.replace(tzinfo=timezone.utc)


class CachedLicenseStatus:
    """Prozessweiter Zwischenspeicher, damit nicht jede Anfrage die Datenbank fragt."""

    def __init__(self, session_factory: Callable[[], Session], ttl_seconds: float = 30.0):
        self._session_factory = session_factory
        self._ttl = ttl_seconds
        self._lock = threading.Lock()
        self._status: Optional[LicenseStatus] = None
        self._loaded_at = 0.0

    def get(self) -> LicenseStatus:
        with self._lock:
            if self._status is not None and _time.monotonic() - self._loaded_at < self._ttl:
                return self._status
        db = self._session_factory()
        try:
            status = load_status(db)
        finally:
            db.close()
        with self._lock:
            self._status = status
            self._loaded_at = _time.monotonic()
        return status

    def invalidate(self) -> None:
        with self._lock:
            self._status = None
