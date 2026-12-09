"""Wiederholung der HTTP-Konnektoren: transiente Fehler, Retry-After, einmalige Token-Erneuerung."""

import asyncio
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime

import httpx
import pytest

from connectors import http_retry


@pytest.fixture
def sleeps(monkeypatch):
    waited = []

    async def sleep(seconds):
        waited.append(seconds)

    monkeypatch.setattr(http_retry.asyncio, "sleep", sleep)
    return waited


def _client(*responses):
    """Antwortet der Reihe nach; eine Exception-Klasse wird als Transportfehler geworfen."""
    queue = list(responses)
    seen = []

    def handler(request):
        seen.append(request.headers.get("Authorization"))
        item = queue.pop(0)
        if isinstance(item, type) and issubclass(item, Exception):
            raise item("weg", request=request)
        return item

    return httpx.AsyncClient(transport=httpx.MockTransport(handler)), seen


def _request(client, **kwargs):
    token = kwargs.pop("token", {"value": "alt"})
    return asyncio.run(
        http_retry.request_with_retry(
            client,
            "GET",
            "https://jira.example/rest",
            headers_fn=lambda: {"Authorization": token["value"]},
            **kwargs,
        )
    )


def test_transient_status_is_retried_with_backoff_and_retry_after(sleeps):
    client, _seen = _client(
        httpx.Response(503),
        httpx.Response(429, headers={"Retry-After": "7"}),
        httpx.Response(200, json={"ok": True}),
    )
    logs = []
    assert _request(client, log=logs.append).json() == {"ok": True}
    assert sleeps == [1, 7.0]
    assert "HTTP 503" in logs[0] and "Retry 1/5" in logs[0]


def test_network_errors_are_retried_then_raised(sleeps):
    client, _seen = _client(httpx.ConnectError, httpx.Response(200))
    assert _request(client).status_code == 200 and sleeps == [1]
    client, _seen = _client(httpx.ConnectError, httpx.ConnectError)
    with pytest.raises(httpx.ConnectError):
        _request(client, max_attempts=2)


def test_401_refreshes_the_token_once_and_uses_the_new_header(sleeps):
    token = {"value": "alt"}

    async def refresh():
        token["value"] = "neu"

    client, seen = _client(httpx.Response(401), httpx.Response(200))
    assert _request(client, token=token, refresh_auth=refresh).status_code == 200
    assert seen == ["alt", "neu"]
    client, _seen = _client(httpx.Response(401), httpx.Response(401))
    with pytest.raises(httpx.HTTPStatusError):
        _request(client, token=token, refresh_auth=refresh)


def test_permanent_errors_and_exhausted_retries_surface(sleeps):
    client, _seen = _client(httpx.Response(404))
    with pytest.raises(httpx.HTTPStatusError):
        _request(client)
    assert sleeps == []
    client, _seen = _client(httpx.Response(500), httpx.Response(500))
    with pytest.raises(httpx.HTTPStatusError):
        _request(client, max_attempts=2)


def test_retry_delay_reads_http_dates_and_caps_backoff():
    future = format_datetime(datetime.now(timezone.utc) + timedelta(seconds=30), usegmt=True)
    delay = http_retry._retry_delay(httpx.Response(429, headers={"Retry-After": future}), 0)
    assert 25 <= delay <= 30
    past = format_datetime(datetime.now(timezone.utc) - timedelta(days=1), usegmt=True)
    assert http_retry._retry_delay(httpx.Response(429, headers={"Retry-After": past}), 0) == 0
    assert http_retry._retry_delay(httpx.Response(503, headers={"Retry-After": "bald"}), 2) == 4
    assert http_retry._retry_delay(httpx.Response(503), 10) == http_retry._MAX_BACKOFF


def _stream(client, **kwargs):
    async def run():
        async with http_retry.stream_with_retry(
            client, "GET", "https://wiki.example/file", headers_fn=lambda: {}, **kwargs
        ) as response:
            return await response.aread()

    return asyncio.run(run())


def test_downloads_retry_before_the_body_is_read(sleeps):
    async def refresh():
        pass

    client, _seen = _client(
        httpx.ConnectError,
        httpx.Response(502),
        httpx.Response(401),
        httpx.Response(200, content=b"Inhalt"),
    )
    assert _stream(client, refresh_auth=refresh) == b"Inhalt"
    assert sleeps == [1, 2]


def test_download_errors_are_passed_through(sleeps):
    client, _seen = _client(httpx.Response(403))
    with pytest.raises(httpx.HTTPStatusError):
        _stream(client)
    client, _seen = _client(httpx.ReadTimeout)
    with pytest.raises(httpx.ReadTimeout):
        _stream(client, max_attempts=1)
