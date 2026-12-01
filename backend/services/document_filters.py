"""Vom Nutzer gesetzte Filter einer Wissensquelle (Status, Bearbeiter, Label …) im Chat-Abruf anwenden.

Vokabular und Quelltypen: ``codena_models.document_filters``. Hier nur die Abfrage, die Nachprüfung der Treffer
(Graph-Erweiterung kann ungefilterte Abschnitte nachziehen), die Werteliste fürs Chat-Menü und der Hinweis an das Modell.
"""

from __future__ import annotations

from typing import Optional

from sqlalchemy import and_, case, cast, func, literal_column, or_, select
from sqlalchemy.dialects.postgresql import JSONB

from codena_models.database import DocumentChunk
from codena_models.document_filters import (
    STATE_FIELD,
    DocumentFilter,
    clean_filters,
    filter_named,
    legacy_state_values,
)

_STATE_LABELS = {"open": "offen", "closed": "geschlossen/erledigt"}
# Bezeichnungen im Modellhinweis; ein Filter ohne Eintrag erscheint mit seinem Namen.
_FILTER_LABELS = {
    "state": "Status",
    "assignee": "Bearbeiter",
    "priority": "Priorität",
    "issue_type": "Vorgangstyp",
    "label": "Label",
    "component": "Komponente",
    "milestone": "Meilenstein",
    "space": "Bereich (Space)",
    "ancestor": "unterhalb der Seite",
    "author": "zuletzt bearbeitet von",
}
MAX_LISTED_VALUES = 50


def active_filters(source, filters: Optional[dict]) -> dict[str, str]:
    return clean_filters(getattr(source, "type", None), filters) if source is not None else {}


def _jsonb():
    return cast(DocumentChunk.metadata_json, JSONB)


def _condition(source_type: Optional[str], spec: DocumentFilter, value: str):
    if spec.multi:
        return _jsonb()[spec.field].contains([value])
    condition = DocumentChunk.metadata_json[spec.field].as_string() == value
    legacy = legacy_state_values(source_type, value) if spec.field == STATE_FIELD else None
    if legacy and legacy[1]:
        field, values = legacy
        condition = or_(
            condition,
            DocumentChunk.metadata_json[STATE_FIELD].as_string().is_(None)
            & DocumentChunk.metadata_json[field].as_string().in_(values),
        )
    return condition


def filter_clause(source_type: Optional[str], filters: dict[str, str]):
    """SQL-Bedingung auf DocumentChunk für die bereinigten Filter (alle zugleich), None ohne Filter."""
    conditions = [
        _condition(source_type, spec, value)
        for name, value in filters.items()
        if (spec := filter_named(source_type, name)) is not None
    ]
    return and_(*conditions) if conditions else None


def _matches(meta: dict, source_type: Optional[str], spec: DocumentFilter, value: str) -> bool:
    raw = meta.get(spec.field)
    if spec.multi:
        return isinstance(raw, list) and value in raw
    if raw is not None:
        return str(raw) == value
    if spec.field == STATE_FIELD:
        legacy = legacy_state_values(source_type, value)
        return bool(legacy and meta.get(legacy[0]) in legacy[1])
    return False


def chunk_matches(chunk, source_type: Optional[str], filters: dict[str, str]) -> bool:
    meta = getattr(chunk, "metadata_json", None) or {}
    return all(
        _matches(meta, source_type, spec, value)
        for name, value in filters.items()
        if (spec := filter_named(source_type, name)) is not None
    )


def filter_values(
    db, source, name: str, query: str = "", limit: int = MAX_LISTED_VALUES
) -> Optional[list[dict]]:
    """Werte eines Filters in der Quelle, häufigste zuerst, mit Zahl der Dokumente; None, wenn es den Filter nicht gibt."""
    spec = filter_named(source.type, name)
    if spec is None:
        return None
    if spec.values:
        return [{"value": value, "count": None} for value in spec.values]
    if spec.multi:
        field = _jsonb()[spec.field]
        # Kein Array (fehlt oder Einzelwert) wird zur leeren Liste, sonst bricht jsonb_array_elements_text ab.
        as_list = case((func.jsonb_typeof(field) == "array", field), else_=func.jsonb_build_array())
        element = func.jsonb_array_elements_text(as_list).table_valued("value")
        base = (
            select(element.c.value.label("value"), DocumentChunk.file_path)
            .select_from(DocumentChunk)
            .join(element, literal_column("true"))
            .where(DocumentChunk.source_id == source.id, element.c.value != "")
        )
    else:
        value_col = DocumentChunk.metadata_json[spec.field].as_string()
        base = select(value_col.label("value"), DocumentChunk.file_path).where(
            DocumentChunk.source_id == source.id, value_col.is_not(None), value_col != ""
        )
    rows = base.subquery()
    statement = select(rows.c.value, func.count(func.distinct(rows.c.file_path)).label("count"))
    text = (query or "").strip()
    if text:
        statement = statement.where(rows.c.value.ilike(f"%{_escape_like(text)}%", escape="\\"))
    statement = (
        statement.group_by(rows.c.value)
        .order_by(func.count(func.distinct(rows.c.file_path)).desc(), rows.c.value)
        .limit(max(1, min(int(limit or MAX_LISTED_VALUES), 200)))
    )
    return [{"value": value, "count": count} for value, count in db.execute(statement).all()]


def _escape_like(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _describe(name: str, value: str) -> str:
    label = _FILTER_LABELS.get(name, name)
    shown = _STATE_LABELS.get(value, value) if name == "state" else value
    return f"{label} „{shown}“"


def prompt_note(source_name: str, filters: dict[str, str], found: int) -> str:
    """Hinweis an das Modell: Der Abruf ist bereits gefiltert, Live-Suchen sollen dieselben Filter nutzen."""
    if not filters:
        return ""
    described = ", ".join(_describe(name, value) for name, value in filters.items())
    note = (
        f"--- FILTER DER WISSENSQUELLE ---\n"
        f"Der Nutzer hat die Quelle „{source_name}“ eingeschränkt auf: {described}. "
        f"Die Abschnitte unten sind bereits so gefiltert. Nenne nur Einträge, die alle diese Bedingungen erfüllen; "
        f"wende dieselben Filter an, wenn du die Quelle mit einem Werkzeug live durchsuchst.\n"
    )
    if not found:
        note += (
            "Im Index fand sich kein passender Eintrag. Sage das; vor dieser Funktion indizierte Einträge tragen "
            "ihre Merkmale erst nach einer Neuindizierung der Quelle.\n"
        )
    return note + "\n"
