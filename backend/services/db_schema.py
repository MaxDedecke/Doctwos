"""Datenbankherkunft für das Beweispaket: Wer liest und schreibt welche Tabelle und Spalte (Auftrag 11.12.2026).

Das Schema (``db_table``/``db_column`` aus DDL, ``db2look`` oder DCLGEN) liegt oft in einem anderen Repository als die
Programme. Programme, Skripte und JPA-Klassen nennen Tabellen und Spalten deshalb nur beim Namen
(``READS_COLUMN``/``WRITES_COLUMN``, ``MAPS_TO_TABLE``/``MAPS_TO_COLUMN``, per-Programm-``sql_table``); hier werden
Name und Schema beim Lesen zugeordnet. Eine Spalte ohne Tabellenbezug (mehrere Tabellen in der Anweisung) zählt nur,
wenn das Schema ausschließt, dass ein anderer Kandidat sie hat; sonst steht sie als ``possible`` da.
Alles stammt aus dem Index und trägt ``cite``; was dort fehlt, heißt ``unknown`` und wird nicht ergänzt.
"""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field

from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from codena_models.database import CodeEdge, CodeEntity, User
from codena_models.language_profile import role_of
from services.source_access import source_visible

SCHEMA_TYPES = frozenset({"db_table", "db_column"})
COLUMN_EDGES = ("READS_COLUMN", "WRITES_COLUMN")
DB_INTENT = re.compile(
    r"spalte|column|tabelle|\btable|db2|datenbank|database|\bschema|\bsql\b|prim[aä]rschl[uü]ssel|"
    r"fremdschl[uü]ssel|primary key|foreign key|\bddl\b|dclgen|\bview\b|\bsicht\b",
    re.I,
)
_ORIGIN_RANK = {"ddl": 0, "dclgen": 1}
MAX_USERS = 30
MAX_COLUMNS = 60


def _upper(value: str | None) -> str:
    return (value or "").strip().upper()


def _cite(entity_or_path, line: int | None = None) -> str:
    if isinstance(entity_or_path, CodeEntity):
        return f"{entity_or_path.file_path}:{entity_or_path.start_line}"
    return f"{entity_or_path}:{line}"


@dataclass
class Definition:
    """Eine Tabelle oder Sicht, wie das Schema sie beschreibt, samt ihren Spalten."""

    table: CodeEntity
    columns: dict[str, CodeEntity] = field(default_factory=dict)

    @property
    def sql_name(self) -> str:
        meta = self.table.meta_json or {}
        return _upper(meta.get("sql_name")) or _upper(self.table.name)

    @property
    def name(self) -> str:
        return _upper(self.table.name)


def _split(reference: str) -> tuple[str, str | None]:
    parts = _upper(reference).split(".")
    return parts[-1], (parts[-2] if len(parts) >= 2 else None)


