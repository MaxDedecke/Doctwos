"""Unbrauchbare Modellantworten im Link-Lauf: das Element überspringen statt den ganzen Lauf abbrechen.

Rückfragen („please confirm …“), abgeschnittenes JSON oder fehlende Begründungen betreffen ein einzelnes Element;
der Lauf zählt es als übersprungen und macht weiter. Verbindungs-, HTTP- und Konfigurationsfehler betreffen jedes
Element und brechen ihn weiterhin ab, ebenso eine lange Reihe unbrauchbarer Antworten hintereinander.
"""

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)

# So viele unbrauchbare Antworten in Folge deuten auf ein Modell, das die Aufgabe grundsätzlich nicht erfüllt.
MAX_CONSECUTIVE_SKIPS = 20
# Im Lauf gemerkte Beispiele (Name und Ursache), damit das Job Center zeigen kann, was fehlte.
SKIPPED_SAMPLE_SIZE = 20

_ANSWER_ERRORS = (ValueError, TypeError, KeyError, AttributeError, IndexError)


def unusable_answer(exc: BaseException) -> bool:
    """True, wenn das Modell geantwortet hat, die Antwort aber nicht verwertbar war."""
    cause = exc.__cause__ if isinstance(exc, RuntimeError) and exc.__cause__ is not None else exc
    return isinstance(cause, _ANSWER_ERRORS)


class SkipTracker:
    """Zählt übersprungene Elemente im Scope des Laufs (über fortgesetzte Läufe hinweg)."""

    def __init__(self, scope: dict | None, kind: str):
        scope = scope or {}
        self.kind = kind
        self.count = int(scope.get("skipped_items") or 0)
        self.sample: list[dict] = list(scope.get("skipped_sample") or [])
        self.consecutive = 0

    def skip(self, name: str, exc: BaseException) -> None:
        """Ein Element überspringen; nach zu vielen Ausfällen in Folge den ursprünglichen Fehler weiterreichen."""
        self.consecutive += 1
        if self.consecutive > MAX_CONSECUTIVE_SKIPS:
            raise RuntimeError(
                f"{self.consecutive} unbrauchbare Modellantworten in Folge, Lauf abgebrochen. Letzte: {exc}"
            ) from exc
        self.count += 1
        if len(self.sample) < SKIPPED_SAMPLE_SIZE:
            self.sample.append({"name": name, "error": str(exc)[:300]})
        logger.warning("[LinkBuilder] %s %s übersprungen: %s", self.kind, name, exc)

    def ok(self) -> None:
        self.consecutive = 0

    def store(self, scope: dict) -> dict:
        if self.count:
            scope.update(skipped_items=self.count, skipped_sample=self.sample)
        return scope

    def note(self) -> str:
        """Zusatz für die Fortschrittsmeldung."""
        if not self.count:
            return ""
        return f" {self.count} übersprungen (Modellantwort unbrauchbar)."
