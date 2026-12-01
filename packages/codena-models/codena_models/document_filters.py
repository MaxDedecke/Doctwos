"""Filter, mit denen der Chat den Abruf aus einer Wissensquelle einschränkt (z. B. nur offene Tickets).

Jeder Adapter schreibt den Zustand eines Dokuments vereinheitlicht in ``metadata_json["doc_state"]``
(``open`` oder ``closed``); der Abruf filtert nur auf dieses Feld. Ein weiteres System bekommt den Filter, indem
sein Adapter das Feld setzt und sein Quelltyp hier eingetragen wird – der gemeinsame Teil bleibt unverändert.
So muss weder das Modell noch die Suche erkennen, ob nach offenen oder geschlossenen Einträgen gefragt ist.
"""

from __future__ import annotations

STATE_FIELD = "doc_state"
STATE_VALUES = ("open", "closed")

# Filter je Quelltyp (kleingeschrieben) und ihre erlaubten Werte.
FILTERS_BY_SOURCE_TYPE: dict[str, dict[str, tuple[str, ...]]] = {
    "jira": {"state": STATE_VALUES},
    "gitlabissues": {"state": STATE_VALUES},
}

# Vor Einführung von doc_state indizierte Einträge: Rohfeld und Rohwerte je vereinheitlichtem Zustand.
LEGACY_STATE_FIELDS: dict[str, tuple[str, dict[str, tuple[str, ...]]]] = {
    "gitlabissues": ("state", {"open": ("opened",), "closed": ("closed",)}),
}


def filters_for_source_type(source_type: str | None) -> dict[str, tuple[str, ...]]:
    return FILTERS_BY_SOURCE_TYPE.get((source_type or "").lower(), {})


def clean_filters(source_type: str | None, filters: dict | None) -> dict[str, str]:
    """Nur Filter, die der Quelltyp kennt, mit erlaubtem Wert; alles andere fällt weg."""
    allowed = filters_for_source_type(source_type)
    return {
        name: str(value)
        for name, value in (filters or {}).items()
        if name in allowed and str(value) in allowed[name]
    }


def legacy_state_values(source_type: str | None, state: str) -> tuple[str, tuple[str, ...]] | None:
    """(Rohfeld, Rohwerte) älterer Einträge für ``state`` oder None."""
    legacy = LEGACY_STATE_FIELDS.get((source_type or "").lower())
    if not legacy:
        return None
    field, values = legacy
    return field, values.get(state, ())


def jira_state(status: dict | None) -> str | None:
    """Jira: Statuskategorie „done“ ist geschlossen, „new“ und „indeterminate“ sind offen."""
    if not isinstance(status, dict):
        return None
    key = ((status.get("statusCategory") or {}).get("key") or "").lower()
    if not key:
        return None
    return "closed" if key == "done" else "open"


def gitlab_state(state: str | None) -> str | None:
    if state == "opened":
        return "open"
    if state == "closed":
        return "closed"
    return None