class SchemaIndex:
    """Alle Tabellendefinitionen eines Projekts, nach Name; je Name und Schema gilt DDL vor DCLGEN."""

    def __init__(self, db: Session, project_id: int):
        self.db = db
        self.project_id = project_id
        self._by_name: dict[str, list[Definition]] | None = None

    def _load(self) -> dict[str, list[Definition]]:
        if self._by_name is not None:
            return self._by_name
        tables = (
            self.db.query(CodeEntity)
            .filter(CodeEntity.project_id == self.project_id, CodeEntity.type == "db_table")
            .all()
        )
        definitions = {row.id: Definition(row) for row in tables}
        if definitions:
            for column in self.db.query(CodeEntity).filter(
                CodeEntity.project_id == self.project_id,
                CodeEntity.type == "db_column",
                CodeEntity.parent_id.in_(list(definitions)),
            ):
                definitions[column.parent_id].columns.setdefault(_upper(column.name), column)
        chosen: dict[str, Definition] = {}
        for definition in sorted(
            definitions.values(),
            key=lambda d: (
                _ORIGIN_RANK.get((d.table.meta_json or {}).get("origin"), 2),
                d.table.file_path or "",
            ),
        ):
            chosen.setdefault(definition.sql_name, definition)
        by_name: dict[str, list[Definition]] = defaultdict(list)
        for definition in chosen.values():
            by_name[definition.name].append(definition)
        self._by_name = by_name
        return by_name

    def lookup(
        self, reference: str, schema: str | None = None
    ) -> tuple[Definition | None, list[Definition]]:
        """(Definition, Kandidaten): eindeutig über Name und Schema, sonst None und alle gleichnamigen."""
        name, given_schema = _split(reference)
        schema = _upper(schema) or given_schema
        found = self._load().get(name, [])
        if schema:
            exact = [d for d in found if _upper((d.table.meta_json or {}).get("schema")) == schema]
            # DCLGEN ohne Schema passt zu jedem Schema.
            exact = exact or [d for d in found if not (d.table.meta_json or {}).get("schema")]
            found = exact
        if len(found) == 1:
            return found[0], []
        return None, found

    def definition_of(self, entity: CodeEntity) -> Definition | None:
        table = entity
        if entity.type == "db_column" and entity.parent_id:
            table = self.db.get(CodeEntity, entity.parent_id) or entity
        meta = table.meta_json or {}
        definition, _candidates = self.lookup(table.name, meta.get("schema"))
        return definition

    @property
    def empty(self) -> bool:
        return not self._load()


# ------------------------------------------------------------------------------------------------ Nutzer einer Tabelle
@dataclass
class _Use:
    unit: str
    unit_id: int | None
    via: str  # sql | script | jpa | view
    access: str  # read | write | map
    file_path: str
    line: int
    source_id: int | None
    column: str | None = None
    operation: str | None = None
    role: str | None = None
    host_variables: list[str] = field(default_factory=list)
    routine: str | None = None
    certainty: str = "certain"

    def as_dict(self) -> dict:
        item = {
            "unit": self.unit,
            "access": self.access,
            "via": self.via,
            "cite": f"{self.file_path}:{self.line}",
        }
        for key in ("column", "operation", "role", "routine"):
            value = getattr(self, key)
            if value:
                item[key] = value
        if self.host_variables:
            item["host_variables"] = self.host_variables
        if self.certainty != "certain":
            item["certainty"] = self.certainty
        return item


def _owners(db: Session, rows: list[CodeEntity]) -> dict[int, CodeEntity]:
    """Die umgebende Einheit (Programm, Klasse, Skript) je Entität."""
    result: dict[int, CodeEntity] = {}
    cache: dict[int, CodeEntity | None] = {}
    for row in rows:
        current, chain = row, []
        owner = None
        while current is not None:
            if current.id in cache:
                owner = cache[current.id]
                break
            chain.append(current.id)
            if role_of(current.type) == "container" or current.type in {"copybook"}:
                owner = current
                break
            current = db.get(CodeEntity, current.parent_id) if current.parent_id else None
        for item in chain:
            cache[item] = owner
        if owner is not None:
            result[row.id] = owner
    return result


def _routines(db: Session, block_ids: set[int]) -> dict[int, str]:
    """Paragraph oder Section, die einen SQL-Block enthält (COBOL ``CONTAINS``)."""
    if not block_ids:
        return {}
    rows = (
        db.query(CodeEdge.dst_entity_id, CodeEntity.name)
        .join(CodeEntity, CodeEntity.id == CodeEdge.src_entity_id)
        .filter(
            CodeEdge.type == "CONTAINS",
            CodeEdge.dst_entity_id.in_(list(block_ids)),
            CodeEntity.type.in_(("paragraph", "section")),
        )
        .all()
    )
    return {block_id: name for block_id, name in rows}


