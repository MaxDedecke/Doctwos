"""Filter, mit denen der Chat den Abruf aus einer Wissensquelle einschränkt (z. B. offene Bugs von Anna oder Ben).

Jeder Adapter schreibt die Merkmale eines Dokuments in ``metadata_json``; ein Filter nennt nur das Feld und ob es eine
Liste ist. Ein weiteres System oder Merkmal kommt dazu, indem sein Adapter das Feld setzt und es hier eingetragen wird –
Abruf, Werteliste und Chat-Menü bleiben unverändert. So muss weder das Modell noch die Suche erkennen, ob nach offenen
Tickets oder einem bestimmten Bearbeiter gefragt ist.
"""

from __future__ import annotations

from dataclasses import dataclass

STATE_FIELD = "doc_state"
STATE_VALUES = ("open", "closed")
MAX_VALUE_LENGTH = 200
MAX_VALUES_PER_FILTER = 20
# Auswahlwert „ohne Angabe“ (z. B. nicht zugewiesen): passt auf Dokumente, deren Feld fehlt oder leer ist.
NONE_VALUE = "__none__"
# Vorangestellt vor den Filternamen kehrt ein Filter um: ``{"!assignee": ["Anna"]}`` heißt „alle außer Anna“.
EXCLUDE_PREFIX = "!"


@dataclass(frozen=True)
class DocumentFilter:
    name: str
    field: str
    # Feste Werte (etwa Status offen/geschlossen); leer heißt: Werte kommen aus dem Index der Quelle.
    values: tuple[str, ...] = ()
    # Das Feld enthält eine Liste (Labels, mehrere Bearbeiter); ein Dokument passt, wenn der Wert darin vorkommt.
    multi: bool = False
    # Bietet zusätzlich NONE_VALUE an (Dokumente ohne Wert, etwa nicht zugewiesene Tickets).
    allow_none: bool = False


STATE = DocumentFilter("state", STATE_FIELD, STATE_VALUES)

# Filter je Quelltyp (kleingeschrieben), in der Reihenfolge des Chat-Menüs.
FILTERS_BY_SOURCE_TYPE: dict[str, tuple[DocumentFilter, ...]] = {
    "jira": (
        STATE,
        DocumentFilter("assignee", "assignee", allow_none=True),
        DocumentFilter("priority", "priority"),
        DocumentFilter("issue_type", "issue_type"),
        DocumentFilter("label", "labels", multi=True),
        DocumentFilter("component", "components", multi=True),
    ),
    "gitlabissues": (
        STATE,
        DocumentFilter("assignee", "assignees", multi=True, allow_none=True),
        DocumentFilter("label", "labels", multi=True),
        DocumentFilter("milestone", "milestone"),
    ),
    "asana": (
        STATE,
        DocumentFilter("assignee", "assignee", allow_none=True),
        DocumentFilter("project", "projects", multi=True),
        DocumentFilter("section", "sections", multi=True),
        DocumentFilter("tag", "tags", multi=True),
    ),
    "openproject": (
        STATE,
        DocumentFilter("assignee", "assignee", allow_none=True),
        DocumentFilter("priority", "priority"),
        DocumentFilter("issue_type", "issue_type"),
        DocumentFilter("project", "projects", multi=True),
        DocumentFilter("version", "version"),
    ),
    "confluence": (
        DocumentFilter("space", "space_key"),
        DocumentFilter("ancestor", "ancestors", multi=True),
        DocumentFilter("label", "labels", multi=True),
        DocumentFilter("author", "author"),
    ),
}

# Vor Einführung von doc_state indizierte Einträge: Rohfeld und Rohwerte je vereinheitlichtem Zustand.
LEGACY_STATE_FIELDS: dict[str, tuple[str, dict[str, tuple[str, ...]]]] = {
    "gitlabissues": ("state", {"open": ("opened",), "closed": ("closed",)}),
}


def filters_for_source_type(source_type: str | None) -> tuple[DocumentFilter, ...]:
    return FILTERS_BY_SOURCE_TYPE.get((source_type or "").lower(), ())


def filter_named(source_type: str | None, name: str) -> DocumentFilter | None:
    return next((spec for spec in filters_for_source_type(source_type) if spec.name == name), None)


def filter_key(key: str) -> tuple[str, bool]:
    """(Filtername, ausschließend) eines Schlüssels; ``!assignee`` ist der ausschließende Bearbeiter-Filter."""
    return (key[len(EXCLUDE_PREFIX) :], True) if key.startswith(EXCLUDE_PREFIX) else (key, False)


def clean_filters(source_type: str | None, filters: dict | None) -> dict[str, tuple[str, ...]]:
    """Nur Filter, die der Quelltyp kennt, mit erlaubten Werten; alles andere fällt weg.

    Ein Filter trägt einen Wert oder eine Liste (Mehrfachauswahl, im Abruf mit „oder“ verknüpft). Mit
    ``EXCLUDE_PREFIX`` vor dem Namen schließt er die Werte aus („alle außer“).
    """
    cleaned: dict[str, tuple[str, ...]] = {}
    for name, raw in (filters or {}).items():
        spec = filter_named(source_type, filter_key(str(name))[0])
        if not spec:
            continue
        values: list[str] = []
        for value in raw if isinstance(raw, (list, tuple)) else [raw]:
            text = str(value).strip() if value is not None else ""
            if not text or len(text) > MAX_VALUE_LENGTH or text in values:
                continue
            if text == NONE_VALUE:
                if not spec.allow_none:
                    continue
            elif spec.values and text not in spec.values:
                continue
            values.append(text)
        if values:
            cleaned[name] = tuple(values[:MAX_VALUES_PER_FILTER])
    return cleaned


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


def person_name(person: dict | None) -> str | None:
    """Anzeigename einer Person aus Jira/GitLab/Confluence (displayName, name oder username)."""
    if not isinstance(person, dict):
        return None
    for key in ("displayName", "name", "username", "publicName"):
        value = person.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def named_values(items) -> list[str]:
    """Namen aus einer Liste von Strings oder Objekten mit ``name`` (Jira-Komponenten, Confluence-Labels)."""
    names: list[str] = []
    for item in items or []:
        value = item.get("name") if isinstance(item, dict) else item
        if isinstance(value, str) and value.strip() and value.strip() not in names:
            names.append(value.strip())
    return names
