"""Konservative Struktur für SQL-Skripte: Schema (Tabellen, Sichten, Spalten), weitere DDL-Objekte und
DML-Anweisungen je Statement mit den Spalten, die sie lesen oder schreiben (``READS_COLUMN``/``WRITES_COLUMN``)."""

from __future__ import annotations

import re
from pathlib import PurePosixPath

from code_parser import CodeParser
from core.model import Chunk, Entity, ParsedEdge, ParseResult
from dbschema.access import column_edges
from dbschema.ddl import parse_ddl
from dbschema.entities import index_entity, other_entity, table_edges, table_entities
from dbschema.tokens import tokenize
from resources._scan import Lines, mask

MAX_DML_ENTITIES = 500
_DML = (
    ("INSERT", re.compile(r"^\s*INSERT\s+(?:INTO\s+)?([\w.\"`\[\]]+)", re.IGNORECASE)),
    ("UPDATE", re.compile(r"^\s*UPDATE\s+([\w.\"`\[\]]+)", re.IGNORECASE)),
    ("DELETE", re.compile(r"^\s*DELETE\s+FROM\s+([\w.\"`\[\]]+)", re.IGNORECASE)),
    ("ALTER", re.compile(r"^\s*ALTER\s+TABLE\s+(?:ONLY\s+)?([\w.\"`\[\]]+)", re.IGNORECASE)),
    ("SELECT", re.compile(r"^\s*SELECT\b.*?\bFROM\s+([\w.\"`\[\]]+)", re.IGNORECASE | re.DOTALL)),
)


def _statements(masked: str):
    """(start_offset, end_offset) je Statement; `$$`-Körper und Klammern bleiben zusammen."""
    start, depth, dollar = 0, 0, False
    for index, char in enumerate(masked):
        if masked.startswith("$$", index):
            dollar = not dollar
        elif not dollar:
            if char == "(":
                depth += 1
            elif char == ")":
                depth = max(0, depth - 1)
            elif char == ";" and depth == 0:
                yield start, index + 1
                start = index + 1
    if masked[start:].strip():
        yield start, len(masked)


def parse_sql_file(source: str, path: str, **_: object) -> ParseResult:
    normalized = PurePosixPath(path.replace("\\", "/")).as_posix()
    masked = mask(source, line_comments=("--",), quotes="'")
    lines = Lines(source)
    root = Entity(
        type="sql_script",
        name=PurePosixPath(normalized).name,
        start_line=1,
        end_line=max(1, len(source.splitlines())),
        qualified_name=normalized,
        meta={"language": "sql", "is_file_root": True},
    )
    entities = [root]
    edges: list[ParsedEdge] = []
    seen: dict[str, int] = {}

    def add(entity: Entity) -> Entity:
        seen[entity.qualified_name] = seen.get(entity.qualified_name, 0) + 1
        if seen[entity.qualified_name] > 1:
            entity.qualified_name = f"{entity.qualified_name}#{seen[entity.qualified_name]}"
        entities.append(entity)
        return entity

    # Schemaobjekte (Tabellen, Sichten, Aliase mit Spalten) liest dbschema/ddl.py; der Rest bleibt wie bisher.
    schema = parse_ddl(source)
    for table in schema.tables:
        qname = f"{normalized}::{table.kind}:{table.qualified}"
        if qname in seen:
            continue
        built = table_entities(
            table,
            qualified_name=qname,
            parent_name=root.name,
            parent_qualified_name=normalized,
            origin="ddl",
        )
        for entity in built:
            add(entity)
        edges.extend(table_edges(table, built[0].qualified_name))
    for index in schema.indexes:
        add(
            index_entity(
                index,
                qualified_name=f"{normalized}::index:{index.name}",
                parent_name=root.name,
                parent_qualified_name=normalized,
            )
        )
    for other in schema.others:
        add(
            other_entity(
                other,
                qualified_name=f"{normalized}::{other.kind}:{other.name}",
                parent_name=root.name,
                parent_qualified_name=normalized,
            )
        )
    remaining = [(start, end) for start, end in schema.remaining]
    dml = skipped = 0
    for start, end in _statements(masked):
        text = masked[start:end]
        first = len(text) - len(text.lstrip())
        begin_offset = start + first
        if not any(lo <= begin_offset <= hi for lo, hi in remaining):
            continue
        begin_line, end_line = lines.line(begin_offset), lines.line(max(start, end - 1))
        hit = next(((kind, rx.match(text)) for kind, rx in _DML if rx.match(text)), None)
        if hit is None:
            continue
        dml += 1
        if dml > MAX_DML_ENTITIES:
            skipped += 1
            continue
        kind, match = hit
        table = match.group(1).strip('"`[]')
        statement = add(
            Entity(
                type="sql_statement",
                name=f"{kind} {table}",
                start_line=begin_line,
                end_line=end_line,
                parent_name=root.name,
                parent_qualified_name=normalized,
                qualified_name=f"{normalized}::{kind.lower()}:{table}@{begin_line}",
                meta={"language": "sql", "statement_type": kind.lower(), "table": table},
            )
        )
        edges.extend(
            column_edges(
                tokenize(source[start:end]),
                kind,
                source_qualified_name=statement.qualified_name,
                line_of=lambda offset, base=start: lines.line(base + offset),
                meta={"language": "sql"},
            )
        )
    if skipped:
        root.meta["dml_statements_not_modelled"] = skipped
    chunks = [
        Chunk(
            content=item["content"],
            start_line=item["start_line"],
            end_line=item["end_line"],
            meta={"language": "sql", "symbol_type": "source"},
        )
        for item in CodeParser("sql").chunk_file(source)
    ]
    return ParseResult(
        program_name=PurePosixPath(normalized).stem,
        path=path,
        source_format="free",
        entities=entities,
        edges=edges,
        chunks=chunks,
    )