def _edge_uses(
    db: Session, edges: list[CodeEdge], via_of=lambda edge: "sql"
) -> list[tuple[CodeEdge, _Use]]:
    sources = {
        row.id: row
        for row in db.query(CodeEntity).filter(
            CodeEntity.id.in_({edge.src_entity_id for edge in edges})
        )
    }
    owners = _owners(db, list(sources.values()))
    routines = _routines(db, {row.id for row in sources.values() if row.type == "sql_block"})
    result = []
    for edge in edges:
        source = sources.get(edge.src_entity_id)
        if source is None:
            continue
        meta = edge.meta_json or {}
        owner = owners.get(source.id, source)
        access = {"READS_COLUMN": "read", "WRITES_COLUMN": "write"}.get(edge.type, "map")
        via = via_of(edge)
        unit = owner.name
        if via == "jpa" and source.type == "field":
            unit = f"{owner.name}.{source.name}" if owner is not source else source.name
        result.append(
            (
                edge,
                _Use(
                    unit=unit,
                    unit_id=owner.id,
                    via=via,
                    access=access,
                    file_path=source.file_path,
                    line=edge.src_start_line or source.start_line or 1,
                    source_id=source.source_id,
                    column=meta.get("column"),
                    operation=meta.get("operation"),
                    role=meta.get("operand_role"),
                    host_variables=list(meta.get("host_variables") or []),
                    routine=routines.get(source.id),
                ),
            )
        )
    return result


def _via(edge: CodeEdge) -> str:
    meta = edge.meta_json or {}
    if meta.get("host_language") == "java":
        return "jpa"
    if meta.get("host_language") == "cobol" or meta.get("program"):
        return "sql"
    return "script"


def _table_names(definition: Definition | None, name: str) -> set[str]:
    names = {_upper(name)}
    if definition is not None:
        names.add(definition.name)
    return names


def _column_edges(
    db: Session, project_id: int, tables: set[str], column: str | None
) -> list[CodeEdge]:
    """Spaltenkanten mit Tabellenbezug; mit ``column`` auch offene (nur Spaltenname) für die Kandidatenprüfung.

    Die Kanten bleiben Namenskanten ohne Ziel; der Teilindex ``ix_code_edges_unresolved_project_name``
    (Projekt, ``lower(dst_name)``) trägt die Suche."""
    name = func.lower(CodeEdge.dst_name)
    query = db.query(CodeEdge).filter(
        CodeEdge.project_id == project_id,
        CodeEdge.dst_entity_id.is_(None),
        CodeEdge.resolution.in_(("unresolved", "dynamic")),
        CodeEdge.type.in_((*COLUMN_EDGES, "MAPS_TO_COLUMN")),
    )
    if column:
        names = [f"{table}.{column}".lower() for table in tables] + [column.lower()]
        query = query.filter(name.in_(names))
    else:
        query = query.filter(or_(*[name.like(f"{table.lower()}.%") for table in tables]))
    return query.limit(5000).all()


def _belongs(
    edge: CodeEdge, tables: set[str], schema: str | None, index: SchemaIndex, column: str
) -> str | None:
    """``certain`` oder ``possible``, wenn die Kante die Spalte dieser Tabelle meint; sonst None."""
    meta = edge.meta_json or {}
    table = _upper(meta.get("table"))
    edge_schema = _upper(meta.get("schema"))
    if edge.type == "MAPS_TO_COLUMN":
        names = {_upper(meta.get("column")), *map(_upper, meta.get("alternatives") or [])}
        owners = {table, *map(_upper, meta.get("table_alternatives") or [])}
        if column not in names or not owners & tables:
            return None
        return "certain" if meta.get("naming") == "explicit" else "possible"
    if table:
        if table not in tables or (schema and edge_schema and edge_schema != schema):
            return None
        return "certain"
    candidates = [_split(item) for item in meta.get("candidates") or []]
    if not any(name in tables for name, _s in candidates):
        return None
    others = [(name, owner) for name, owner in candidates if name not in tables]
    for name, owner in others:
        definition, _c = index.lookup(name, owner)
        if definition is None or column in definition.columns:
            return "possible"
    return "certain"


