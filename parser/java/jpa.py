"""JPA-Abbildung: Entity-Klasse → Tabelle (``MAPS_TO_TABLE``), Feld → Spalte (``MAPS_TO_COLUMN``).

Belegt sind ``@Table(name=…, schema=…)``, ``@Column(name=…)`` und ``@JoinColumn(name=…)`` als Zeichenketten.
Ohne Angabe gilt der JPA-Standardname (Klassen- bzw. Feldname); weil Spring Boot ihn in ``snake_case`` übersetzt,
trägt die Kante beide Schreibweisen und ``naming: default``. Konstanten derselben Datei (`@Table(name = JPAUser.TABLE)`) gelten mit ihrem Wert, andere bleiben offen (kein Raten).
Statische, ``transient``- und ``@Transient``-Felder sowie reine Beziehungsfelder ohne ``@JoinColumn`` haben keine
Spalte. Aufgelöst wird beim Lesen über das Schema im Index (``backend/services/db_schema.py``).
"""

from __future__ import annotations

import re

from core.model import ParsedEdge

from .annotations import matching, namespaced, strings

PACKAGES = ["jakarta.persistence", "javax.persistence"]
_NAMES = namespaced(
    [
        "Entity",
        "Table",
        "Column",
        "JoinColumn",
        "Transient",
        "Embedded",
        "EmbeddedId",
        "OneToMany",
        "ManyToMany",
        "ManyToOne",
        "OneToOne",
        "ElementCollection",
    ],
    PACKAGES,
)
_RELATIONS = {"OneToMany", "ManyToMany", "ElementCollection", "Embedded", "EmbeddedId"}
_CAMEL = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")


def _snake(name: str) -> str:
    return _CAMEL.sub("_", name).upper()


def _literal(values: dict, key: str, constants: dict[str, str]) -> tuple[str | None, bool]:
    """(Wert, angegeben): Zeichenkette oder Konstante dieser Datei (`JPAUser.TABLE`); sonst eine Lücke."""
    raw = values.get(key)
    if raw is None:
        return None, False
    found = strings(raw)
    if found and found[0]:
        return found[0], True
    return constants.get(raw.strip()), True


def _constants(result) -> dict[str, str]:
    """`static final String`-Felder der Datei, erreichbar als `NAME` und `Klasse.NAME`."""
    classes = {
        e.qualified_name: e.name
        for e in result.entities
        if e.type in {"class", "interface", "record", "enum"}
    }
    values: dict[str, str] = {}
    for entity in result.entities:
        value = (entity.meta or {}).get("constant_value") if entity.type == "field" else None
        if value is None:
            continue
        values.setdefault(entity.name, value)
        owner = classes.get(entity.parent_qualified_name or "")
        if owner:
            values[f"{owner}.{entity.name}"] = value
    return values


def add_jpa_edges(result) -> None:
    edges: list[ParsedEdge] = []
    constants = _constants(result)
    tables: dict[str, tuple[str, str | None]] = {}
    for entity in result.entities:
        if entity.type not in {"class", "record"}:
            continue
        found = matching(entity, result, _NAMES)
        if "Entity" not in found:
            continue
        table, given = _literal(found.get("Table", {}), "name", constants)
        if given and table is None:
            continue
        schema, _given = _literal(found.get("Table", {}), "schema", constants)
        naming = "explicit" if table else "default"
        table_name = (table or entity.name).upper()
        alternatives = [] if table else [_snake(entity.name)]
        tables[entity.qualified_name] = (table_name, alternatives[0] if alternatives else None)
        edges.append(
            ParsedEdge(
                type="MAPS_TO_TABLE",
                src_name=entity.qualified_name,
                dst_name=f"{schema.upper()}.{table_name}" if schema else table_name,
                resolution="unresolved",
                src_start_line=entity.start_line,
                src_end_line=entity.start_line,
                meta={
                    "language": "sql",
                    "host_language": "java",
                    "table": table_name,
                    **({"schema": schema.upper()} if schema else {}),
                    **({"alternatives": alternatives} if alternatives else {}),
                    "naming": naming,
                    "source_qualified_name": entity.qualified_name,
                },
            )
        )
    for entity in result.entities:
        owner = tables.get(entity.parent_qualified_name or "")
        if entity.type != "field" or owner is None:
            continue
        if set(entity.meta.get("modifiers", [])) & {"static", "transient"}:
            continue
        found = matching(entity, result, _NAMES)
        if "Transient" in found:
            continue
        explicit = found.get("Column") or found.get("JoinColumn")
        if explicit is None and _RELATIONS & set(found):
            continue
        if explicit is None and {"ManyToOne", "OneToOne"} & set(found):
            # Beziehungsfeld ohne @JoinColumn: JPA bildet die Spalte aus Feld und Schlüssel, das bleibt offen.
            continue
        column, given = _literal(explicit or {}, "name", constants)
        if given and column is None:
            continue
        table_name, table_alternative = owner
        if column:
            names, naming = [column.upper()], "explicit"
        else:
            names, naming = [entity.name.upper(), _snake(entity.name)], "default"
        names = list(dict.fromkeys(names))
        edges.append(
            ParsedEdge(
                type="MAPS_TO_COLUMN",
                src_name=entity.qualified_name,
                dst_name=f"{table_name}.{names[0]}",
                resolution="unresolved",
                src_start_line=entity.start_line,
                src_end_line=entity.start_line,
                meta={
                    "language": "sql",
                    "host_language": "java",
                    "table": table_name,
                    **({"table_alternatives": [table_alternative]} if table_alternative else {}),
                    "column": names[0],
                    **({"alternatives": names[1:]} if len(names) > 1 else {}),
                    "naming": naming,
                    "source_qualified_name": entity.qualified_name,
                },
            )
        )
    result.edges.extend(edges)
