"""OpenProject-Adressen, Schlüssel und Feldregeln, gemeinsam für Import (Parser) und Webansicht/Verbindungstest (Backend)."""

from __future__ import annotations

import re
from urllib.parse import urlsplit

API_PATH = "/api/v3"
# Basic Auth: Der Benutzername ist wörtlich „apikey“, das Kennwort das API-Token.
TOKEN_USER = "apikey"
_CUSTOM_FIELD = re.compile(r"customField\d+")
# ``/work_packages/12``, ``/wp/12``, ``/projects/x/work_packages/12/overview``, ``/work_packages/details/12``.
_WORK_PACKAGE_PATH = re.compile(r"/(?:work_packages|wp)/(?:details/)?(\d+)(?:/|$)")


def openproject_base_url(url: str | None) -> str:
    """Basisadresse der Instanz (mit Kontextpfad) ohne ``/api/v3``."""
    base = (url or "").strip().rstrip("/")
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
        raise ValueError(
            "OpenProject braucht eine HTTP(S)-Adresse ohne Zugangsdaten und Parameter."
        )
    return base


def work_package_key(work_package_id: int | str) -> str:
    """Index-Schlüssel (``DocumentChunk.file_path``) eines Arbeitspakets."""
    return f"work_packages/{work_package_id}"


def work_package_id_from_url(url: str) -> str | None:
    match = _WORK_PACKAGE_PATH.search(urlsplit(url).path)
    return match.group(1) if match else None


def work_package_url(base: str, work_package_id: int | str) -> str:
    return f"{base}/work_packages/{work_package_id}"


def work_package_ref(work_package: dict) -> str:
    """Kennung, wie sie Nutzer lesen: projektbezogen (``PROJ-42``), sonst ``#123``."""
    display = str(work_package.get("displayId") or "")
    number = str(work_package.get("id") or "")
    return display if display and display != number else f"#{number}"


def href_id(link: dict | None) -> str | None:
    """Letztes Segment eines HAL-Verweises (``/api/v3/statuses/3`` → ``3``)."""
    href = (link or {}).get("href")
    return str(href).rstrip("/").rsplit("/", 1)[-1] if href else None


def link_title(work_package: dict, name: str) -> str:
    link = (work_package.get("_links") or {}).get(name)
    return str((link or {}).get("title") or "").strip()


def custom_fields(work_package: dict, schema: dict) -> list[tuple[str, str, list[str]]]:
    """``(Schlüssel, Name, Werte)`` aller gefüllten benutzerdefinierten Felder in Schema-Reihenfolge.

    Die API nennt Felder nur ``customFieldN``; Name und Typ stehen im Schema (je Projekt und Typ). Je nach Typ
    steht der Wert direkt im Arbeitspaket, als formatierter Text oder als Verweis (auch mehrere) in ``_links``.
    """
    links = work_package.get("_links") or {}
    result: list[tuple[str, str, list[str]]] = []
    for key, definition in schema.items():
        if not _CUSTOM_FIELD.fullmatch(key) or not isinstance(definition, dict):
            continue
        name = str(definition.get("name") or key)
        if key in links:
            linked = links[key] if isinstance(links[key], list) else [links[key]]
            values = [str((item or {}).get("title") or "") for item in linked]
        else:
            value = work_package.get(key)
            if isinstance(value, dict):
                value = value.get("raw")
            if isinstance(value, bool):
                value = "Yes" if value else "No"
            values = [] if value is None else [str(value)]
        values = [value.strip() for value in values if value.strip()]
        if values:
            result.append((key, name, values))
    return result
