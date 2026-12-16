"""Nachprüfung einer Lücke (E-30, O-417): Beispielfragen im Chat erneut stellen, belegte Antworten schließen sie.

Die Prüfung nutzt den echten Chat-Agenten, nicht eine Ersatzheuristik: Wer prüft, stellt die eingefrorenen
Beispielfragen in einem frischen Chat im Projekt der Lücke. Diese Antworten tragen ``check_gap_id``, zählen nicht in
Kennzahlen und Lückengruppen und entscheiden über den Status: alle belegt → erledigt, eine nicht → wieder in Arbeit.
Ein späteres 👎 auf eine Prüfantwort öffnet eine erledigte Lücke wieder.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy.orm import Session

from codena_models.answer_analytics import CHECK_QUESTIONS, AnswerGap, AnswerSignal
from codena_models.database import User
from core.projects import get_visible_project_ids


def normalize(question: str) -> str:
    return " ".join((question or "").split()).casefold()


def passed(signal: AnswerSignal) -> bool:
    """Belegt beantwortet: mit Recherche, ohne Lücke im Belegpaket und nicht negativ bewertet.

    Anders als bei „selbst gelöst“ zählt eine Wiederholung nicht gegen die Prüfung: bewertet wird die jüngste Fassung.
    """
    return bool(
        signal.retrieval_used and not (signal.gap_kinds or []) and signal.feedback != "down"
    )


def check_questions(gap: AnswerGap) -> list[str]:
    try:
        questions = json.loads(gap.check_questions or "[]")
    except ValueError:
        return []
    return [q for q in questions if isinstance(q, str)]


def check_state(db: Session, gap: AnswerGap) -> Optional[dict]:
    """Je eingefrorener Frage die jüngste Prüfantwort: ``pending``, ``passed`` oder ``failed``."""
    if gap.check_started_at is None:
        return None
    questions = check_questions(gap)
    latest: dict[str, AnswerSignal] = {}
    for signal in (
        db.query(AnswerSignal)
        .filter(
            AnswerSignal.check_gap_id == gap.id,
            AnswerSignal.created_at >= gap.check_started_at,
        )
        .order_by(AnswerSignal.created_at, AnswerSignal.id)
    ):
        latest[normalize(signal.question or "")] = signal
    items = []
    for question in questions:
        signal = latest.get(normalize(question))
        state = "pending" if signal is None else "passed" if passed(signal) else "failed"
        items.append({"question": question, "state": state})
    return {"started_at": gap.check_started_at.isoformat(), "questions": items}


def evaluate(db: Session, gap: AnswerGap) -> None:
    """Status aus den Prüfantworten ableiten (committet nicht)."""
    if gap.status not in ("checking", "done") or gap.check_started_at is None:
        return
    state = check_state(db, gap)
    states = [item["state"] for item in (state or {}).get("questions", [])]
    now = datetime.now(timezone.utc)
    if "failed" in states:
        gap.status, gap.status_changed_at, gap.status_changed_by_user_id = "in_progress", now, None
    elif states and all(s == "passed" for s in states) and gap.status == "checking":
        gap.status, gap.status_changed_at, gap.status_changed_by_user_id = "done", now, None


def start_check(db: Session, gap: AnswerGap, examples: list[str], user: User) -> None:
    if not examples:
        raise ValueError("Keine Beispielfragen mehr vorhanden; die Lücke lässt sich nur verwerfen")
    now = datetime.now(timezone.utc)
    gap.check_questions = json.dumps(examples[:CHECK_QUESTIONS], ensure_ascii=False)
    gap.check_started_at = now
    gap.status = "checking"
    gap.status_changed_at = now
    gap.status_changed_by_user_id = user.id
    db.commit()


def attach_check(
    db: Session,
    signal: AnswerSignal,
    *,
    gap_id: Optional[int],
    user: User,
    project_id: Optional[int],
    question: str,
    can_view: bool,
) -> None:
    """Markiert ein Signal als Prüfantwort, wenn alles passt; sonst bleibt es ein gewöhnliches Signal."""
    signal.check_gap_id = None
    if not isinstance(gap_id, int) or isinstance(gap_id, bool) or not can_view:
        return
    gap = db.query(AnswerGap).filter(AnswerGap.id == gap_id).first()
    if gap is None or gap.status != "checking" or gap.project_id != project_id:
        return
    visible = get_visible_project_ids(user, db)
    if visible is not None and gap.project_id not in visible:
        return
    if normalize(question) not in {normalize(q) for q in check_questions(gap)}:
        return
    signal.check_gap_id = gap.id
    db.flush()
    evaluate(db, gap)


def reevaluate_for_signal(db: Session, signal: AnswerSignal) -> None:
    if signal.check_gap_id is None:
        return
    gap = db.query(AnswerGap).filter(AnswerGap.id == signal.check_gap_id).first()
    if gap is not None:
        db.flush()
        evaluate(db, gap)
