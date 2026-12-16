"""Kennzahlen und Lückenliste der Auswertung (E-30), immer zusammengefasst und mit Mindestgruppengröße.

Eine Gruppe (Woche, Kanal, Projekt, Lücke …) wird nur gezeigt, wenn mindestens ``min_group_size`` verschiedene
Fragende darin vorkommen. Ausnahme: Gruppen, deren Signale alle schon anonymisiert sind, tragen keinen Personenbezug
mehr und werden gezeigt. Wer kein Admin ist, sieht nur Projekte, die er selbst sehen darf, und keine Fragen ohne
Projekt.
"""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Optional

from sqlalchemy import Integer, and_, case, cast, func, not_
from sqlalchemy.orm import Session

from codena_models.answer_analytics import (
    GAP_STATUSES,
    AnalyticsViewer,
    AnswerGap,
    AnswerSignal,
    analytics_settings,
    gap_candidate,
)
from codena_models.database import Insight, Project, Topic, User
from core.projects import get_visible_project_ids
from core.teams import is_admin
from services import answer_gap_checks

MAX_EXAMPLES = 5
MANUAL_STATUSES = ("open", "in_progress", "dismissed")


class AnalyticsForbidden(Exception):
    pass


class AnalyticsNotFound(Exception):
    pass


def can_view_analytics(db: Session, user: User) -> bool:
    if is_admin(user):
        return True
    return db.query(AnalyticsViewer).filter(AnalyticsViewer.user_id == user.id).first() is not None


@dataclass
class Scope:
    start: datetime
    end: datetime
    project_id: Optional[int] = None
    channel: Optional[str] = None
    topic_id: Optional[int] = None


def _scope_filters(db: Session, user: User, scope: Scope) -> list:
    filters = [
        AnswerSignal.created_at >= scope.start,
        AnswerSignal.created_at < scope.end,
        # Prüfantworten einer Nachprüfung sind keine Nutzung.
        AnswerSignal.check_gap_id.is_(None),
    ]
    visible = get_visible_project_ids(user, db)
    if visible is not None:
        filters.append(AnswerSignal.project_id.in_(visible or [-1]))
    if scope.project_id is not None:
        if visible is not None and scope.project_id not in visible:
            raise AnalyticsNotFound("Projekt nicht gefunden")
        filters.append(AnswerSignal.project_id == scope.project_id)
    if scope.channel:
        filters.append(AnswerSignal.channel == scope.channel)
    if scope.topic_id is not None:
        filters.append(AnswerSignal.topic_id == scope.topic_id)
    return filters


def _measures():
    answered = AnswerSignal.retrieval_used.is_(True)
    self_served = and_(answered, not_(gap_candidate()))
    as_int = lambda condition: func.sum(cast(case((condition, 1), else_=0), Integer))  # noqa: E731
    return [
        func.count(AnswerSignal.id).label("questions"),
        as_int(answered).label("answered"),
        as_int(self_served).label("self_served"),
        as_int(and_(answered, AnswerSignal.cited_count > 0)).label("cited"),
        as_int(AnswerSignal.feedback == "down").label("downvoted"),
        as_int(AnswerSignal.feedback == "up").label("upvoted"),
        as_int(gap_candidate()).label("gaps"),
        func.count(func.distinct(AnswerSignal.actor_key)).label("askers"),
        as_int(AnswerSignal.anonymized_at.is_(None)).label("identified"),
    ]


def _visible(row, min_group: int) -> bool:
    return row.identified == 0 or row.askers >= min_group


def _rates(row) -> dict:
    answered = row.answered or 0
    share = lambda value: round(value / answered, 4) if answered else None  # noqa: E731
    return {
        "questions": row.questions or 0,
        "answered": answered,
        "self_served": row.self_served or 0,
        "self_served_rate": share(row.self_served or 0),
        "cited_rate": share(row.cited or 0),
        "downvote_rate": share(row.downvoted or 0),
        "gap_rate": share(row.gaps or 0),
        "upvoted": row.upvoted or 0,
        "downvoted": row.downvoted or 0,
    }


