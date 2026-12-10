"""Projektsperre des Entity-Link-Laufs in Redis und erneuter Lauf nach Änderungen während der Berechnung.

Je Projekt läuft höchstens ein Lauf. Ein zweiter Auftrag setzt ein Pending-Flag; der laufende Lauf startet am
Ende einen neuen. Die Sperre ist eine Lease (`lease_seconds`), die der Lauf je Fenster erneuert.
"""

import logging
from datetime import datetime, timezone

from celery import current_app

from codena_models.database import LinkBuilderRun
from db import SessionLocal

logger = logging.getLogger("tasks.link_builder")


def lock_keys(project_id: int) -> tuple[str, str]:
    return f"lock:compute_entity_links:{project_id}", f"pending:compute_entity_links:{project_id}"


def acquire_project_lock(
    redis_client, db, run_id: int, project_id: int, lease_seconds: int
) -> bool:
    """Sperre mit `run_id` als Besitzer; eine Sperre beendeter Läufe gilt als verwaist und wird übernommen."""
    lock_key, _ = lock_keys(project_id)
    acquired = redis_client.set(lock_key, str(run_id), ex=lease_seconds, nx=True)
    if acquired:
        return True
    current_owner = redis_client.get(lock_key)
    is_stale = False
    if current_owner:
        try:
            owner_run_id = int(current_owner)
            owner_run = db.query(LinkBuilderRun).filter(LinkBuilderRun.id == owner_run_id).first()
            if not owner_run or owner_run.status in ["completed", "failed", "skipped"]:
                is_stale = True
        except (ValueError, TypeError):
            is_stale = True
    if is_stale:
        logger.info(
            f"[LinkBuilder] Stale lock found for project {project_id} (owner run {current_owner.decode('utf-8', errors='ignore') if current_owner else 'None'}). Overriding."
        )
        redis_client.delete(lock_key)
        acquired = redis_client.set(lock_key, str(run_id), ex=lease_seconds, nx=True)
    return bool(acquired)


def skip_busy_run(redis_client, db, run, project_id: int) -> None:
    """Ein Lauf ist schon aktiv: diesen überspringen und den aktiven Lauf um einen Folgelauf bitten."""
    _, pending_key = lock_keys(project_id)
    logger.info(
        f"[LinkBuilder] Link-Berechnung für Projekt {project_id} läuft bereits. Setze pending flag."
    )
    redis_client.set(pending_key, "true")
    run.status = "skipped"
    run.progress_message = "Es läuft bereits eine Berechnung für dieses Projekt — wird danach automatisch erneut ausgeführt."
    run.finished_at = datetime.now(timezone.utc)
    db.commit()
    db.close()


def release_and_requeue(
    redis_client,
    run_id: int,
    project_id: int,
    requeue_scope: dict,
    embedding_model: str,
    min_confidence: int,
) -> None:
    """Sperre freigeben (nur als Besitzer) und bei gesetztem Pending-Flag einen neuen Lauf starten."""
    lock_key, pending_key = lock_keys(project_id)
    # Das Flag vor dem Freigeben lesen, sonst geht ein Auftrag zwischen beiden Schritten verloren.
    has_pending = redis_client.get(pending_key) == b"true"
    if has_pending:
        redis_client.delete(pending_key)
    current_owner = redis_client.get(lock_key)
    if current_owner == str(run_id).encode("utf-8"):
        redis_client.delete(lock_key)
    if not has_pending:
        return
    logger.info(
        f"[LinkBuilder] Pending flag für Projekt {project_id} is gesetzt. Starte neuen Durchlauf."
    )
    requeue_db = SessionLocal()
    try:
        new_run = LinkBuilderRun(
            task_type="entity_links",
            project_id=project_id,
            status="pending",
            embedding_model=embedding_model,
            scope_json={
                "project_id": project_id,
                "max_items": max(1, min(5000, int(requeue_scope.get("max_items") or 200))),
                "min_confidence": min_confidence,
                "params": requeue_scope.get("params") or {},
            },
            progress_message="Erneuter Durchlauf wegen Änderungen während der letzten Berechnung.",
        )
        requeue_db.add(new_run)
        requeue_db.commit()
        requeue_db.refresh(new_run)
        result = current_app.send_task(
            "compute_entity_links",
            args=[new_run.id, project_id],
            kwargs={"min_confidence": min_confidence, "embedding_model": embedding_model},
        )
        if getattr(result, "id", None):
            new_run.celery_task_id = result.id
            requeue_db.commit()
    finally:
        requeue_db.close()
