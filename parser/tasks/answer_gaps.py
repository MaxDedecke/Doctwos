"""Lückengruppen der Auswertung (E-30) auf dem vorhandenen Worker pflegen.

Fragen, deren Antwort nicht als gelöst gilt, werden eingebettet und der nächstgelegenen Gruppe im selben Projekt
zugeordnet, sonst gründen sie eine neue. Trifft eine neue Frage eine erledigte Gruppe, wird diese wieder geöffnet:
Die Lücke ist offenbar nicht geschlossen. Außerdem anonymisiert der Lauf abgelaufene Signale.
"""

import asyncio
import logging
from datetime import datetime, timezone
from time import monotonic

from sqlalchemy import func

from db import SessionLocal
from codena_models.answer_analytics import (
    AnswerGap,
    AnswerSignal,
    analytics_settings,
    anonymize_expired,
    gap_candidate,
)
from codena_models.insight_workflow import embedding_profile_key
from ollama_client import _effective_embedding_settings, _get_embeddings_sub_batch

logger = logging.getLogger(__name__)

# Kosinusabstand, bis zu dem eine Frage zu einer vorhandenen Gruppe gehört (bge-m3: Umformulierungen liegen
# meist unter 0,2, verwandte, aber andere Fragen über 0,3).
GAP_MATCH_DISTANCE = 0.25
BATCH = 32
VECTOR_DIMENSION = 1024


def _assign(db, signal: AnswerSignal, vector: list[float], key: str, now: datetime) -> None:
    distance = AnswerGap.centroid.cosine_distance(vector)
    nearest = (
        db.query(AnswerGap, distance.label("distance"))
        .filter(
            AnswerGap.profile_key == key,
            AnswerGap.project_id.is_(None)
            if signal.project_id is None
            else AnswerGap.project_id == signal.project_id,
        )
        .order_by(distance)
        .first()
    )
    if nearest is not None and nearest.distance <= GAP_MATCH_DISTANCE:
        gap = nearest.AnswerGap
        members = (
            db.query(func.count(AnswerSignal.id)).filter(AnswerSignal.gap_id == gap.id).scalar()
            or 0
        )
        centroid = list(gap.centroid)
        gap.centroid = [(c * members + v) / (members + 1) for c, v in zip(centroid, vector)]
        gap.last_seen_at = now
        if gap.status == "done":
            gap.status = "open"
            gap.status_changed_at = now
            gap.status_changed_by_user_id = None
    else:
        gap = AnswerGap(
            project_id=signal.project_id,
            status="open",
            profile_key=key,
            centroid=vector,
            first_seen_at=now,
            last_seen_at=now,
        )
        db.add(gap)
        db.flush()
    signal.gap_id = gap.id
    signal.embedding = vector
    signal.profile_key = key


async def refresh_answer_gaps(limit: int = BATCH) -> dict:
    with SessionLocal() as db:
        anonymized = anonymize_expired(db)
        if not analytics_settings(db).enabled:
            return {"anonymized": anonymized, "assigned": 0, "disabled": True}
        rows = (
            db.query(AnswerSignal.id, AnswerSignal.question)
            .filter(
                gap_candidate(),
                AnswerSignal.gap_id.is_(None),
                AnswerSignal.check_gap_id.is_(None),
                AnswerSignal.question.isnot(None),
                AnswerSignal.anonymized_at.is_(None),
            )
            .order_by(AnswerSignal.id)
            .limit(limit)
            .all()
        )
    batch = [(row.id, row.question) for row in rows if row.question]
    if not batch:
        return {"anonymized": anonymized, "assigned": 0}
    try:
        settings = _effective_embedding_settings()
    except Exception:
        return {"anonymized": anonymized, "assigned": 0, "unavailable": True}
    settings = {**settings, "base_url": settings["base_url"].rstrip("/")}
    key = embedding_profile_key(settings)
    texts = [text for _, text in batch]
    if settings["model"].startswith("nomic-embed-text"):
        texts = ["search_query: " + text for text in texts]
    started = monotonic()
    try:
        vectors = await asyncio.wait_for(
            _get_embeddings_sub_batch(texts, settings["model"], 1, settings), timeout=60
        )
    except Exception as exc:
        logger.info("Lückengruppen: Embeddings nicht verfügbar (%s)", type(exc).__name__)
        return {"anonymized": anonymized, "assigned": 0, "unavailable": True}
    if any(len(vector) != VECTOR_DIMENSION for vector in vectors):
        logger.info("Lückengruppen: Embedding-Dimension passt nicht zu %s", VECTOR_DIMENSION)
        return {"anonymized": anonymized, "assigned": 0, "unavailable": True}
    assigned, now = 0, datetime.now(timezone.utc)
    with SessionLocal() as db:
        for (signal_id, _), vector in zip(batch, vectors):
            signal = (
                db.query(AnswerSignal)
                .filter(AnswerSignal.id == signal_id)
                .with_for_update()
                .first()
            )
            # Zwischen Lesen und Einbetten kann die Antwort wiederholt oder bewertet worden sein.
            if signal is None or signal.gap_id is not None or signal.question is None:
                continue
            _assign(db, signal, vector, key, now)
            assigned += 1
        db.commit()
    logger.info("Lückengruppen: %s Fragen zugeordnet in %.1fs", assigned, monotonic() - started)
    return {"anonymized": anonymized, "assigned": assigned}