def _breakdown(db: Session, filters: list, column, min_group: int, labels: dict) -> list[dict]:
    rows = db.query(column.label("key"), *_measures()).filter(*filters).group_by(column).all()
    shown, hidden = [], 0
    for row in rows:
        if _visible(row, min_group):
            shown.append({"key": row.key, "label": labels.get(row.key, row.key), **_rates(row)})
        else:
            hidden += row.questions or 0
    shown.sort(key=lambda item: item["questions"], reverse=True)
    if hidden:
        shown.append({"key": None, "label": None, "hidden": True, "questions": hidden})
    return shown


def summary(db: Session, user: User, scope: Scope) -> dict:
    settings = analytics_settings(db)
    filters = _scope_filters(db, user, scope)
    min_group = max(settings.min_group_size, 5)
    base = {
        "enabled": settings.enabled,
        "min_group_size": min_group,
        "minutes_per_answer": settings.minutes_per_answer,
        "retention_days": settings.retention_days,
        "start": scope.start.isoformat(),
        "end": scope.end.isoformat(),
    }
    total = db.query(*_measures()).filter(*filters).one()
    if not (total.questions or 0):
        return {
            **base,
            "suppressed": False,
            "totals": _rates(total),
            "askers": 0,
            "series": [],
            "by_channel": [],
            "by_intent": [],
            "by_project": [],
            "by_topic": [],
        }
    if not _visible(total, min_group):
        return {**base, "suppressed": True}
    week = func.date_trunc("week", AnswerSignal.created_at)
    series = []
    for row in (
        db.query(week.label("bucket"), *_measures()).filter(*filters).group_by(week).order_by(week)
    ):
        visible = _visible(row, min_group)
        series.append(
            {
                "week": row.bucket.date().isoformat(),
                "hidden": not visible,
                **(_rates(row) if visible else {}),
            }
        )
    project_ids = [
        r[0]
        for r in db.query(AnswerSignal.project_id).filter(*filters).distinct()
        if r[0] is not None
    ]
    topic_ids = [
        r[0]
        for r in db.query(AnswerSignal.topic_id).filter(*filters).distinct()
        if r[0] is not None
    ]
    project_labels = dict(
        db.query(Project.id, Project.name).filter(Project.id.in_(project_ids or [-1]))
    )
    topic_labels = dict(db.query(Topic.id, Topic.name).filter(Topic.id.in_(topic_ids or [-1])))
    totals = _rates(total)
    return {
        **base,
        "suppressed": False,
        "totals": totals,
        # Anonymisierte Signale haben keinen Schlüssel mehr; gezählt werden nur Fragende innerhalb der Frist.
        "askers": total.askers or 0,
        "hours_saved": round(totals["self_served"] * settings.minutes_per_answer / 60, 1),
        "series": series,
        "by_channel": _breakdown(db, filters, AnswerSignal.channel, min_group, {}),
        "by_intent": _breakdown(db, filters, AnswerSignal.intent, min_group, {}),
        "by_project": _breakdown(db, filters, AnswerSignal.project_id, min_group, project_labels),
        "by_topic": _breakdown(db, filters, AnswerSignal.topic_id, min_group, topic_labels),
    }


def summary_csv(data: dict) -> str:
    out = io.StringIO()
    writer = csv.writer(out, delimiter=";")
    columns = [
        "questions",
        "answered",
        "self_served",
        "self_served_rate",
        "cited_rate",
        "downvote_rate",
        "gap_rate",
    ]
    writer.writerow(["group", "key", *columns])
    if data.get("suppressed"):
        writer.writerow(["suppressed", "", *[""] * len(columns)])
        return out.getvalue()
    writer.writerow(["total", "", *[data["totals"].get(c) for c in columns]])
    for item in data.get("series", []):
        writer.writerow(["week", item["week"], *[item.get(c, "") for c in columns]])
    for group in ("by_channel", "by_intent", "by_project", "by_topic"):
        for item in data.get(group, []):
            key = "hidden" if item.get("hidden") else (item.get("label") or item.get("key"))
            writer.writerow([group.removeprefix("by_"), key, *[item.get(c, "") for c in columns]])
    return out.getvalue()


