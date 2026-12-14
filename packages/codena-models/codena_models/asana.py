"""Asana-Adressen und Schlüssel, gemeinsam für Import (Parser) und Webansicht/Verbindungstest (Backend)."""

from __future__ import annotations

import re
from urllib.parse import urlsplit

DEFAULT_BASE_URL = "https://app.asana.com"
API_PATH = "/api/1.0"

# Permalinks: alt ``/0/<projekt>/<task>[/f]``, neu ``/1/<workspace>/project/<projekt>/task/<task>``.
_NEW_LINK = re.compile(r"/task/(\d+)(?:/|$)")
_OLD_LINK = re.compile(r"^/0/\d+/(\d+)(?:/f)?/?$")


def asana_base_url(url: str | None) -> str:
    """Basisadresse ohne ``/api/1.0``; ohne Angabe die Asana-Cloud."""
    base = (url or "").strip().rstrip("/") or DEFAULT_BASE_URL
    if base.endswith(API_PATH):
        base = base[: -len(API_PATH)]
    parsed = urlsplit(base)
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.netloc
        or parsed.username
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError("Asana braucht eine HTTP(S)-Adresse ohne Zugangsdaten und Parameter.")
    return base


def task_key(gid: str) -> str:
    """Index-Schlüssel (``DocumentChunk.file_path``) eines Tasks."""
    return f"tasks/{gid}"


def task_gid_from_url(url: str) -> str | None:
    path = urlsplit(url).path
    match = _NEW_LINK.search(path) or _OLD_LINK.match(path)
    return match.group(1) if match else None
