"""Vom Nutzer gesetzte Filter einer Wissensquelle (Status, Bearbeiter, Label …) im Chat-Abruf anwenden.

Vokabular und Quelltypen: ``codena_models.document_filters``. Hier nur die Abfrage, die Nachprüfung der Treffer
(Graph-Erweiterung kann ungefilterte Abschnitte nachziehen), die Werteliste fürs Chat-Menü und der Hinweis an das Modell.
"""

from __future__ import annotations

from typing import Optional

from sqlalchemy import and_, case, cast, false, func, literal_column, not_, or_, select
from sqlalchemy.dialects.postgresql import JSONB

from codena_models.database import DocumentChunk
from codena_models.document_filters import (
    NONE_VALUE,
    STATE_FIELD,
    DocumentFilter,
    clean_filters,
    filter_key,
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


Filters = dict[str, tuple[str, ...]]


def _as_values(values) -> tuple[str, ...]:
    """Ein Wert oder eine Liste von Werten als Tupel (bereinigte Filter tragen schon Tupel)."""
    return tuple(values) if isinstance(values, (list, tuple)) else ((values,) if values else ())


def active_filters(source, filters: Optional[dict]) -> Filters:
    return clean_filters(getattr(source, "type", None), filters) if source is not None else {}


def _jsonb():
    return cast(DocumentChunk.metadata_json, JSONB)


def _none_condition(spec: DocumentFilter):
    """Feld fehlt, ist null, leer oder eine leere Liste."""
    if spec.multi:
        field = _jsonb()[spec.field]
        kind = func.coalesce(func.jsonb_typeof(field), "null")
        return or_(kind == "null", and_(kind == "array", func.jsonb_array_length(field) == 0))
    return func.coalesce(DocumentChunk.metadata_json[spec.field].as_string(), "") == ""


def _condition(source_type: Optional[str], spec: DocumentFilter, value: str):
    if value == NONE_VALUE:
        return _none_condition(spec)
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


def _specs(source_type: Optional[str], filters: Filters):
    """(Filter, ausschließend, Werte) je gesetztem Filter, den der Quelltyp kennt."""
    for key, values in filters.items():
        name, exclude = filter_key(key)
        spec = filter_named(source_type, name)
        if spec is not None and _as_values(values):
            yield spec, exclude, _as_values(values)


def filter_clause(source_type: Optional[str], filters: Filters):
    """SQL-Bedingung für die bereinigten Filter: Werte eines Filters mit „oder“, Filter untereinander mit „und“.

    Ein ausschließender Filter verneint seine Bedingung; Dokumente ohne das Feld bleiben dabei drin
    („alle außer Anna“ behält auch die nicht zugewiesenen Tickets).
    """
    conditions = []
    for spec, exclude, values in _specs(source_type, filters):
        matches = or_(*(_condition(source_type, spec, value) for value in values))
        conditions.append(not_(func.coalesce(matches, false())) if exclude else matches)
    return and_(*conditions) if conditions else None


def _matches(meta: dict, source_type: Optional[str], spec: DocumentFilter, value: str) -> bool:
    raw = meta.get(spec.field)
    if value == NONE_VALUE:
        return raw in (None, "", [])
    if spec.multi:
        return isinstance(raw, list) and value in raw
    if raw is not None:
        return str(raw) == value
    if spec.field == STATE_FIELD:
        legacy = legacy_state_values(source_type, value)
        return bool(legacy and meta.get(legacy[0]) in legacy[1])
    return False


def chunk_matches(chunk, source_type: Optional[str], filters: Filters) -> bool:
    meta = getattr(chunk, "metadata_json", None) or {}
    return all(
        any(_matches(meta, source_type, spec, value) for value in values) != exclude
        for spec, exclude, values in _specs(source_type, filters)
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
    text = (query or "").strip()
    # „Ohne Angabe“ steht vorn, solange nicht gesucht wird (die Bezeichnung übersetzt erst das Frontend).
    leading = _none_entry(db, source, spec) if spec.allow_none and not text else []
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
    if text:
        statement = statement.where(rows.c.value.ilike(f"%{_escape_like(text)}%", escape="\\"))
    statement = (
        statement.group_by(rows.c.value)
        .order_by(func.count(func.distinct(rows.c.file_path)).desc(), rows.c.value)
        .limit(max(1, min(int(limit or MAX_LISTED_VALUES), 200)))
    )
    return leading + [
        {"value": value, "count": count} for value, count in db.execute(statement).all()
    ]


def _none_entry(db, source, spec: DocumentFilter) -> list[dict]:
    count = db.execute(
        select(func.count(func.distinct(DocumentChunk.file_path))).where(
            DocumentChunk.source_id == source.id, _none_condition(spec)
        )
    ).scalar()
    return [{"value": NONE_VALUE, "count": count}] if count else []


def _escape_like(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _value_label(name: str, value: str) -> str:
    if value == NONE_VALUE:
        return "nicht zugewiesen" if name == "assignee" else "ohne Angabe"
    return _STATE_LABELS.get(value, value) if name == "state" else value


def _describe(key: str, values) -> str:
    name, exclude = filter_key(key)
    label = _FILTER_LABELS.get(name, name)
    shown = [_value_label(name, value) for value in _as_values(values)]
    if exclude:
        quoted = [f"„{value}“" for value in shown]
        if len(quoted) == 1:
            return f"{label} nicht {quoted[0]}"
        return f"{label} weder " + " noch ".join(quoted)
    text = f"{label} " + " oder ".join(f"„{value}“" for value in shown)
    if name == "state":
        # Jira nennt offene Einträge oft „In Progress“, „Reopened“ o. ä.; ohne Hinweis verwirft das Modell sie.
        text += (
            " (Statuskategorie: offen = alles nicht Erledigte, auch „In Progress“ oder „Reopened“)"
        )
    return text


def prompt_note(source_name: str, filters: Filters, found: int) -> str:
    """Hinweis an das Modell: Der Abruf ist bereits gefiltert, Live-Suchen sollen dieselben Filter nutzen."""
    if not filters:
        return ""
    described = "; ".join(_describe(name, values) for name, values in filters.items())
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
