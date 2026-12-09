"""Lizenzdatei: Format, Signaturprüfung und Bewertung gegen die Zeit.

Eine Lizenz ist eine JSON-Datei mit einer Ed25519-signierten Nutzlast. Den privaten Schlüssel
hält nur Codena (`scripts/codena_license.py`); im Image stehen ausschließlich die öffentlichen
Schlüssel aus `TRUSTED_KEYS`. Dieses Modul ist bewusst frei von Datenbank-Importen, damit das
Signierwerkzeug ohne SQLAlchemy läuft; das Lesen aus der Datenbank steht in `license_state.py`.

Bewertung (`evaluate`):
- Bis `valid_until` (einschließlich, UTC) gilt die Lizenz; ab `WARN_DAYS` davor mit Hinweis.
- Danach `grace_days` Nachfrist mit vollem Funktionsumfang und deutlichem Hinweis, dann Sperre.
- Die Zeit ist der späteste bekannte Zeitpunkt (Systemuhr, Ausstellungszeit, Zeitzeugen aus der
  Datenbank). Liegt die Systemuhr um mehr als `CLOCK_TOLERANCE` davor, wurde sie zurückgestellt:
  Sperre, bis die Uhr stimmt oder eine später ausgestellte Lizenz eingespielt wird.
- Ohne Lizenz sperrt nur ein Image, das mit `CODENA_LICENSE_REQUIRED=1` gebaut wurde
  (Markierungsdatei `REQUIRED_MARKER`); Entwicklungs- und Bestandsinstallationen laufen weiter.
"""

from __future__ import annotations

import base64
import json
import uuid
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Any, Mapping, Optional

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

FORMAT = "codena-license/1"
KINDS = ("trial", "full")
WARN_DAYS = 14
CLOCK_TOLERANCE = timedelta(hours=24)
MAX_LICENSE_BYTES = 8 * 1024
REQUIRED_MARKER = Path("/etc/codena/license-required")

# key_id -> öffentlicher Ed25519-Schlüssel (32 Byte, base64). Ein neuer Schlüssel kommt dazu,
# alte bleiben, solange ausgestellte Lizenzen mit ihnen signiert sind.
TRUSTED_KEYS: dict[str, str] = {
    "codena-2026-12": "xpQi9b+nlcGgxTXbQMMkygaus6q1Z15KQQ3s4L+PMuU=",
}

STATE_MODES = {
    "unlicensed": "full",
    "valid": "full",
    "expiring": "full",
    "grace": "full",
    "expired": "locked",
    "missing": "locked",
    "invalid": "locked",
    "not_yet_valid": "locked",
    "clock_rollback": "locked",
}


class LicenseError(ValueError):
    pass


@dataclass(frozen=True)
class License:
    license_id: str
    customer: str
    kind: str
    issued_at: datetime
    valid_from: date
    valid_until: Optional[date]
    grace_days: int
    key_id: str

    @property
    def expires_at(self) -> Optional[datetime]:
        """Erster Zeitpunkt nach dem letzten gültigen Tag."""
        if self.valid_until is None:
            return None
        return datetime.combine(self.valid_until + timedelta(days=1), time.min, tzinfo=timezone.utc)

    @property
    def locks_at(self) -> Optional[datetime]:
        expires = self.expires_at
        return None if expires is None else expires + timedelta(days=self.grace_days)

    def to_dict(self) -> dict[str, Any]:
        return {
            "license_id": self.license_id,
            "customer": self.customer,
            "kind": self.kind,
            "issued_at": self.issued_at.isoformat(),
            "valid_from": self.valid_from.isoformat(),
            "valid_until": self.valid_until.isoformat() if self.valid_until else None,
            "grace_days": self.grace_days,
            "key_id": self.key_id,
        }


