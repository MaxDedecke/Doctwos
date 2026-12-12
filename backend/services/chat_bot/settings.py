"""Einstellungen des Teams-Bots aus der Umgebung, bei jedem Aufruf frisch gelesen (Tests setzen sie zur Laufzeit).

Der Bot ist aus, solange `CODENA_TEAMS_BOT_ENABLED` nicht gesetzt ist (Opt-in je Installation, E-24).
"""

import os
from dataclasses import dataclass


def _flag(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in ("1", "true", "yes", "on")


@dataclass(frozen=True)
class TeamsSettings:
    enabled: bool
    app_id: str
    app_password: str
    tenant_id: str
    allow_code: bool

    @property
    def complete(self) -> bool:
        return bool(self.app_id and self.app_password and self.tenant_id)


def teams_settings() -> TeamsSettings:
    return TeamsSettings(
        enabled=_flag("CODENA_TEAMS_BOT_ENABLED"),
        app_id=os.environ.get("CODENA_TEAMS_APP_ID", "").strip(),
        app_password=os.environ.get("CODENA_TEAMS_APP_PASSWORD", "").strip(),
        tenant_id=os.environ.get("CODENA_TEAMS_TENANT_ID", "").strip(),
        allow_code=_flag("CODENA_TEAMS_ALLOW_CODE"),
    )
