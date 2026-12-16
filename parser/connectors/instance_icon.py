"""Favicon der angebundenen Instanz (Jira, Confluence, GitLab, OpenProject …) als Symbol der Wissensquelle.

Codena liefert keine Herstellerlogos aus. Stattdessen holt der Sync einmal das Favicon des Systems, mit dem der
Connector ohnehin spricht, und speichert es als Data-URL an der Quelle (``KnowledgeSource.instance_icon``). Das
Frontend zeigt es als ``<img>``; fehlt es, zeigt es sein eigenes Symbol der Quellart.

Grenzen mit Absicht:

- ohne Zugangsdaten und Cookies (Favicons sind öffentlich; ein Token gehört nicht in diese Anfrage);
- nur derselbe Host wie die Quelle, Weiterleitungen nur dorthin (eine SSO-Anmeldeseite hätte ein fremdes Symbol);
- höchstens 64 KB, nur Bildformate, die am Inhalt erkannt werden; SVG ohne Skript und Ereignisattribute;
- Fehler brechen den Sync nie ab, ein Fehlversuch wird nach einem Tag wiederholt, ein Treffer nach sieben Tagen;
- ``CODENA_SOURCE_ICONS=0`` schaltet das Laden ab.
"""

from __future__ import annotations

import base64
import logging
import os
import re
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

import httpx

from .tls import resolve_verify

logger = logging.getLogger(__name__)

MAX_ICON_BYTES = 64 * 1024
_MAX_PAGE_BYTES = 256 * 1024
_MAX_REDIRECTS = 3
_TIMEOUT = httpx.Timeout(5.0, connect=3.0)
_REFRESH_AFTER = timedelta(days=7)
_RETRY_AFTER = timedelta(days=1)
# Quellarten mit einem HTTP-System dahinter; Asana ist ein Clouddienst ohne eigene URL an der Quelle.
_URL_TYPES = frozenset({"jira", "confluence", "gitlabissues", "openproject", "webdav"})
_FIXED_ORIGINS = {"asana": "https://app.asana.com"}
_UNSAFE_SVG = re.compile(r"<script|<foreignobject|javascript:|\son[a-z]+\s*=", re.IGNORECASE)


def enabled() -> bool:
    return os.getenv("CODENA_SOURCE_ICONS", "1").strip().lower() not in {"0", "false", "no", "off"}


def icon_base(source_type: str | None, url: str | None) -> str | None:
    """Seite, auf der das Favicon gesucht wird: die URL der Quelle ohne Zugangsdaten, Query und Fragment."""
    kind = (source_type or "").strip().lower()
    if kind in _FIXED_ORIGINS:
        return _FIXED_ORIGINS[kind]
    if kind not in _URL_TYPES and kind != "git":
        return None
    parts = urlsplit((url or "").strip())
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        return None
    host = parts.hostname + (f":{parts.port}" if parts.port else "")
    # Git: die URL zeigt auf ein Repository; das Favicon gehört zum Server (GitLab, Gitea, Bitbucket …).
    path = "" if kind == "git" else parts.path.rstrip("/")
    return f"{parts.scheme}://{host}{path}"


def needs_refresh(stored: dict | None, base: str, now: datetime) -> bool:
    if not isinstance(stored, dict) or stored.get("origin") != base:
        return True
    try:
        checked = datetime.fromisoformat(str(stored.get("checked_at")))
    except ValueError:
        return True
    if checked.tzinfo is None:
        checked = checked.replace(tzinfo=timezone.utc)
    return now - checked >= (_REFRESH_AFTER if stored.get("data_url") else _RETRY_AFTER)


