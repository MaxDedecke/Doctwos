"""Antworttext für Chat-Werkzeuge: Codeblöcke nur mit Freigabe, Quellen als `datei:zeile`, begrenzte Länge.

Was der Bot schreibt, liegt danach beim Anbieter des Werkzeugs (E-24). Ohne Freigabe ersetzt der Bot deshalb
Codeblöcke durch einen Hinweis; der Code bleibt über den Link in der Webansicht erreichbar.
"""

import re
from dataclasses import dataclass, field
from typing import Optional

CODE_PLACEHOLDER = "_(Codeausschnitt in der Webansicht)_"
# Teams begrenzt eine Nachricht samt Karte auf rund 28 KB; Platz für Quellen und Knöpfe bleibt.
MAX_ANSWER_CHARS = 12000
MAX_SOURCES = 8

_FENCE = re.compile(r"^[ \t]*(```|~~~)[^\n]*\n.*?^[ \t]*\1[ \t]*$", re.DOTALL | re.MULTILINE)
_OPEN_FENCE = re.compile(r"^[ \t]*(```|~~~).*\Z", re.DOTALL | re.MULTILINE)


@dataclass
class BotReply:
    text: str
    sources: list[str] = field(default_factory=list)
    web_url: Optional[str] = None
    message_id: Optional[int] = None
    truncated: bool = False


def strip_code_blocks(text: str) -> str:
    """Ersetzt eingezäunte Codeblöcke, auch einen unvollständigen am Ende. Inline-Code (Bezeichner) bleibt."""
    text = _FENCE.sub(CODE_PLACEHOLDER, text)
    return _OPEN_FENCE.sub(CODE_PLACEHOLDER, text)


def limit_text(text: str, max_chars: int = MAX_ANSWER_CHARS) -> tuple[str, bool]:
    if len(text) <= max_chars:
        return text, False
    cut = text.rfind("\n", 0, max_chars)
    if cut < max_chars // 2:
        cut = max_chars
    return text[:cut].rstrip() + "\n\n…", True


def source_label(source: dict) -> Optional[str]:
    """`pfad/datei.ext:zeile` bzw. `:von–bis`; Erkenntnisse und CI-Läufe mit Titel bzw. Nummer."""
    kind = source.get("kind")
    if kind == "insight":
        return f"Erkenntnis „{source.get('title') or source.get('insight_id')}“"
    if kind == "ci_build":
        return f"CI-Lauf #{source.get('ci_build_id')}"
    path = source.get("file") or source.get("path")
    if not path:
        title = source.get("title") or source.get("label")
        return str(title) if title else None
    lines = source.get("lines") or []
    start = lines[0] if lines else source.get("line")
    end = lines[1] if len(lines) > 1 else None
    if not start:
        return str(path)
    if end and end != start:
        return f"{path}:{start}–{end}"
    return f"{path}:{start}"


def source_labels(sources: list[dict], limit: int = MAX_SOURCES) -> list[str]:
    labels: list[str] = []
    for source in sources:
        label = source_label(source)
        if label and label not in labels:
            labels.append(label)
        if len(labels) == limit:
            break
    return labels


def render_answer(
    answer: str,
    sources: list[dict],
    *,
    allow_code: bool,
    web_url: Optional[str],
    message_id: Optional[int],
) -> BotReply:
    text = answer if allow_code else strip_code_blocks(answer)
    text, truncated = limit_text(text.strip())
    return BotReply(
        text=text or "_(keine Antwort)_",
        sources=source_labels(sources),
        web_url=web_url,
        message_id=message_id,
        truncated=truncated,
    )
