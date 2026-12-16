"""Signale je Antwort für die Auswertung (E-30): erfassen, Bewertung nachtragen, nach Frist anonymisieren.

Erfasst wird nur, wenn ein Admin die Auswertung eingeschaltet hat. Der Datensatz trägt keinen Nutzer; die
Fragenden werden nur über ``actor_key`` (HMAC) gezählt, damit Gruppen unter der Mindestgröße verborgen bleiben.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
from typing import Iterable, Optional

from sqlalchemy.orm import Session

from codena_models.answer_analytics import (
    AnswerAnalyticsSettings,
    AnswerGap,
    AnswerSignal,
    AnswerTheme,
    analytics_settings,
    anonymize_expired as anonymize_expired,
)
from codena_models.database import ChatMessage, User
from services import answer_gap_checks

CHANNELS = ("web", "teams")
INTENTS = ("troubleshoot", "howto", "code", "lookup", "other")
# Lückenarten aus dem Belegpaket (CLAUDE.md, MCP-Regel 3) und aus der Quellenprüfung.
GAP_KINDS = ("no_sources", "citations_rejected", "unresolved", "external", "unknown", "index_stale")

_INTENT_PATTERNS: tuple[tuple[str, re.Pattern], ...] = (
    (
        "troubleshoot",
        re.compile(
            r"\b(fehler\w*|error|abbruch|abend|abgebrochen|exception|absturz|crash|sqlcode|timeout|"
            r"funktioniert nicht|geht nicht|klappt nicht|schlägt fehl|fails?|failed|failing|broken|warum bricht)\b",
            re.I,
        ),
    ),
    (
        "howto",
        re.compile(
            r"\b(wie (kann|mache|richte|lege|erstelle|ändere|starte|konfiguriere)|how (do|can|to)|anleitung|"
            r"einrichten|konfigurier\w*|schritt für schritt|step by step)\b",
            re.I,
        ),
    ),
    (
        "code",
        re.compile(
            r"\b(aufruf\w*|aufgerufen|wer ruft|ruft .* auf|calls?|called|callers?|copybook\w*|paragraph\w*|"
            r"section|perform|methode\w*|method|klasse\w*|class|feld\w*|field|programm\w*|program|"
            r"datenfluss|data flow|wo wird|where is .* (used|set|read)|schreibt|liest)\b",
            re.I,
        ),
    ),
    (
        "lookup",
        re.compile(
            r"\b(was (ist|sind|bedeutet|heißt)|what (is|are|does)|definition|bedeutung|welche\w*|gibt es|which)\b",
            re.I,
        ),
    ),
)

_GAP_KEYS = {
    "unresolved": "unresolved",
    "unresolved_terms": "unresolved",
    "unresolved_after": "unresolved",
    "unresolved_candidates": "unresolved",
    "external": "external",
    "unknown": "unknown",
    "unknown_files": "unknown",
}


def get_settings(db: Session) -> AnswerAnalyticsSettings:
    return analytics_settings(db)


def actor_key(user_id: int) -> str:
    """Pseudonym zum Zählen verschiedener Fragender; ohne den Hauptschlüssel nicht auf die Nutzer-ID rückführbar."""
    secret = hashlib.sha256(
        b"codena-answer-analytics|" + (os.getenv("MASTER_ENCRYPTION_KEY") or "").encode()
    ).digest()
    digest = hmac.new(secret, str(user_id).encode(), hashlib.sha256).digest()
    return base64.urlsafe_b64encode(digest)[:32].decode()


def classify_intent(question: str) -> str:
    for intent, pattern in _INTENT_PATTERNS:
        if pattern.search(question or ""):
            return intent
    return "other"


def _walk_gap_keys(value, found: set[str], depth: int = 0) -> None:
    if depth > 6:
        return
    if isinstance(value, dict):
        for key, item in value.items():
            kind = _GAP_KEYS.get(key)
            if kind and item:
                found.add(kind)
            _walk_gap_keys(item, found, depth + 1)
    elif isinstance(value, list):
        for item in value[:200]:
            _walk_gap_keys(item, found, depth + 1)


def evidence_gap_kinds(agent_steps: Iterable) -> set[str]:
    """Lücken, die Werkzeugergebnisse des Laufs ausdrücklich benennen (z. B. ``unresolved_terms`` im Belegpaket)."""
    found: set[str] = set()
    for step in agent_steps or []:
        if not isinstance(step, dict) or step.get("type") != "tool_result":
            continue
        result = step.get("result")
        if isinstance(result, str):
            try:
                result = json.loads(result)
            except ValueError:
                continue
        _walk_gap_keys(result, found)
    return found


def record_answer_signal(
    db: Session,
    *,
    message: ChatMessage,
    user: User,
    question: str,
    channel: Optional[str],
    project_id: Optional[int],
    topic_id: Optional[int],
    chat_mode: Optional[str],
    retrieval_used: bool,
    cited_count: int,
    citations_rejected: bool,
    index_stale: bool,
    agent_steps: Iterable,
    gap_check: Optional[int] = None,
) -> Optional[AnswerSignal]:
    """Legt das Signal einer Antwort an oder aktualisiert es, wenn die Antwort wiederholt wurde. Committet nicht."""
    if not get_settings(db).enabled:
        return None
    gaps = set(evidence_gap_kinds(agent_steps)) if retrieval_used else set()
    if retrieval_used and cited_count == 0:
        gaps.add("no_sources")
    if citations_rejected:
        gaps.add("citations_rejected")
    if index_stale:
        gaps.add("index_stale")
    signal = db.query(AnswerSignal).filter(AnswerSignal.chat_message_id == message.id).first()
    if signal is None:
        signal = AnswerSignal(chat_message_id=message.id, retried=0)
        db.add(signal)
    else:
        # Wiederholt oder Frage bearbeitet: die neue Fassung zählt, die alte gilt als nicht gelöst.
        signal.retried = (signal.retried or 0) + 1
        signal.embedding = None
        signal.profile_key = None
        signal.gap_id = None
        signal.theme_id = None
    signal.channel = channel if channel in CHANNELS else "web"
    signal.project_id = project_id
    signal.topic_id = topic_id
    signal.chat_mode = chat_mode
    signal.intent = classify_intent(question)
    signal.retrieval_used = retrieval_used
    signal.cited_count = cited_count
    signal.citations_rejected = citations_rejected
    signal.index_stale = index_stale
    signal.gap_kinds = sorted(gaps)
    signal.feedback = None
    signal.feedback_reason = None
    signal.actor_key = actor_key(user.id)
    signal.question = (question or "")[:4000] or None
    if gap_check is not None or signal.check_gap_id is not None:
        from services.answer_analytics_report import can_view_analytics

        answer_gap_checks.attach_check(
            db,
            signal,
            gap_id=gap_check,
            user=user,
            project_id=project_id,
            question=question,
            can_view=can_view_analytics(db, user),
        )
    return signal


def record_feedback(
    db: Session, message_id: int, feedback: Optional[str], reason: Optional[str]
) -> None:
    """Bewertung nachtragen (committet nicht). Nur der Grund, nie der Freitext: der kann Personenbezug tragen."""
    signal = db.query(AnswerSignal).filter(AnswerSignal.chat_message_id == message_id).first()
    if signal is None:
        return
    signal.feedback = feedback
    signal.feedback_reason = reason if feedback == "down" else None
    answer_gap_checks.reevaluate_for_signal(db, signal)


def delete_all_signals(db: Session) -> int:
    count = db.query(AnswerSignal).delete(synchronize_session=False)
    db.query(AnswerGap).delete(synchronize_session=False)
    db.query(AnswerTheme).delete(synchronize_session=False)
    db.commit()
    return count