def _gap_rows(db: Session, user: User, statuses: list[str], project_id: Optional[int]):
    filters = [AnswerGap.status.in_(statuses)]
    visible = get_visible_project_ids(user, db)
    if visible is not None:
        filters.append(AnswerGap.project_id.in_(visible or [-1]))
    if project_id is not None:
        filters.append(AnswerGap.project_id == project_id)
    stats = (
        db.query(
            AnswerSignal.gap_id.label("gap_id"),
            func.count(AnswerSignal.id).label("questions"),
            func.count(func.distinct(AnswerSignal.actor_key)).label("askers"),
            func.sum(cast(case((AnswerSignal.anonymized_at.is_(None), 1), else_=0), Integer)).label(
                "identified"
            ),
        )
        .filter(AnswerSignal.gap_id.isnot(None))
        .group_by(AnswerSignal.gap_id)
        .subquery()
    )
    return (
        db.query(AnswerGap, stats.c.questions, stats.c.askers, stats.c.identified)
        .join(stats, stats.c.gap_id == AnswerGap.id)
        .filter(*filters)
    )


def _gap_detail(db: Session, gap: AnswerGap, questions: int, askers: int, min_group: int) -> dict:
    members = db.query(AnswerSignal).filter(AnswerSignal.gap_id == gap.id)
    kinds: dict[str, int] = {}
    reasons: dict[str, int] = {}
    topics: dict[int, int] = {}
    for signal in members.with_entities(
        AnswerSignal.gap_kinds,
        AnswerSignal.feedback,
        AnswerSignal.feedback_reason,
        AnswerSignal.retried,
        AnswerSignal.topic_id,
    ):
        for kind in signal.gap_kinds or []:
            kinds[kind] = kinds.get(kind, 0) + 1
        if signal.feedback == "down":
            kinds["downvoted"] = kinds.get("downvoted", 0) + 1
            if signal.feedback_reason:
                reasons[signal.feedback_reason] = reasons.get(signal.feedback_reason, 0) + 1
        if signal.retried:
            kinds["retried"] = kinds.get("retried", 0) + 1
        if signal.topic_id:
            topics[signal.topic_id] = topics.get(signal.topic_id, 0) + 1
    examples = [
        row.question
        for row in members.filter(
            AnswerSignal.question.isnot(None), AnswerSignal.embedding.isnot(None)
        )
        .order_by(AnswerSignal.embedding.cosine_distance(gap.centroid))
        .with_entities(AnswerSignal.question)
        .limit(MAX_EXAMPLES * 3)
    ]
    unique_examples = list(dict.fromkeys(q.strip() for q in examples if q and q.strip()))[
        :MAX_EXAMPLES
    ]
    topic_labels = dict(db.query(Topic.id, Topic.name).filter(Topic.id.in_(list(topics) or [-1])))
    project = (
        db.query(Project.name).filter(Project.id == gap.project_id).scalar()
        if gap.project_id
        else None
    )
    insight = (
        db.query(Insight.id, Insight.title, Insight.status)
        .filter(Insight.id == gap.insight_id)
        .first()
        if gap.insight_id
        else None
    )
    return {
        "id": gap.id,
        "status": gap.status,
        "project_id": gap.project_id,
        "project_name": project,
        "title": unique_examples[0] if unique_examples else None,
        "examples": unique_examples,
        "questions": questions,
        "askers": askers,
        "kinds": kinds,
        "feedback_reasons": reasons,
        "topics": [
            {"id": topic_id, "name": topic_labels.get(topic_id), "questions": count}
            for topic_id, count in sorted(topics.items(), key=lambda item: -item[1])
        ],
        "note": gap.note,
        "insight_id": gap.insight_id,
        "insight": (
            {"id": insight.id, "title": insight.title, "status": insight.status}
            if insight
            else None
        ),
        "check": answer_gap_checks.check_state(db, gap),
        "first_seen_at": gap.first_seen_at.isoformat() if gap.first_seen_at else None,
        "last_seen_at": gap.last_seen_at.isoformat() if gap.last_seen_at else None,
        "status_changed_at": gap.status_changed_at.isoformat() if gap.status_changed_at else None,
    }


