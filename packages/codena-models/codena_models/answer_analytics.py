"""Auswertung der Antworten (E-30): Signale je Antwort, Lückengruppen, Einstellungen und Leserecht.

Ein Signal hängt an seiner Chat-Antwort (löscht der Nutzer das Gespräch, geht es mit), trägt aber keinen Nutzer:
``actor_key`` ist ein HMAC der Nutzer-ID und dient nur dem Zählen verschiedener Fragender (Mindestgruppengröße).
Nach Ablauf der Frist werden Fragetext, Embedding und ``actor_key`` geleert; die Zahlen bleiben anonym erhalten.
"""

from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    Index,
    JSON,
    Integer,
    String,
    and_,
    func,
    or_,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Session
from pgvector.sqlalchemy import Vector

from .crypto_types import EncryptedString
from .model_base import Base

# Untergrenze der Mindestgruppengröße; darunter ließen sich Einzelne wiedererkennen.
MIN_GROUP_SIZE_FLOOR = 5
GAP_STATUSES = ("open", "in_progress", "checking", "done", "dismissed")
# So viele Beispielfragen muss eine Nachprüfung belegt beantworten, damit die Lücke als erledigt gilt.
CHECK_QUESTIONS = 3


class AnswerAnalyticsSettings(Base):
    """Installationsweite Einstellungen; ohne Einschalten durch einen Admin wird nichts erfasst."""

    __tablename__ = "answer_analytics_settings"
    id = Column(Integer, primary_key=True)
    enabled = Column(Boolean, nullable=False, default=False, server_default="false")
    retention_days = Column(Integer, nullable=False, default=90, server_default="90")
    min_group_size = Column(Integer, nullable=False, default=5, server_default="5")
    minutes_per_answer = Column(Integer, nullable=False, default=5, server_default="5")
    updated_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class AnalyticsViewer(Base):
    """Recht „Auswertung“ für Nicht-Admins; sie sehen nur Projekte, die sie selbst sehen dürfen."""

    __tablename__ = "analytics_viewers"
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    granted_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class AnswerGap(Base):
    """Gruppe ähnlicher Fragen, die nicht belegt beantwortet wurden (Lücken-Arbeitsliste)."""

    __tablename__ = "answer_gaps"
    id = Column(Integer, primary_key=True)
    project_id = Column(
        Integer, ForeignKey("projects.id", ondelete="CASCADE"), nullable=True, index=True
    )
    status = Column(String(20), nullable=False, default="open", server_default="open")
    profile_key = Column(String(64), nullable=False)
    centroid = Column(Vector(1024), nullable=False)
    note = Column(EncryptedString, nullable=True)
    insight_id = Column(Integer, ForeignKey("insights.id", ondelete="SET NULL"), nullable=True)
    status_changed_by_user_id = Column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    status_changed_at = Column(DateTime(timezone=True), nullable=True)
    first_seen_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    last_seen_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    # Nachprüfung: eingefrorene Beispielfragen (JSON-Liste, verschlüsselt) und ihr Beginn.
    check_started_at = Column(DateTime(timezone=True), nullable=True)
    check_questions = Column(EncryptedString, nullable=True)


