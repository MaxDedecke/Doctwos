"""Lizenzsperre im Worker: Bei gesperrter Lizenz (codena_models/licensing.py) startet kein Import,
Sync und keine Verknüpfung mehr; nur Log-Pflege und Diagnosepaket laufen weiter.

Ein schon wartender Sync wird mit lesbarer Meldung beendet, damit die Quelle nicht als laufend hängen bleibt.
Bei nicht lesbarem Status (Datenbank weg) läuft der Task, weil er dann ohnehin selbst scheitert.
"""

import logging

from celery import Task

from codena_models.license_state import CachedLicenseStatus
from db import SessionLocal

logger = logging.getLogger(__name__)

ALWAYS_ALLOWED = {
    "trim_logs",
    "generate_diagnostics_bundle",
    "cleanup_git_source",
    "sweep_git_checkouts",
}
SOURCE_TASKS = {
    "process_local_document",
    "process_knowledge_source",
}

license_cache = CachedLicenseStatus(SessionLocal, ttl_seconds=60.0)


def _locked_message() -> str | None:
    try:
        status = license_cache.get()
    except Exception:
        logger.warning("Lizenzstatus nicht lesbar", exc_info=True)
        return None
    return status.message if status.locked else None


class LicensedTask(Task):
    def __call__(self, *args, **kwargs):
        if self.name not in ALWAYS_ALLOWED:
            message = _locked_message()
            if message is not None:
                logger.warning(
                    "Task %s wegen Lizenzsperre nicht ausgeführt: %s", self.name, message
                )
                if self.name in SOURCE_TASKS and args:
                    from tasks.recovery import end_interrupted_sync

                    end_interrupted_sync(args[0], f"Nicht ausgeführt: {message}")
                return None
        return super().__call__(*args, **kwargs)
