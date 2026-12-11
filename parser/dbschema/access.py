"""Spaltenzugriffe einer Anweisung als Kanten ``READS_COLUMN``/``WRITES_COLUMN`` (Parser-Vertrag E-15).

``dst_name`` ist ``TABELLE.SPALTE`` (Tabelle ohne Schema) oder nur ``SPALTE``, wenn die Anweisung mehrere Tabellen
nennt und der Text nicht sagt, zu welcher die Spalte gehört; dann stehen alle in ``meta.candidates``. Die
Metadaten tragen ``operation`` (Anweisungsart), ``operand_role`` (``select``, ``where``, ``set``, ``insert``,
``fetch``) und die beteiligten Hostvariablen. Aufgelöst wird beim Lesen über das Schema im Index.
"""

from __future__ import annotations

from typing import Callable

from core.model import ParsedEdge

from .dml import ColumnUse, analyze
from .tokens import Token

EDGE_TYPES = {"read": "READS_COLUMN", "write": "WRITES_COLUMN"}


def edges_for_uses(
    uses: list[ColumnUse],
    operation: str,
    *,
    source_qualified_name: str,
    line_of: Callable[[int], int],
    start_line: int | None = None,
    end_line: int | None = None,
    meta: dict | None = None,
    src_name: str | None = None,
) -> list[ParsedEdge]:
    grouped: dict[tuple[str, str, str], dict] = {}
    for use in uses:
        table = use.table.name.upper() if use.table else None
        key = (table or "", use.column.upper(), use.access)
        entry = grouped.get(key)
        if entry is None:
            entry = grouped[key] = {
                "use": use,
                "roles": [],
                "hosts": [],
                "line": line_of(use.offset),
            }
        if use.role not in entry["roles"]:
            entry["roles"].append(use.role)
        for host in use.host_variables:
            if host not in entry["hosts"]:
                entry["hosts"].append(host)
    edges = []
    for (table, column, access), entry in grouped.items():
        use: ColumnUse = entry["use"]
        edge_meta = {
            **(meta or {}),
            "operation": operation,
            "operand_role": entry["roles"][0],
            "column": column,
            "source_qualified_name": source_qualified_name,
        }
        if len(entry["roles"]) > 1:
            edge_meta["operand_roles"] = entry["roles"]
        if table:
            edge_meta["table"] = table
            if use.table and use.table.schema:
                edge_meta["schema"] = use.table.schema.upper()
        if use.candidates:
            edge_meta["candidates"] = [ref.qualified.upper() for ref in use.candidates]
        if entry["hosts"]:
            edge_meta["host_variables"] = entry["hosts"]
        edges.append(
            ParsedEdge(
                type=EDGE_TYPES[access],
                src_name=src_name or source_qualified_name,
                dst_name=f"{table}.{column}" if table else column,
                resolution="unresolved",
                src_start_line=start_line if start_line is not None else entry["line"],
                src_end_line=end_line if end_line is not None else entry["line"],
                meta=edge_meta,
            )
        )
    return edges


def column_edges(
    tokens: list[Token],
    operation: str,
    *,
    source_qualified_name: str,
    line_of: Callable[[int], int],
    meta: dict | None = None,
) -> list[ParsedEdge]:
    statement = analyze(tokens, operation)
    return edges_for_uses(
        statement.uses,
        operation.upper(),
        source_qualified_name=source_qualified_name,
        line_of=line_of,
        meta=meta,
    )