@dataclass(frozen=True)
class LicenseStatus:
    state: str
    license: Optional[License]
    required: bool
    effective_now: datetime
    message: str
    clock_witness: Optional[datetime] = None

    @property
    def mode(self) -> str:
        return STATE_MODES[self.state]

    @property
    def locked(self) -> bool:
        return self.mode == "locked"

    @property
    def days_left(self) -> Optional[int]:
        """Volle Tage bis zur Sperre (Ablauf plus Nachfrist); None ohne Enddatum."""
        if self.license is None or self.license.locks_at is None:
            return None
        return max(0, (self.license.locks_at - self.effective_now).days)

    def to_public(self) -> dict[str, Any]:
        lic = self.license
        return {
            "state": self.state,
            "mode": self.mode,
            "required": self.required,
            "message": self.message,
            "customer": lic.customer if lic else None,
            "kind": lic.kind if lic else None,
            "valid_until": lic.valid_until.isoformat() if lic and lic.valid_until else None,
            "locks_at": lic.locks_at.isoformat() if lic and lic.locks_at else None,
            "days_left": self.days_left,
        }


def _b64e(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def _b64d(text: str) -> bytes:
    if not isinstance(text, str):
        raise LicenseError("Lizenzdatei ist beschädigt.")
    try:
        return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
    except (ValueError, TypeError) as exc:
        raise LicenseError("Lizenzdatei ist beschädigt.") from exc


def _public_key(key_id: str, keys: Mapping[str, str]) -> Ed25519PublicKey:
    raw = keys.get(key_id)
    if raw is None:
        raise LicenseError("Lizenz ist mit einem unbekannten Schlüssel signiert.")
    return Ed25519PublicKey.from_public_bytes(base64.b64decode(raw))


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _payload_to_license(payload: Mapping[str, Any], key_id: str) -> License:
    try:
        kind = str(payload["kind"])
        if kind not in KINDS:
            raise LicenseError(f"Unbekannte Lizenzart: {kind}")
        until = payload.get("valid_until")
        grace = int(payload.get("grace_days", 0))
        if grace < 0 or grace > 365:
            raise LicenseError("Nachfrist außerhalb von 0–365 Tagen.")
        lic = License(
            license_id=str(payload["license_id"]),
            customer=str(payload["customer"]).strip(),
            kind=kind,
            issued_at=_aware(datetime.fromisoformat(payload["issued_at"])),
            valid_from=date.fromisoformat(payload["valid_from"]),
            valid_until=date.fromisoformat(until) if until else None,
            grace_days=grace,
            key_id=key_id,
        )
    except LicenseError:
        raise
    except (KeyError, TypeError, ValueError) as exc:
        raise LicenseError("Lizenzinhalt ist unvollständig oder fehlerhaft.") from exc
    if not lic.customer:
        raise LicenseError("Lizenz nennt keinen Kunden.")
    if lic.kind == "trial" and lic.valid_until is None:
        raise LicenseError("Eine Testlizenz braucht ein Enddatum.")
    if lic.valid_until is not None and lic.valid_until < lic.valid_from:
        raise LicenseError("Enddatum liegt vor dem Beginn.")
    return lic


def parse_license(text: str, keys: Optional[Mapping[str, str]] = None) -> License:
    """Prüft Format und Signatur und gibt die Lizenz zurück. Wirft LicenseError."""
    keys = TRUSTED_KEYS if keys is None else keys
    if len(text.encode("utf-8")) > MAX_LICENSE_BYTES:
        raise LicenseError("Lizenzdatei ist zu groß.")
    try:
        envelope = json.loads(text)
    except ValueError as exc:
        raise LicenseError("Lizenzdatei ist kein gültiges JSON.") from exc
    if not isinstance(envelope, dict) or envelope.get("format") != FORMAT:
        raise LicenseError("Unbekanntes Lizenzformat.")
    key_id = str(envelope.get("key_id", ""))
    payload_bytes = _b64d(envelope.get("payload"))
    signature = _b64d(envelope.get("signature"))
    try:
        _public_key(key_id, keys).verify(signature, payload_bytes)
    except InvalidSignature as exc:
        raise LicenseError("Signatur der Lizenz ist ungültig.") from exc
    try:
        payload = json.loads(payload_bytes)
    except ValueError as exc:
        raise LicenseError("Lizenzinhalt ist kein gültiges JSON.") from exc
    if not isinstance(payload, dict):
        raise LicenseError("Lizenzinhalt ist fehlerhaft.")
    return _payload_to_license(payload, key_id)


def sign_license(
    private_key: Ed25519PrivateKey,
    key_id: str,
    *,
    customer: str,
    valid_until: Optional[date],
    kind: str = "trial",
    valid_from: Optional[date] = None,
    grace_days: int = 7,
    issued_at: Optional[datetime] = None,
    license_id: Optional[str] = None,
) -> str:
    """Erzeugt den Text einer Lizenzdatei (nur für das Signierwerkzeug und Tests)."""
    issued = _aware(issued_at or datetime.now(timezone.utc)).replace(microsecond=0)
    payload = {
        "license_id": license_id or str(uuid.uuid4()),
        "customer": customer,
        "kind": kind,
        "issued_at": issued.isoformat(),
        "valid_from": (valid_from or issued.date()).isoformat(),
        "valid_until": valid_until.isoformat() if valid_until else None,
        "grace_days": grace_days,
    }
    # Vor dem Signieren selbst prüfen, damit keine Datei entsteht, die das Backend ablehnt.
    _payload_to_license(payload, key_id)
    payload_bytes = json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")
    envelope = {
        "format": FORMAT,
        "key_id": key_id,
        "payload": _b64e(payload_bytes),
        "signature": _b64e(private_key.sign(payload_bytes)),
    }
    return json.dumps(envelope, indent=2) + "\n"


def license_required() -> bool:
    return REQUIRED_MARKER.exists()


def _fmt(day: date) -> str:
    return day.strftime("%d.%m.%Y")


def evaluate(
    license_text: Optional[str],
    *,
    now: Optional[datetime] = None,
    witness: Optional[datetime] = None,
    required: Optional[bool] = None,
    keys: Optional[Mapping[str, str]] = None,
) -> LicenseStatus:
    """Bewertet die gespeicherte Lizenz. `witness` ist der späteste schon erreichte Zeitpunkt."""
    now = _aware(now or datetime.now(timezone.utc))
    required = license_required() if required is None else required
    witness = _aware(witness) if witness else None

    def status(
        state: str, lic: Optional[License], effective: datetime, message: str
    ) -> LicenseStatus:
        return LicenseStatus(state, lic, required, effective, message, witness)

    if not license_text:
        if required:
            return status("missing", None, now, "Keine Lizenz eingespielt. Codena ist gesperrt.")
        return status("unlicensed", None, now, "")
    try:
        lic = parse_license(license_text, keys)
    except LicenseError as exc:
        return status("invalid", None, now, f"Lizenz ungültig: {exc}")

    witnesses = [w for w in (witness, lic.issued_at) if w is not None]
    latest = max(witnesses)
    effective = max(now, latest)
    if now < latest - CLOCK_TOLERANCE:
        return status(
            "clock_rollback",
            lic,
            effective,
            f"Die Systemuhr ({now:%d.%m.%Y %H:%M} UTC) liegt vor einem bereits erreichten Zeitpunkt "
            f"({latest:%d.%m.%Y %H:%M} UTC). Bitte die Uhr korrigieren.",
        )
    if effective.date() < lic.valid_from:
        return status(
            "not_yet_valid", lic, effective, f"Die Lizenz gilt erst ab {_fmt(lic.valid_from)}."
        )
    if lic.valid_until is None:
        return status("valid", lic, effective, "")
    if effective >= lic.locks_at:
        return status(
            "expired",
            lic,
            effective,
            f"Die Lizenz ist am {_fmt(lic.valid_until)} abgelaufen. Codena ist gesperrt.",
        )
    if effective >= lic.expires_at:
        lock_day = (lic.locks_at - timedelta(days=1)).date()
        return status(
            "grace",
            lic,
            effective,
            f"Die Lizenz ist am {_fmt(lic.valid_until)} abgelaufen. Nach dem {_fmt(lock_day)} wird Codena gesperrt.",
        )
    if lic.expires_at - effective <= timedelta(days=WARN_DAYS):
        return status(
            "expiring", lic, effective, f"Die Lizenz läuft am {_fmt(lic.valid_until)} ab."
        )
    return status("valid", lic, effective, "")
