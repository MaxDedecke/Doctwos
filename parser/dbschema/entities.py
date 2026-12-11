"""Schemaobjekte als Index-Entitäten: ``db_table`` (Tabelle, Sicht, Alias, DCLGEN-Deklaration) und ``db_column``.

Tabellen werden nicht über Dateigrenzen verdrahtet: Ein Programm nennt eine Tabelle beim Namen, das Schema liegt oft
in einem anderen Repository. Der Server ordnet beides beim Lesen über Name und Schema zu
(``backend/services/db_schema.py``); die Kanten ``REFERS_TO_TABLE`` (Sicht, Alias) tragen dafür nur den Namen.
"""

from __future__ import annotations

from core.model import Entity, ParsedEdge

from .ddl import IndexDef, OtherObject, TableDef


def _table_kind(table: TableDef) -> str:
    return "table" if table.kind == "declared" else table.kind


def table_entities(
    table: TableDef,
    *,
    qualified_name: str,
    parent_name: str | None,
    parent_qualified_name: str | None,
    origin: str,
) -> list[Entity]:
    meta = {
        "language": "sql",
        "object_type": _table_kind(table),
        "origin": origin,
        "table": table.name,
        "schema": table.schema,
        "sql_name": table.qualified,
        "column_count": len(table.columns),
    }
    for key in ("tablespace", "comment", "label", "target", "like"):
        value = getattr(table, key)
        if value:
            meta[key] = value
    if table.primary_key:
        meta["primary_key"] = table.primary_key
    if table.foreign_keys:
        meta["foreign_keys"] = table.foreign_keys
    if table.sources:
        meta["sources"] = table.sources
    entities = [
        Entity(
            type="db_table",
            name=table.name,
            start_line=table.start_line,
            end_line=table.end_line,
            parent_name=parent_name,
            qualified_name=qualified_name,
            parent_qualified_name=parent_qualified_name,
            meta=meta,
        )
    ]
    for column in table.columns:
        column_meta = {
            "language": "sql",
            "table": table.name,
            "schema": table.schema,
            "position": column.position,
            "nullable": column.nullable,
            "origin": origin,
        }
        if column.data_type:
            column_meta["data_type"] = column.data_type
        for key in ("default", "references", "comment", "label"):
            value = getattr(column, key)
            if value:
                column_meta[key] = value
        if column.primary_key or column.name.upper() in {k.upper() for k in table.primary_key}:
            column_meta["primary_key"] = True
        entities.append(
            Entity(
                type="db_column",
                name=column.name,
                start_line=column.start_line,
                end_line=column.end_line,
                parent_name=table.name,
                qualified_name=f"{qualified_name}.{column.name}",
                parent_qualified_name=qualified_name,
                meta=column_meta,
            )
        )
    return entities


def table_edges(table: TableDef, source_qualified_name: str) -> list[ParsedEdge]:
    """Sicht → gelesene Tabellen, Alias → Zieltabelle; aufgelöst wird beim Lesen über den Namen."""
    targets = [(name, "view_source") for name in table.sources]
    if table.target:
        targets.append((table.target, "alias_target"))
    return [
        ParsedEdge(
            type="REFERS_TO_TABLE",
            src_name=source_qualified_name,
            dst_name=name.upper(),
            resolution="unresolved",
            src_start_line=table.start_line,
            src_end_line=table.end_line,
            meta={
                "language": "sql",
                "relation": relation,
                "table": name.rsplit(".", 1)[-1].upper(),
                **({"schema": name.rsplit(".", 1)[0].upper()} if "." in name else {}),
            },
        )
        for name, relation in targets
    ]


def index_entity(
    index: IndexDef, *, qualified_name: str, parent_name: str, parent_qualified_name: str
) -> Entity:
    return Entity(
        type="sql_object",
        name=index.name,
        start_line=index.start_line,
        end_line=index.end_line,
        parent_name=parent_name,
        qualified_name=qualified_name,
        parent_qualified_name=parent_qualified_name,
        meta={
            "language": "sql",
            "object_type": "index",
            "schema": index.schema,
            "table": index.table,
            "columns": index.columns,
            "unique": index.unique,
        },
    )


def other_entity(
    other: OtherObject, *, qualified_name: str, parent_name: str, parent_qualified_name: str
) -> Entity:
    return Entity(
        type="sql_object",
        name=other.name,
        start_line=other.start_line,
        end_line=other.end_line,
        parent_name=parent_name,
        qualified_name=qualified_name,
        parent_qualified_name=parent_qualified_name,
        meta={"language": "sql", "object_type": other.kind},
    )
