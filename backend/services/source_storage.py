"""Dateien gelöschter Wissensquellen freigeben.

Uploads sind klein und werden sofort gelöscht. Worktree und Bare-Mirror einer Git-Quelle können bei großen
Beständen viele Gigabyte haben; sie entfernt der Parser-Task ``cleanup_git_source`` außerhalb des Requests, unter
dem Fetch-Lock des Spiegels und nur, wenn keine andere Quelle ihn noch nutzt (``parser/tasks/git_cleanup.py``).
"""

from __future__ import annotations

import logging
import os
from typing import Iterable

from codena_models.database import KnowledgeSource
from core.config import UPLOADS_DIR, celery_app

logger = logging.getLogger(__name__)

GitCheckout = tuple[int, str | None]


def git_checkouts(sources: Iterable[KnowledgeSource]) -> list[GitCheckout]:
    """Vor dem Löschen merken, welche Checkouts danach weg müssen: Quelle und ihr Spiegel-Fingerprint."""
    return [(s.id, s.repo_fingerprint) for s in sources if (s.type or "").lower() == "git"]


def remove_uploaded_file(source: KnowledgeSource) -> None:
    if source.type != "Local" or not isinstance(source.spaces, dict):
        return
    file_path = source.spaces.get("path")
    if not file_path:
        return
    full_path = os.path.join(UPLOADS_DIR, file_path)
    if os.path.exists(full_path):
        try:
            os.remove(full_path)
        except OSError as error:
            logger.error("Fehler beim Löschen von %s: %s", full_path, error)


def schedule_checkout_cleanup(checkouts: Iterable[GitCheckout]) -> None:
    """Nach dem Commit aufrufen: Der Task prüft, ob noch eine Quelle den Spiegel nutzt."""
    for source_id, fingerprint in checkouts:
        try:
            celery_app.send_task("cleanup_git_source", args=[source_id, fingerprint])
        except Exception:
            # Der nächtliche Durchlauf sweep_git_checkouts holt das nach.
            logger.exception(
                "Aufräumen des Git-Checkouts von Quelle %s nicht eingeplant", source_id
            )
