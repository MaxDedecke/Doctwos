"""Themen der Fragen (E-30, O-415): wonach gefragt wird, je Thema mit Menge, Entwicklung und Erfolg.

Gleiche Regeln wie die übrigen Kennzahlen: Zeitraum, Kanal und Projekt aus dem Scope, nur sichtbare Projekte,
Prüfantworten zählen nicht, und ein Thema erscheint erst ab der Mindestgruppe verschiedener Fragender.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Optional

from sqlalchemy import Integer, case, cast, func
from sqlalchemy.orm import Session

from codena_models.answer_analytics import AnswerSignal, AnswerTheme, analytics_settings
from codena_models.database import Project, Topic, User
from services.answer_analytics_report import (
    AnalyticsNotFound,
    Scope,
    _measures,
    _rates,
    _scope_filters,
    _visible,
)

MAX_THEME_EXAMPLES = 3
TREND_DAYS = 7


def _examples(db: Session, theme: AnswerTheme, filters: list) -> list[str]:
    rows = (
        db.query(AnswerSignal.question)
        .filter(
            *filters,
            AnswerSignal.theme_id == theme.id,
            AnswerSignal.question.isnot(None),
            AnswerSignal.embedding.isnot(None),
        )
        .order_by(AnswerSignal.embedding.cosine_distance(theme.centroid))
        .limit(MAX_THEME_EXAMPLES * 3)
    )
    unique = dict.fromkeys((row.question or "").strip() for row in rows)
    return [question for question in unique if question][:MAX_THEME_EXAMPLES]


def list_themes(db: Session, user: User, scope: Scope, *, limit: int = 20) -> dict:
    settings = analytics_settings(db)
    min_group = max(settings.min_group_size, 5)
    filters = _scope_filters(db, user, scope)
    recent_from = scope.end - timedelta(days=TREND_DAYS)
    previous_from = recent_from - timedelta(days=TREND_DAYS)
    in_window = lambda start, end: func.sum(  # noqa: E731
        cast(
            case(
                ((AnswerSignal.created_at >= start) & (AnswerSignal.created_at < end), 1), else_=0
            ),
            Integer,
        )
    )
    rows = (
        db.query(
            AnswerSignal.theme_id.label("theme_id"),
            *_measures(),
            in_window(recent_from, scope.end).label("recent"),
            in_window(previous_from, recent_from).label("previous"),
        )
        .filter(*filters, AnswerSignal.theme_id.isnot(None))
        .group_by(AnswerSignal.theme_id)
        .all()
    )
    shown = [row for row in rows if _visible(row, min_group)]
    hidden = sum(row.questions or 0 for row in rows if not _visible(row, min_group))
    unthemed = (
        db.query(func.count(AnswerSignal.id))
        .filter(*filters, AnswerSignal.theme_id.is_(None))
        .scalar()
        or 0
    )
    shown.sort(key=lambda row: -(row.questions or 0))
    shown = shown[:limit]
    themes = {
        theme.id: theme
        for theme in db.query(AnswerTheme).filter(
            AnswerTheme.id.in_([row.theme_id for row in shown] or [-1])
        )
    }
    topic_ids = {t.topic_id for t in themes.values() if t.topic_id}
    topic_names = dict(db.query(Topic.id, Topic.name).filter(Topic.id.in_(topic_ids or {-1})))
    project_ids = {t.project_id for t in themes.values() if t.project_id}
    project_names = dict(
        db.query(Project.id, Project.name).filter(Project.id.in_(project_ids or {-1}))
    )
    items = []
    for row in shown:
        theme = themes.get(row.theme_id)
        if theme is None:
            continue
        items.append(
            {
                "id": theme.id,
                "label": theme.label,
                "project_id": theme.project_id,
                "project_name": project_names.get(theme.project_id),
                "topic": (
                    {"id": theme.topic_id, "name": topic_names.get(theme.topic_id)}
                    if theme.topic_id
                    else None
                ),
                "suggested_topic": theme.suggested_topic,
                "askers": row.askers or 0,
                "recent": row.recent or 0,
                "previous": row.previous or 0,
                "examples": _examples(db, theme, filters),
                **_rates(row),
            }
        )
    return {
        "min_group_size": min_group,
        "trend_days": TREND_DAYS,
        "items": items,
        "hidden_questions": hidden,
        "pending_questions": unthemed,
    }


def set_theme_topic(db: Session, user: User, theme_id: int, topic_id: Optional[int]) -> dict:
    from core.projects import get_visible_project_ids

    theme = db.query(AnswerTheme).filter(AnswerTheme.id == theme_id).first()
    visible = get_visible_project_ids(user, db)
    if theme is None or (visible is not None and theme.project_id not in visible):
        raise AnalyticsNotFound("Thema nicht gefunden")
    if topic_id is not None:
        topic = db.query(Topic.project_id).filter(Topic.id == topic_id).first()
        if topic is None or topic.project_id not in (None, theme.project_id):
            raise AnalyticsNotFound("Topic nicht gefunden")
        theme.suggested_topic = None
    theme.topic_id = topic_id
    db.commit()
    name = db.query(Topic.name).filter(Topic.id == topic_id).scalar() if topic_id else None
    return {
        "id": theme.id,
        "topic": {"id": topic_id, "name": name} if topic_id else None,
        "suggested_topic": theme.suggested_topic,
    }
