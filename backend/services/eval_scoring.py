"""Maschinelle Prüfung einer Chat-Antwort gegen die Erwartung einer Prüffrage (DRV-Abgleich M6, M10).

Gemeinsam für die Prüfläufe in Codena (``api/eval_runs.py``) und ``scripts/eval_chat.py``. Format der Erwartung:

    answer_all  Regexe, die alle in der Antwort vorkommen müssen
    answer_any  Regexe, von denen einer vorkommen muss (ohne Groß-/Kleinschreibung)
    no_claim    Regex, der NICHT vorkommen darf
    cites       [{"file": pfad, "lines": [von, bis]}]: ein Zitat muss Datei und Zeilenbereich treffen

Reine Funktionen ohne Abhängigkeiten außer ``re``. Ungültige Regexe weist die API beim Speichern ab; ältere zählen
hier als nicht gefunden statt abzubrechen.
"""

import re
from typing import Iterable

_CITE_RE = re.compile(r"([\w./-]+\.\w+):(\d+)(?:-(\d+))?")
_NO_EVIDENCE = "nicht belastbar belegt"


def _search(pattern: str, text: str, flags: int = 0) -> bool:
    try:
        return re.search(pattern, text, flags) is not None
    except re.error:
        return False


def citations(answer: str, sources: Iterable[dict]) -> list[tuple[str, int, int]]:
    """Zitate aus dem Antworttext (``Datei:Zeile`` oder ``Datei:von-bis``) und der Quellenliste."""
    found = [
        (m.group(1), int(m.group(2)), int(m.group(3) or m.group(2)))
        for m in _CITE_RE.finditer(answer or "")
    ]
    for source in sources or []:
        lines = source.get("lines") if isinstance(source, dict) else None
        if source.get("file") and isinstance(lines, (list, tuple)) and len(lines) == 2:
            found.append((str(source["file"]), int(lines[0]), int(lines[1])))
    return found


def _cited(want: dict, found: list[tuple[str, int, int]]) -> bool:
    file, lines = str(want.get("file") or ""), want.get("lines") or [0, 10**9]
    return any(
        (path == file or file.endswith("/" + path)) and not (end < lines[0] or start > lines[1])
        for path, start, end in found
    )


def score(checks: dict, answer: str, sources: Iterable[dict] = ()) -> list[tuple[str, bool]]:
    """Prüfpunkte als (Beschreibung, erfüllt); der letzte verlangt eine belegte, nicht leere Antwort."""
    checks, answer, items = checks or {}, answer or "", []
    for pattern in checks.get("answer_all") or []:
        items.append((f"Antwort nennt /{pattern}/", _search(pattern, answer)))
    if checks.get("answer_any"):
        items.append(
            (
                "Antwort kennzeichnet Unaufgelöstes",
                any(_search(p, answer, re.I) for p in checks["answer_any"]),
            )
        )
    if checks.get("no_claim"):
        items.append(("Antwort behauptet nichts Falsches", not _search(checks["no_claim"], answer)))
    if checks.get("cites"):
        found = citations(answer, sources)
        items.append(
            (
                "Zitat trifft erwartete Datei und Zeilen",
                any(_cited(w, found) for w in checks["cites"]),
            )
        )
    items.append(
        (
            "Antwort nicht leer, nicht „nicht belastbar belegt“",
            bool(answer.strip()) and _NO_EVIDENCE not in answer,
        )
    )
    return items