def column_lineage(db: Session, user: User, entity: CodeEntity) -> dict | None:
    """Wer schreibt, liest oder bildet eine Spalte ab – für eine Spalte aus dem Schema."""
    if entity.project_id is None:
        return None
    index = SchemaIndex(db, entity.project_id)
    table_row = db.get(CodeEntity, entity.parent_id) if entity.parent_id else None
    table_meta = (table_row.meta_json if table_row is not None else None) or {}
    definition = index.definition_of(entity)
    column = _upper(entity.name)
    tables = _table_names(definition, table_row.name if table_row is not None else "")
    schema = _upper(table_meta.get("schema")) or None
    edges = _column_edges(db, entity.project_id, tables, column)
    writers, readers, mapped = [], [], []
    for edge, use in _edge_uses(db, edges, _via):
        certainty = _belongs(edge, tables, schema, index, column)
        if certainty is None or not source_visible(db, user, use.source_id):
            continue
        use.certainty = certainty
        target = mapped if use.via == "jpa" else writers if use.access == "write" else readers
        target.append(use)
    meta = entity.meta_json or {}
    shown = definition.columns.get(column) if definition is not None else None
    shown = shown or entity
    result = {
        "column": f"{table_meta.get('sql_name') or (table_row.name if table_row else '?')}.{entity.name}",
        "defined_at": _cite(shown),
        **{
            key: (shown.meta_json or {}).get(key)
            for key in ("data_type", "nullable", "default", "references", "comment", "label")
            if (shown.meta_json or {}).get(key) not in (None, "")
        },
        **({"primary_key": True} if meta.get("primary_key") else {}),
        "writes": [use.as_dict() for use in _sorted(writers)[:MAX_USERS]],
        "reads": [use.as_dict() for use in _sorted(readers)[:MAX_USERS]],
    }
    if mapped:
        result["mapped_by"] = [use.as_dict() for use in _sorted(mapped)[:MAX_USERS]]
    hidden = sum(max(0, len(items) - MAX_USERS) for items in (writers, readers, mapped))
    if hidden:
        result["more"] = hidden
    if not writers and not readers and not mapped:
        result["unknown"] = "No indexed program, script or mapping names this column."
    return result


def _sorted(uses: list[_Use]) -> list[_Use]:
    merged: dict[tuple, _Use] = {}
    for use in sorted(uses, key=lambda u: (u.certainty != "certain", u.unit, u.file_path, u.line)):
        key = (use.unit, use.access, use.file_path, use.line, use.column)
        merged.setdefault(key, use)
    return list(merged.values())


def _program_table_uses(
    db: Session, project_id: int, tables: set[str], schema: str | None
) -> list[_Use]:
    """Tabellenzugriffe über die per-Programm-Tabelle (READS/WRITES vom SQL-Block) und über SQL-Skripte."""
    names = set(tables)
    if schema:
        names |= {f"{schema}.{table}" for table in tables}
    refs = (
        db.query(CodeEntity)
        .filter(
            CodeEntity.project_id == project_id,
            CodeEntity.type == "sql_table",
            func.upper(CodeEntity.name).in_(sorted(names)),
        )
        .all()
    )
    uses: list[_Use] = []
    if refs:
        edges = (
            db.query(CodeEdge)
            .filter(
                CodeEdge.project_id == project_id,
                CodeEdge.type.in_(("READS", "WRITES")),
                CodeEdge.dst_entity_id.in_([ref.id for ref in refs]),
            )
            .all()
        )
        for edge, use in _edge_uses(db, edges):
            use.access = "write" if edge.type == "WRITES" else "read"
            use.operation = None
            uses.append(use)
    statements = (
        db.query(CodeEntity)
        .filter(
            CodeEntity.project_id == project_id,
            CodeEntity.type == "sql_statement",
            func.upper(CodeEntity.meta_json["table"].as_string()).in_(sorted(names)),
        )
        .limit(500)
        .all()
    )
    owners = _owners(db, statements)
    for statement in statements:
        kind = _upper((statement.meta_json or {}).get("statement_type"))
        if kind not in {"INSERT", "UPDATE", "DELETE", "SELECT"}:
            continue
        owner = owners.get(statement.id, statement)
        uses.append(
            _Use(
                unit=owner.name,
                unit_id=owner.id,
                via="script",
                access="read" if kind == "SELECT" else "write",
                file_path=statement.file_path,
                line=statement.start_line or 1,
                source_id=statement.source_id,
                operation=kind,
            )
        )
    return uses