def list_gaps(
    db: Session,
    user: User,
    *,
    statuses: list[str],
    project_id: Optional[int],
    limit: int,
    offset: int,
) -> dict:
    settings = analytics_settings(db)
    min_group = max(settings.min_group_size, 5)
    statuses = [s for s in statuses if s in GAP_STATUSES] or ["open", "in_progress"]
    query = _gap_rows(db, user, statuses, project_id)
    rows = [
        row
        for row in query.all()
        # Gruppen mit zu wenigen Fragenden bleiben unsichtbar, bis genug zusammenkommen.
        if row.identified == 0 or row.askers >= min_group
    ]
    rows.sort(key=lambda row: (-(row.questions or 0), row.AnswerGap.id))
    page = rows[offset : offset + limit]
    return {
        "total": len(rows),
        "min_group_size": min_group,
        "items": [
            _gap_detail(db, row.AnswerGap, row.questions, row.askers, min_group) for row in page
        ],
    }


def update_gap(
    db: Session,
    user: User,
    gap_id: int,
    *,
    status: Optional[str] = None,
    note: Optional[str] = None,
    insight_id: Optional[int] = None,
    fields: set[str],
) -> dict:
    row = _gap_rows(db, user, list(GAP_STATUSES), None).filter(AnswerGap.id == gap_id).first()
    if row is None:
        raise AnalyticsNotFound("Lücke nicht gefunden")
    gap = row.AnswerGap
    if "status" in fields:
        # Erledigt wird eine Lücke nur über die Nachprüfung (start_gap_check), nicht per Zuruf.
        if status not in MANUAL_STATUSES:
            raise ValueError("Unbekannter Status")
        if status != gap.status:
            gap.status = status
            gap.status_changed_at = datetime.now(timezone.utc)
            gap.status_changed_by_user_id = user.id
    if "note" in fields:
        gap.note = (note or "").strip()[:2000] or None
    if "insight_id" in fields:
        if insight_id is not None:
            insight = db.query(Insight.project_id).filter(Insight.id == insight_id).first()
            if insight is None or insight.project_id != gap.project_id:
                raise AnalyticsNotFound("Erkenntnis nicht gefunden")
        gap.insight_id = insight_id
    db.commit()
    min_group = max(analytics_settings(db).min_group_size, 5)
    return _gap_detail(db, gap, row.questions, row.askers, min_group)


def start_gap_check(db: Session, user: User, gap_id: int) -> dict:
    row = _gap_rows(db, user, list(GAP_STATUSES), None).filter(AnswerGap.id == gap_id).first()
    if row is None:
        raise AnalyticsNotFound("Lücke nicht gefunden")
    min_group = max(analytics_settings(db).min_group_size, 5)
    detail = _gap_detail(db, row.AnswerGap, row.questions, row.askers, min_group)
    answer_gap_checks.start_check(db, row.AnswerGap, detail["examples"], user)
    return _gap_detail(db, row.AnswerGap, row.questions, row.askers, min_group)


def default_scope(days: int, now: Optional[datetime] = None) -> tuple[datetime, datetime]:
    now = now or datetime.now(timezone.utc)
    end = datetime.combine(now.date() + timedelta(days=1), datetime.min.time(), tzinfo=timezone.utc)
    return end - timedelta(days=days), end


def parse_day(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    parsed = date.fromisoformat(value)
    return datetime.combine(parsed, datetime.min.time(), tzinfo=timezone.utc)
