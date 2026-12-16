import asyncio
import base64
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import Mock

import httpx

from connectors import instance_icon
from connectors.instance_icon import (
    MAX_ICON_BYTES,
    fetch_icon,
    icon_base,
    icon_candidates,
    image_mime,
    needs_refresh,
    refresh_instance_icon,
)

_REAL_CLIENT = httpx.AsyncClient
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
ICO = b"\x00\x00\x01\x00" + b"\x00" * 32
NOW = datetime(2026, 12, 16, 12, 0, tzinfo=timezone.utc)


def mock_http(monkeypatch, routes):
    seen = []

    def handler(request):
        seen.append(request)
        response = routes.get(str(request.url))
        if response is None:
            return httpx.Response(404)
        return response

    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kwargs: _REAL_CLIENT(transport=httpx.MockTransport(handler), **kwargs),
    )
    return seen


def test_icon_base_per_source_type():
    assert icon_base("Jira", "https://jira.example.org/") == "https://jira.example.org"
    assert icon_base("confluence", "https://wiki.example.org/confluence/") == (
        "https://wiki.example.org/confluence"
    )
    # Git: das Favicon gehört zum Server, nicht zum Repository; Zugangsdaten in der URL bleiben draußen.
    assert icon_base("git", "https://user:secret@gitlab.example.org/team/app.git") == (
        "https://gitlab.example.org"
    )
    assert icon_base("git", "git@gitlab.example.org:team/app.git") is None
    assert icon_base("git", "file:///watched/app.git") is None
    assert icon_base("local", "https://example.org") is None
    assert icon_base("folderwatch", None) is None
    # Keine fest eingebaute Adresse: Asana fragt nie ungefragt bei app.asana.com an.
    assert icon_base("asana", None) is None
    assert icon_base("asana", "https://app.asana.com") is None
    assert icon_base("openproject", "https://op.example.org:8443/") == "https://op.example.org:8443"


def test_image_mime_reads_the_content_not_the_header():
    assert image_mime(PNG) == "image/png"
    assert image_mime(ICO) == "image/x-icon"
    assert image_mime(b"GIF89a....") == "image/gif"
    assert image_mime(b'<svg xmlns="http://www.w3.org/2000/svg"><path d="M0 0"/></svg>') == (
        "image/svg+xml"
    )
    assert image_mime(b"<svg><script>alert(1)</script></svg>") is None
    assert image_mime(b'<svg onload="alert(1)"></svg>') is None
    assert image_mime(b"<html><body>Login</body></html>") is None


def test_icon_candidates_prefer_svg_then_larger_png():
    html = """<html><head>
      <link rel="shortcut icon" href="/favicon.ico">
      <link rel="icon" type="image/png" sizes="32x32" href="/img/fav-32.png">
      <link rel="apple-touch-icon" href="/img/touch.png">
      <link rel="icon" href="assets/logo.svg" type="image/svg+xml">
    </head></html>"""
    assert icon_candidates(html, "https://jira.example.org/secure/Dashboard.jspa") == [
        "https://jira.example.org/secure/assets/logo.svg",
        "https://jira.example.org/img/fav-32.png",
        "https://jira.example.org/favicon.ico",
        "https://jira.example.org/img/touch.png",
    ]


def test_needs_refresh():
    base = "https://jira.example.org"
    fresh = {
        "data_url": "data:image/png;base64,AA==",
        "origin": base,
        "checked_at": NOW.isoformat(),
    }
    assert needs_refresh(None, base, NOW)
    assert not needs_refresh(fresh, base, NOW + timedelta(days=6))
    assert needs_refresh(fresh, base, NOW + timedelta(days=7))
    assert needs_refresh(fresh, "https://other.example.org", NOW)
    missing = {**fresh, "data_url": None}
    assert not needs_refresh(missing, base, NOW + timedelta(hours=23))
    assert needs_refresh(missing, base, NOW + timedelta(days=1))


def test_fetch_icon_follows_the_page_link(monkeypatch):
    seen = mock_http(
        monkeypatch,
        {
            "https://jira.example.org/": httpx.Response(
                200, html='<link rel="icon" href="/s/fav.png">'
            ),
            "https://jira.example.org/s/fav.png": httpx.Response(
                200, content=PNG, headers={"content-type": "text/plain"}
            ),
        },
    )
    data_url = asyncio.run(fetch_icon("https://jira.example.org", True))
    assert data_url == "data:image/png;base64," + base64.b64encode(PNG).decode()
    assert all("authorization" not in request.headers for request in seen)


def test_fetch_icon_falls_back_to_favicon_ico(monkeypatch):
    mock_http(
        monkeypatch,
        {
            "https://op.example.org/": httpx.Response(200, html="<html></html>"),
            "https://op.example.org/favicon.ico": httpx.Response(200, content=ICO),
        },
    )
    assert asyncio.run(fetch_icon("https://op.example.org", True)).startswith(
        "data:image/x-icon;base64,"
    )


def test_fetch_icon_refuses_foreign_redirects_oversize_and_non_images(monkeypatch):
    mock_http(
        monkeypatch,
        {
            # Anmeldung beim fremden SSO: dessen Symbol gehört nicht zur Quelle.
            "https://jira.example.org/": httpx.Response(
                302, headers={"location": "https://sso.example.com/login"}
            ),
            "https://jira.example.org/favicon.ico": httpx.Response(
                200, content=ICO + b"\x00" * MAX_ICON_BYTES
            ),
        },
    )
    assert asyncio.run(fetch_icon("https://jira.example.org", True)) is None

    mock_http(
        monkeypatch,
        {"https://jira.example.org/favicon.ico": httpx.Response(200, html="<html>Login</html>")},
    )
    assert asyncio.run(fetch_icon("https://jira.example.org", True)) is None


def test_refresh_stores_the_result_and_never_raises(monkeypatch):
    db = Mock()
    source = SimpleNamespace(
        id=7, type="Jira", url="https://jira.example.org", spaces={}, instance_icon=None
    )
    mock_http(
        monkeypatch, {"https://jira.example.org/favicon.ico": httpx.Response(200, content=PNG)}
    )
    asyncio.run(refresh_instance_icon(db, source, now=NOW))
    assert source.instance_icon["data_url"].startswith("data:image/png;base64,")
    assert source.instance_icon["origin"] == "https://jira.example.org"
    db.commit.assert_called_once()

    # Innerhalb von sieben Tagen keine neue Anfrage.
    seen = mock_http(monkeypatch, {})
    asyncio.run(refresh_instance_icon(db, source, now=NOW + timedelta(days=1)))
    assert seen == []

    def broken(**kwargs):
        raise httpx.ConnectError("offline")

    monkeypatch.setattr(httpx, "AsyncClient", broken)
    source.instance_icon = None
    asyncio.run(refresh_instance_icon(db, source, now=NOW))
    assert source.instance_icon == {
        "data_url": None,
        "origin": "https://jira.example.org",
        "checked_at": NOW.isoformat(),
    }


def test_switch_off(monkeypatch):
    monkeypatch.setenv("CODENA_SOURCE_ICONS", "0")
    seen = mock_http(monkeypatch, {})
    source = SimpleNamespace(
        id=1, type="jira", url="https://jira.example.org", spaces={}, instance_icon=None
    )
    asyncio.run(refresh_instance_icon(Mock(), source, now=NOW))
    assert seen == [] and source.instance_icon is None
    assert not instance_icon.enabled()