def table_usage(db: Session, user: User, entity: CodeEntity) -> dict | None:
    """Definition, Spalten und Nutzer einer Tabelle; ``entity`` ist ``db_table`` oder eine Programm-Tabelle."""
    if entity.project_id is None:
        return None
    index = SchemaIndex(db, entity.project_id)
    meta = entity.meta_json or {}
    if entity.type == "db_table":
        definition = index.definition_of(entity)
        reference, schema = entity.name, _upper(meta.get("schema")) or None
    else:
        reference = entity.name
        definition, candidates = index.lookup(reference)
        schema = _split(reference)[1]
        if definition is None and candidates:
            return {
                "table": reference,
                "ambiguous": [
                    {"table": d.sql_name, "defined_at": _cite(d.table)} for d in candidates[:8]
                ],
                "notice": "Several schemas define a table of this name; the program does not say which one.",
            }
    tables = _table_names(definition, _split(reference)[0])
    uses = [
        use
        for use in _program_table_uses(db, entity.project_id, tables, schema)
        if source_visible(db, user, use.source_id)
    ]
    jpa_edges = (
        db.query(CodeEdge)
        .filter(
            CodeEdge.project_id == entity.project_id,
            CodeEdge.type.in_(("MAPS_TO_TABLE", "REFERS_TO_TABLE")),
            or_(
                func.upper(CodeEdge.meta_json["table"].as_string()).in_(sorted(tables)),
                CodeEdge.meta_json["alternatives"].as_string().isnot(None),
            ),
        )
        .limit(500)
        .all()
    )
    for edge, use in _edge_uses(
        db, jpa_edges, lambda e: "jpa" if e.type == "MAPS_TO_TABLE" else "view"
    ):
        edge_meta = edge.meta_json or {}
        names = {_upper(edge_meta.get("table")), *map(_upper, edge_meta.get("alternatives") or [])}
        if not names & tables or not source_visible(db, user, use.source_id):
            continue
        if edge.type == "MAPS_TO_TABLE" and edge_meta.get("naming") != "explicit":
            use.certainty = "possible"
        use.access = "map" if edge.type == "MAPS_TO_TABLE" else "read"
        uses.append(use)
    # Spaltenzugriffe je Nutzer zusammenfassen: welche Spalten liest oder schreibt die Einheit?
    columns_by_unit: dict[tuple[str, str], set[str]] = defaultdict(set)
    for edge, use in _edge_uses(db, _column_edges(db, entity.project_id, tables, None), _via):
        edge_meta = edge.meta_json or {}
        if _upper(edge_meta.get("table")) in tables and use.access in {"read", "write"}:
            columns_by_unit[(use.unit, use.access)].add(_upper(edge_meta.get("column")))
    users = []
    for use in _sorted(uses):
        item = use.as_dict()
        columns = sorted(columns_by_unit.get((use.unit, use.access), ()))
        if columns:
            item["columns"] = columns[:20]
        users.append(item)
    users.sort(key=lambda item: (item["access"] != "write", item["unit"]))
    result: dict = {"table": definition.sql_name if definition else reference}
    if definition is not None:
        table_meta = definition.table.meta_json or {}
        result.update(
            {
                "kind": table_meta.get("object_type", "table"),
                "defined_at": _cite(definition.table),
                "origin": table_meta.get("origin"),
            }
        )
        for key in (
            "primary_key",
            "foreign_keys",
            "comment",
            "label",
            "sources",
            "target",
            "tablespace",
        ):
            if table_meta.get(key):
                result[key] = table_meta[key]
        result["columns"] = [
            {
                "name": column.name,
                **{
                    key: (column.meta_json or {}).get(key)
                    for key in ("data_type", "nullable", "primary_key", "references", "comment")
                    if (column.meta_json or {}).get(key) not in (None, "", False)
                    or key == "nullable"
                },
                "cite": _cite(column),
            }
            for column in sorted(
                definition.columns.values(), key=lambda c: (c.meta_json or {}).get("position") or 0
            )[:MAX_COLUMNS]
        ]
        if len(definition.columns) > MAX_COLUMNS:
            result["more_columns"] = len(definition.columns) - MAX_COLUMNS
    else:
        result["unknown"] = (
            "No DDL or DCLGEN for this table in the index; columns and keys are unknown."
        )
    result["used_by"] = users[:MAX_USERS]
    if len(users) > MAX_USERS:
        result["more_users"] = len(users) - MAX_USERS
    return result


