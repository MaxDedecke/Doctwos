"""Medientyp und Kopfzeilen, mit denen der Raw-Endpunkt eine Datei einer Wissensquelle ausliefert."""

from __future__ import annotations

RAW_MEDIA_TYPES = {
    ".pdf": "application/pdf",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".svg": "image/svg+xml",
    ".txt": "text/plain",
    ".md": "text/markdown",
}

# Ein SVG kann Skripte tragen. Als <img> laufen sie nie; öffnet jemand die Adresse direkt, sperrt die
# Sandbox sie, damit eine Datei aus einem Repository keinen Code im Namen des Backends ausführt.
_SVG_POLICY = "default-src 'none'; style-src 'unsafe-inline'; img-src data:; sandbox"


def raw_media_type(ext: str) -> str:
    return RAW_MEDIA_TYPES.get(ext.lower(), "application/octet-stream")


def raw_inline_headers(ext: str) -> dict[str, str]:
    headers = {"Content-Disposition": "inline", "X-Content-Type-Options": "nosniff"}
    if ext.lower() == ".svg":
        headers["Content-Security-Policy"] = _SVG_POLICY
    return headers