def image_mime(content: bytes) -> str | None:
    """Bildformat am Inhalt, nicht am Content-Type des Servers."""
    if content.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if content[:4] in (b"\x00\x00\x01\x00", b"\x00\x00\x02\x00"):
        return "image/x-icon"
    if content[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if content.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if content[:4] == b"RIFF" and content[8:12] == b"WEBP":
        return "image/webp"
    head = content[:1024].lstrip().lower()
    if head.startswith(b"<svg") or (
        head.startswith(b"<?xml") and b"<svg" in content[:4096].lower()
    ):
        text = content.decode("utf-8", "replace")
        return None if _UNSAFE_SVG.search(text) else "image/svg+xml"
    return None


class _IconLinks(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.links: list[dict[str, str]] = []

    def handle_starttag(self, tag, attrs):
        if tag.lower() != "link":
            return
        values = {k.lower(): (v or "") for k, v in attrs}
        rel = values.get("rel", "").lower().split()
        if "icon" in rel or "apple-touch-icon" in rel:
            self.links.append(values)


def icon_candidates(html: str, page_url: str) -> list[str]:
    """``<link rel="icon">``-Ziele der Seite, das schärfste zuerst: SVG, dann PNG nach Größe, dann der Rest."""
    parser = _IconLinks()
    try:
        parser.feed(html)
    except Exception:  # kaputtes HTML: was bis dahin gefunden wurde, reicht
        pass

    def score(link: dict[str, str]) -> tuple[int, int]:
        href = link.get("href", "").lower()
        kind = link.get("type", "").lower()
        if "svg" in kind or href.endswith(".svg"):
            return (3, 0)
        sizes = [int(n) for n in re.findall(r"(\d+)x\d+", link.get("sizes", ""))]
        size = max(sizes) if sizes else 16
        if "apple-touch-icon" in link.get("rel", "").lower():
            return (1, size)
        return (2, min(size, 64))

    ordered = sorted((link for link in parser.links if link.get("href")), key=score, reverse=True)
    return [urljoin(page_url, link["href"]) for link in ordered]


def _same_host(url: str, base: str) -> bool:
    a, b = urlsplit(url), urlsplit(base)
    return a.scheme in {"http", "https"} and a.hostname == b.hostname


async def _get(
    client: httpx.AsyncClient, url: str, base: str, limit: int
) -> tuple[str, bytes] | None:
    """GET mit Weiterleitungen nur auf denselben Host; Inhalt höchstens ``limit`` Bytes, sonst None."""
    for _ in range(_MAX_REDIRECTS + 1):
        if not _same_host(url, base):
            return None
        async with client.stream("GET", url) as response:
            if response.is_redirect:
                url = urljoin(url, response.headers.get("location", ""))
                continue
            if response.status_code != 200:
                return None
            body = b""
            async for chunk in response.aiter_bytes():
                body += chunk
                if len(body) > limit:
                    return None
            return str(response.url), body
    return None


async def fetch_icon(base: str, verify) -> str | None:
    """Data-URL des Favicons von ``base`` oder None."""
    headers = {"User-Agent": "Codena", "Accept": "text/html,image/*;q=0.9,*/*;q=0.5"}
    async with httpx.AsyncClient(
        verify=verify, timeout=_TIMEOUT, follow_redirects=False, headers=headers
    ) as client:
        candidates: list[str] = []
        page = await _get(client, base + "/", base, _MAX_PAGE_BYTES)
        if page is not None:
            candidates = icon_candidates(page[1].decode("utf-8", "replace"), page[0])
        parts = urlsplit(base)
        root = f"{parts.scheme}://{parts.netloc}"
        candidates += [f"{base}/favicon.ico", f"{root}/favicon.ico"]
        seen: set[str] = set()
        for url in candidates:
            if url in seen:
                continue
            seen.add(url)
            fetched = await _get(client, url, base, MAX_ICON_BYTES)
            if fetched is None:
                continue
            mime = image_mime(fetched[1])
            if mime:
                return f"data:{mime};base64,{base64.b64encode(fetched[1]).decode('ascii')}"
    return None


async def refresh_instance_icon(db, source, *, now: datetime | None = None) -> None:
    """Favicon der Quelle laden, wenn es fehlt, veraltet ist oder die URL sich geändert hat. Wirft nie."""
    try:
        if not enabled():
            return
        base = icon_base(source.type, source.url)
        if base is None:
            return
        now = now or datetime.now(timezone.utc)
        if not needs_refresh(source.instance_icon, base, now):
            return
        spaces = source.spaces if isinstance(source.spaces, dict) else None
        try:
            data_url = await fetch_icon(base, resolve_verify(spaces))
        except Exception as exc:  # Netz, TLS, Zeitlimit: kein Symbol, der Sync läuft weiter
            logger.info("Favicon für Quelle %s nicht geladen: %s", source.id, exc)
            data_url = None
        source.instance_icon = {"data_url": data_url, "origin": base, "checked_at": now.isoformat()}
        db.commit()
    except Exception:
        logger.warning(
            "Favicon für Quelle %s übersprungen", getattr(source, "id", "?"), exc_info=True
        )
        try:
            db.rollback()
        except Exception:
            pass