class AnswerTheme(Base):
    """Thema der Fragen (O-415): alle Fragen eines Projekts nach Ähnlichkeit gebündelt, vom Chatmodell benannt.

    Weiter gefasst als eine Lücke; ein Thema zählt gelöste wie ungelöste Fragen. ``topic_id`` ist das passende
    vorhandene Topic, ``suggested_topic`` der Namensvorschlag, wenn keines passt.
    """

    __tablename__ = "answer_themes"
    id = Column(Integer, primary_key=True)
    project_id = Column(
        Integer, ForeignKey("projects.id", ondelete="CASCADE"), nullable=True, index=True
    )
    profile_key = Column(String(64), nullable=False)
    centroid = Column(Vector(1024), nullable=False)
    label = Column(EncryptedString, nullable=True)
    suggested_topic = Column(EncryptedString, nullable=True)
    topic_id = Column(Integer, ForeignKey("topics.id", ondelete="SET NULL"), nullable=True)
    # Fragen beim letzten Benennen; wächst das Thema deutlich, wird es neu benannt.
    labeled_questions = Column(Integer, nullable=False, default=0, server_default="0")
    labeled_at = Column(DateTime(timezone=True), nullable=True)
    first_seen_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    last_seen_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class AnswerSignal(Base):
    __tablename__ = "answer_signals"
    id = Column(Integer, primary_key=True)
    chat_message_id = Column(
        Integer, ForeignKey("chat_messages.id", ondelete="CASCADE"), nullable=False, unique=True
    )
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    channel = Column(String(20), nullable=False, default="web", server_default="web")
    project_id = Column(Integer, ForeignKey("projects.id", ondelete="SET NULL"), nullable=True)
    topic_id = Column(Integer, ForeignKey("topics.id", ondelete="SET NULL"), nullable=True)
    chat_mode = Column(String(20), nullable=True)
    intent = Column(String(20), nullable=False, default="other", server_default="other")
    # Fragen ohne Abruf (Smalltalk, reine Umformulierung) zählen nicht in Beleg- und Selbstlösungsquote.
    retrieval_used = Column(Boolean, nullable=False, default=True, server_default="true")
    cited_count = Column(Integer, nullable=False, default=0, server_default="0")
    citations_rejected = Column(Boolean, nullable=False, default=False, server_default="false")
    index_stale = Column(Boolean, nullable=False, default=False, server_default="false")
    gap_kinds = Column(
        JSON().with_variant(JSONB, "postgresql"), nullable=False, default=list, server_default="[]"
    )
    feedback = Column(String(10), nullable=True)
    feedback_reason = Column(String(40), nullable=True)
    retried = Column(Integer, nullable=False, default=0, server_default="0")
    # Personenbezogen bis zum Fristablauf, danach geleert.
    actor_key = Column(String(32), nullable=True)
    question = Column(EncryptedString, nullable=True)
    embedding = Column(Vector(1024), nullable=True)
    profile_key = Column(String(64), nullable=True)
    gap_id = Column(Integer, ForeignKey("answer_gaps.id", ondelete="SET NULL"), nullable=True)
    theme_id = Column(
        Integer, ForeignKey("answer_themes.id", ondelete="SET NULL"), nullable=True, index=True
    )
    # Prüfantwort einer Nachprüfung: zählt weder in Kennzahlen noch in Lückengruppen.
    check_gap_id = Column(
        Integer, ForeignKey("answer_gaps.id", ondelete="SET NULL"), nullable=True, index=True
    )
    anonymized_at = Column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        Index("ix_answer_signals_created", "created_at"),
        Index("ix_answer_signals_project_created", "project_id", "created_at"),
        Index("ix_answer_signals_gap", "gap_id"),
    )


def analytics_settings(db: Session) -> AnswerAnalyticsSettings:
    settings = db.query(AnswerAnalyticsSettings).order_by(AnswerAnalyticsSettings.id).first()
    if settings is None:
        settings = AnswerAnalyticsSettings(
            enabled=False, retention_days=90, min_group_size=5, minutes_per_answer=5
        )
        db.add(settings)
        db.commit()
        db.refresh(settings)
    return settings


def gap_candidate():
    """Antworten, die nicht als gelöst gelten: Lücke benannt, ohne Beleg, 👎 oder wiederholt."""
    return and_(
        AnswerSignal.retrieval_used.is_(True),
        or_(
            func.jsonb_array_length(AnswerSignal.gap_kinds) > 0,
            # Ohne coalesce machte eine fehlende Bewertung (NULL) die Verneinung in der Selbstlösungsquote NULL.
            func.coalesce(AnswerSignal.feedback, "") == "down",
            AnswerSignal.retried > 0,
        ),
    )


def anonymize_expired(db: Session, now: Optional[datetime] = None) -> int:
    """Leert nach Fristablauf alles Personenbezogene; die Zahlen bleiben für Zeitreihen erhalten. Committet."""
    now = now or datetime.now(timezone.utc)
    cutoff = now - timedelta(days=analytics_settings(db).retention_days)
    count = (
        db.query(AnswerSignal)
        .filter(AnswerSignal.created_at < cutoff, AnswerSignal.anonymized_at.is_(None))
        .update(
            {
                AnswerSignal.question: None,
                AnswerSignal.embedding: None,
                AnswerSignal.actor_key: None,
                AnswerSignal.anonymized_at: now,
            },
            synchronize_session=False,
        )
    )
    db.query(AnswerGap).filter(
        AnswerGap.check_started_at < cutoff, AnswerGap.check_questions.isnot(None)
    ).update({AnswerGap.check_questions: None}, synchronize_session=False)
    db.commit()
    return count