def unit_tables(db: Session, user: User, entity: CodeEntity) -> dict | None:
    """Tabellen und Spalten, die ein Programm, eine Klasse oder ein Skript liest oder schreibt."""
    if entity.project_id is None or not source_visible(db, user, entity.source_id):
        return None
    index = SchemaIndex(db, entity.project_id)
    ids = [
        row.id
        for row in db.query(CodeEntity.id).filter(
            CodeEntity.project_id == entity.project_id,
            CodeEntity.source_id == entity.source_id,
            CodeEntity.file_path == entity.file_path,
        )
    ]
    edges = (
        db.query(CodeEdge)
        .filter(
            CodeEdge.src_entity_id.in_(ids),
            CodeEdge.type.in_((*COLUMN_EDGES, "MAPS_TO_COLUMN", "MAPS_TO_TABLE")),
        )
        .limit(3000)
        .all()
        if ids
        else []
    )
    tables: dict[str, dict] = {}
    unresolved: list[dict] = []
    for edge in edges:
        meta = edge.meta_json or {}
        table = _upper(meta.get("table"))
        column = _upper(meta.get("column"))
        cite = f"{entity.file_path}:{edge.src_start_line}"
        if not table:
            unresolved.append(
                {"column": column, "candidates": meta.get("candidates") or [], "cite": cite}
            )
            continue
        entry = tables.get(table)
        if entry is None:
            definition, _c = index.lookup(table, meta.get("schema"))
            entry = tables[table] = {
                "table": definition.sql_name if definition else table,
                **(
                    {"defined_at": _cite(definition.table)}
                    if definition
                    else {"definition": "unknown"}
                ),
                "writes": {},
                "reads": {},
            }
            entry["_definition"] = definition
        if edge.type == "MAPS_TO_TABLE":
            entry["mapped_at"] = cite
            continue
        bucket = "writes" if edge.type == "WRITES_COLUMN" else "reads"
        if edge.type == "MAPS_TO_COLUMN":
            bucket = "mapped"
            entry.setdefault("mapped", {})
        definition = entry["_definition"]
        known = definition is None or column in definition.columns
        item = entry[bucket].setdefault(column, {"column": column, "cite": cite})
        if not known:
            item["definition"] = "unknown"
        hosts = meta.get("host_variables") or []
        if hosts:
            item.setdefault("host_variables", [])
            for host in hosts:
                if host not in item["host_variables"]:
                    item["host_variables"].append(host)
    if not tables and not unresolved:
        return None
    result_tables = []
    for entry in tables.values():
        entry.pop("_definition", None)
        for bucket in ("writes", "reads", "mapped"):
            if bucket in entry:
                values = list(entry[bucket].values())
                if values:
                    entry[bucket] = values[:MAX_COLUMNS]
                else:
                    entry.pop(bucket)
        result_tables.append(entry)
    result_tables.sort(key=lambda item: ("writes" not in item, item["table"]))
    result: dict = {"tables": result_tables[:20]}
    if unresolved:
        result["unresolved_columns"] = unresolved[:20]
    if index.empty:
        result["schema"] = (
            "No DDL or DCLGEN in the index: table and column definitions are unknown."
        )
    return result


