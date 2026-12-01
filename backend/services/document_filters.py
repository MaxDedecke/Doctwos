"""Vom Nutzer gesetzte Filter einer Wissensquelle (Status offen/geschlossen) im Chat-Abruf anwenden.

Vokabular und Quelltypen: ``codena_models.document_filters``. Hier nur die Abfrage, die Nachprüfung der
Treffer (Graph-Erweiterung kann ungefilterte Abschnitte nachziehen) und der Hinweis an das Modell.
"""

from __future__ import annotations

from typing import Optional

from sqlalchemy import or_

from codena_models.database import DocumentChunk
from codena_models.document_filters import STATE_FIELD, clean_filters, legacy_state_values

_STATE_LABELS = {"open": "offen", "closed": "geschlossen/erledigt"}


def active_filters(source, filters: Optional[dict]) -> dict[str, str]:
    return clean_filters(getattr(source, "type", None), filters) if source is not None else {}


def filter_clause(source_type: Optional[str], filters: dict[str, str]):
    """SQL-Bedingung auf DocumentChunk für die bereinigten Filter, None ohne Filter."""
    state = filters.get("state")
    if not state:
        return None
    conditions = [DocumentChunk.metadata_json[STATE_FIELD].as_string() == state]
    legacy = legacy_state_values(source_type, state)
    if legacy and legacy[1]:
        field, values = legacy
        conditions.append(
            DocumentChunk.metadata_json[STATE_FIELD].as_string().is_(None)
            & DocumentChunk.metadata_json[field].as_string().in_(values)
        )
    return or_(*conditions)


def chunk_matches(chunk, source_type: Optional[str], filters: dict[str, str]) -> bool:
    state = filters.get("state")
    if not state:
        return True
    meta = getattr(chunk, "metadata_json", None) or {}
    if meta.get(STATE_FIELD):
        return meta[STATE_FIELD] == state
    legacy = legacy_state_values(source_type, state)
    return bool(legacy and meta.get(legacy[0]) in legacy[1])


def prompt_note(source_name: str, filters: dict[str, str], found: int) -> str:
    """Hinweis an das Modell: Der Abruf ist bereits gefiltert, Live-Suchen sollen denselben Filter nutzen."""
    state = filters.get("state")
    if not state:
        return ""
    label = _STATE_LABELS.get(state, state)
    note = (
        f"--- FILTER DER WISSENSQUELLE ---\n"
        f"Der Nutzer hat die Quelle „{source_name}“ auf Einträge mit Status „{label}“ eingeschränkt. "
        f"Die Abschnitte unten sind bereits so gefiltert. Nenne nur Einträge mit diesem Status; "
        f"wende denselben Filter an, wenn du die Quelle mit einem Werkzeug live durchsuchst.\n"
    )
    if not found:
        note += (
            "Im Index fand sich kein passender Eintrag mit diesem Status. Sage das; vor dieser Funktion "
            "indizierte Einträge tragen ihren Status erst nach einer Neuindizierung der Quelle.\n"
        )
    return note + "\n"