def host_variable_columns(db: Session, user: User, entity: CodeEntity) -> dict | None:
    """Für ein COBOL-Feld: aus welchen Spalten es gefüllt wird und in welche Spalten es geschrieben wird."""
    if entity.project_id is None or entity.type != "data_item":
        return None
    owner = _owners(db, [entity]).get(entity.id)
    if owner is None:
        return None
    blocks = [
        row.id
        for row in db.query(CodeEntity.id).filter(
            CodeEntity.project_id == entity.project_id,
            CodeEntity.source_id == entity.source_id,
            CodeEntity.file_path == owner.file_path,
            CodeEntity.type == "sql_block",
        )
    ]
    if not blocks:
        return None
    name = _upper(entity.name)
    edges = (
        db.query(CodeEdge)
        .filter(CodeEdge.src_entity_id.in_(blocks), CodeEdge.type.in_(COLUMN_EDGES))
        .all()
    )
    filled, stored = [], []
    for edge in edges:
        meta = edge.meta_json or {}
        if name not in {_upper(h).split(".")[-1] for h in meta.get("host_variables") or []}:
            continue
        item = {
            "column": edge.dst_name,
            "operation": meta.get("operation"),
            "cite": f"{owner.file_path}:{edge.src_start_line}",
        }
        if meta.get("candidates"):
            item["candidates"] = meta["candidates"]
        (stored if edge.type == "WRITES_COLUMN" else filled).append(item)
    if not filled and not stored:
        return None
    if not source_visible(db, user, entity.source_id):
        return None
    result = {}
    if filled:
        result["filled_from_columns"] = filled[:20]
    if stored:
        result["stored_in_columns"] = stored[:20]
    return result


def database_evidence(db: Session, user: User, entity: CodeEntity, *, asked: bool) -> dict | None:
    """Der Baustein „Datenbank“ des Beweispakets: je nach Einheit Spalte, Tabelle, Programm oder Feld."""
    if entity.type == "db_column":
        return column_lineage(db, user, entity)
    if entity.type in {"db_table", "sql_table"}:
        return table_usage(db, user, entity)
    if not asked:
        return None
    if entity.type == "data_item":
        return host_variable_columns(db, user, entity)
    if role_of(entity.type) in {"container", "routine"} or entity.type == "copybook":
        return unit_tables(db, user, entity)
    return None


def prefer_schema(pool: list[CodeEntity], *, asked: bool = False) -> list[CodeEntity]:
    """Unter gleichnamigen Treffern zählt die Schemadefinition (DDL vor DCLGEN) vor Programmbezügen.

    Ohne Datenbankfrage nur, wenn alle Treffer Tabellen oder Spalten sind: Ein gleichnamiges COBOL-Feld bleibt
    sonst im Rennen."""
    schema = [entity for entity in pool if entity.type in SCHEMA_TYPES]
    if not schema:
        return pool
    if not asked and any(entity.type not in SCHEMA_TYPES | {"sql_table"} for entity in pool):
        return pool
    best: dict[tuple, CodeEntity] = {}
    for entity in sorted(
        schema,
        key=lambda e: (
            _ORIGIN_RANK.get((e.meta_json or {}).get("origin"), 2),
            e.file_path or "",
            e.start_line or 0,
        ),
    ):
        meta = entity.meta_json or {}
        table = _upper(meta.get("table")) if entity.type == "db_column" else _upper(entity.name)
        key = (entity.type, _upper(meta.get("schema")), table, _upper(entity.name))
        best.setdefault(key, entity)
    return list(best.values())
