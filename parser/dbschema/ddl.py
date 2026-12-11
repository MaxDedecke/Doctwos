"""Tabellen, Sichten, Aliase, Spalten und Schlüssel aus DDL (DB2 und allgemeines SQL) und DCLGEN.

Gelesen werden ``CREATE TABLE/VIEW/ALIAS/SYNONYM/INDEX``, ``ALTER TABLE … ADD`` (Spalte, Primär- und
Fremdschlüssel, wie ``db2look`` sie ausgibt), ``COMMENT ON``/``LABEL ON`` und ``DECLARE … TABLE`` (DCLGEN).
``SET CURRENT SCHEMA`` bzw. ``SET CURRENT SQLID`` gilt für die folgenden unqualifizierten Namen. Andere Objekte
(Sequenz, Trigger, Prozedur, …) werden nur mit Art und Namen gemeldet.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .dml import table_refs
from .tokens import LineMap, Token, closing, read_name, split_statements, split_top, tokenize

_TYPE_END = frozenset(
    {
        "NOT",
        "NULL",
        "WITH",
        "DEFAULT",
        "GENERATED",
        "PRIMARY",
        "UNIQUE",
        "REFERENCES",
        "CHECK",
        "CONSTRAINT",
        "CCSID",
        "INLINE",
        "IMPLICITLY",
        "COMPRESS",
        "FIELDPROC",
        "AS",
        "HIDDEN",
        "LOGGED",
        "NOT",
    }
)
_OTHER_OBJECTS = frozenset(
    {
        "SEQUENCE",
        "TRIGGER",
        "FUNCTION",
        "PROCEDURE",
        "TYPE",
        "DISTINCT",
        "SCHEMA",
        "TABLESPACE",
        "DATABASE",
        "STOGROUP",
        "DOMAIN",
        "MASK",
        "PERMISSION",
        "VARIABLE",
        "ROLE",
        "TRUSTED",
        "MATERIALIZED",
        "LOB",
        "AUXILIARY",
    }
)
_TERMINATOR = re.compile(r"--#SET\s+TERMINATOR\s+(\S)", re.IGNORECASE)


@dataclass
class ColumnDef:
    name: str
    data_type: str
    start_line: int
    end_line: int
    position: int
    nullable: bool = True
    default: str | None = None
    primary_key: bool = False
    references: str | None = None
    comment: str | None = None
    label: str | None = None


@dataclass
class TableDef:
    kind: str  # table | view | alias | declared (DCLGEN)
    name: str
    schema: str | None
    start_line: int
    end_line: int
    columns: list[ColumnDef] = field(default_factory=list)
    primary_key: list[str] = field(default_factory=list)
    foreign_keys: list[dict] = field(default_factory=list)
    tablespace: str | None = None
    comment: str | None = None
    label: str | None = None
    target: str | None = None  # Alias/Synonym: Zieltabelle
    sources: list[str] = field(default_factory=list)  # Sicht: gelesene Tabellen
    like: str | None = None

    @property
    def qualified(self) -> str:
        return f"{self.schema}.{self.name}" if self.schema else self.name

    def column(self, name: str) -> ColumnDef | None:
        return next((c for c in self.columns if c.name.upper() == name.upper()), None)


@dataclass
class IndexDef:
    name: str
    schema: str | None
    table: str
    columns: list[str]
    unique: bool
    start_line: int
    end_line: int


@dataclass
class OtherObject:
    kind: str
    name: str
    start_line: int
    end_line: int


@dataclass
class DdlResult:
    tables: list[TableDef] = field(default_factory=list)
    indexes: list[IndexDef] = field(default_factory=list)
    others: list[OtherObject] = field(default_factory=list)
    # Anweisungen, die kein Schemaobjekt beschreiben (DML in Skripten): (Anfang, Ende) als Zeichenposition.
    remaining: list[tuple[int, int]] = field(default_factory=list)


def _word(token: Token | None, *values: str) -> bool:
    return token is not None and token.kind == "word" and token.text.upper() in values


def _at(tokens: list[Token], index: int) -> Token | None:
    return tokens[index] if 0 <= index < len(tokens) else None


def _split(parts: list[str], default_schema: str | None) -> tuple[str, str | None]:
    return parts[-1], (parts[-2] if len(parts) >= 2 else default_schema)


def _text_of(tokens: list[Token]) -> str:
    out = ""
    for token in tokens:
        text = f"'{token.text}'" if token.kind == "string" else token.text
        if token.kind == "punct" and token.text in {"(", ")", ",", "."}:
            out = out.rstrip() + text + ("" if token.text in {"(", "."} else " ")
        else:
            out += text + " "
    return re.sub(r"\s+\)", ")", out).strip().upper()


def parse_ddl(text: str, first_line: int = 1, line_numbers: list[int] | None = None) -> DdlResult:
    terminator = _TERMINATOR.search(text)
    if terminator and terminator.group(1) != ";":
        mark = re.escape(terminator.group(1))
        text = re.sub(rf"{mark}(\s*)$", r";\1", text, flags=re.MULTILINE)
    lines = LineMap(text, first_line, line_numbers)
    result = DdlResult()
    schema: str | None = None
    for statement in split_statements(tokenize(text)):
        start, end = lines.line(statement[0].offset), lines.line(statement[-1].offset)
        head = statement[0].text.upper() if statement[0].kind == "word" else ""
        if head == "SET":
            schema = _current_schema(statement, schema)
            continue
        if head == "CREATE":
            if not _create(statement, lines, schema, result, start, end):
                result.remaining.append((statement[0].offset, statement[-1].offset))
            continue
        if head == "DECLARE" and _word(_at(statement, 2), "TABLE"):
            table = declared_table(statement, lines)
            if table is not None:
                result.tables.append(table)
            continue
        if head == "ALTER" and _word(_at(statement, 1), "TABLE"):
            if not _alter(statement, lines, schema, result):
                result.remaining.append((statement[0].offset, statement[-1].offset))
            continue
        if head in {"COMMENT", "LABEL"} and _word(_at(statement, 1), "ON"):
            _comment(statement, schema, result, head == "LABEL")
            continue
        result.remaining.append((statement[0].offset, statement[-1].offset))
    return result


def _current_schema(statement: list[Token], schema: str | None) -> str | None:
    words = [t.text.upper() for t in statement if t.kind == "word"]
    if "SCHEMA" in words or "SQLID" in words:
        value = next((t for t in reversed(statement) if t.kind in {"string", "quoted", "word"}), None)
        if value is not None and value.text.upper() not in {"SCHEMA", "SQLID", "CURRENT", "USER"}:
            return value.text.strip()
    return schema


def _find_table(result: DdlResult, parts: list[str], schema: str | None) -> TableDef | None:
    name, owner = _split(parts, schema)
    exact = [
        t
        for t in result.tables
        if t.name.upper() == name.upper() and (t.schema or "").upper() == (owner or "").upper()
    ]
    if exact:
        return exact[-1]
    loose = [t for t in result.tables if t.name.upper() == name.upper()]
    return loose[-1] if len(loose) == 1 else None


def _skip_if_not_exists(statement: list[Token], index: int) -> int:
    if _word(_at(statement, index), "IF") and _word(_at(statement, index + 1), "NOT"):
        return index + 3
    return index


def _create(
    statement: list[Token],
    lines: LineMap,
    schema: str | None,
    result: DdlResult,
    start: int,
    end: int,
) -> bool:
    index = 1
    while _word(_at(statement, index), "OR", "REPLACE", "GLOBAL", "TEMPORARY", "LARGE", "PUBLIC"):
        index += 1
    token = _at(statement, index)
    if token is None or token.kind != "word":
        return False
    kind = token.text.upper()
    if kind == "UNIQUE" and _word(_at(statement, index + 1), "INDEX"):
        return _index(statement, index + 2, True, schema, result, start, end)
    if kind == "INDEX":
        return _index(statement, index + 1, False, schema, result, start, end)
    if kind == "TABLE":
        parts, after = read_name(statement, _skip_if_not_exists(statement, index + 1))
        if not parts:
            return False
        name, owner = _split(parts, schema)
        table = TableDef("table", name, owner, start, end)
        if _word(_at(statement, after), "LIKE"):
            like, _a = read_name(statement, after + 1)
            table.like = ".".join(like) or None
        elif _at(statement, after) is not None and statement[after].text == "(":
            close = closing(statement, after)
            _elements(statement[after + 1 : close], lines, table, schema)
            rest = statement[close + 1 :]
            for i, item in enumerate(rest):
                if _word(item, "IN") and i + 1 < len(rest):
                    space, _a = read_name(rest, i + 1)
                    table.tablespace = ".".join(space) or None
                    break
        result.tables.append(table)
        return True
    if kind == "VIEW":
        parts, after = read_name(statement, _skip_if_not_exists(statement, index + 1))
        if not parts:
            return False
        name, owner = _split(parts, schema)
        view = TableDef("view", name, owner, start, end)
        if _at(statement, after) is not None and statement[after].text == "(":
            close = closing(statement, after)
            for position, part in enumerate(split_top(statement[after + 1 : close]), start=1):
                names, _a = read_name(part, 0)
                if names:
                    line = lines.line(part[0].offset)
                    view.columns.append(ColumnDef(names[-1], "", line, line, position))
            after = close + 1
        as_at = next((i for i in range(after, len(statement)) if _word(statement[i], "AS")), None)
        if as_at is not None:
            body = statement[as_at + 1 :]
            refs, _used = table_refs(body)
            view.sources = list(
                dict.fromkeys(
                    ref.qualified if ref.schema or not schema else f"{schema}.{ref.name}"
                    for ref in refs
                )
            )
            if not view.columns:
                view.columns = _view_columns(body, lines)
        result.tables.append(view)
        return True
    if kind in {"ALIAS", "SYNONYM"}:
        parts, after = read_name(statement, index + 1)
        if not parts or not _word(_at(statement, after), "FOR"):
            return False
        after += 1
        if _word(_at(statement, after), "TABLE"):
            after += 1
        target, _a = read_name(statement, after)
        name, owner = _split(parts, schema)
        alias = TableDef("alias", name, owner, start, end)
        if target:
            target_name, target_schema = _split(target, schema)
            alias.target = f"{target_schema}.{target_name}" if target_schema else target_name
        result.tables.append(alias)
        return True
    if kind in _OTHER_OBJECTS:
        look = index + 1
        while _word(_at(statement, look), "TYPE", "VIEW", "TABLE", "TABLESPACE"):
            look += 1
        parts, _after = read_name(statement, _skip_if_not_exists(statement, look))
        result.others.append(
            OtherObject(kind.lower(), ".".join(parts) or kind.lower(), start, end)
        )
        return True
    return False


def _view_columns(body: list[Token], lines: LineMap) -> list[ColumnDef]:
    """Namen der Auswahlliste einer Sicht: Alias nach AS, sonst der letzte Name eines schlichten Spaltenausdrucks."""
    select_at = next((i for i, t in enumerate(body) if _word(t, "SELECT")), None)
    if select_at is None:
        return []
    depth, end = 0, len(body)
    for i in range(select_at + 1, len(body)):
        token = body[i]
        if token.text == "(":
            depth += 1
        elif token.text == ")":
            depth -= 1
        elif depth == 0 and _word(token, "FROM"):
            end = i
            break
    columns: list[ColumnDef] = []
    for position, item in enumerate(split_top(body[select_at + 1 : end]), start=1):
        name = None
        if len(item) >= 2 and _word(item[-2], "AS") and item[-1].is_name:
            name = item[-1].text
        elif all(t.is_name or t.text == "." for t in item) and item[-1].is_name:
            name = item[-1].text
        if name and name != "*":
            line = lines.line(item[0].offset)
            columns.append(ColumnDef(name, "", line, line, position))
    return columns


def _index(
    statement: list[Token],
    index: int,
    unique: bool,
    schema: str | None,
    result: DdlResult,
    start: int,
    end: int,
) -> bool:
    parts, after = read_name(statement, _skip_if_not_exists(statement, index))
    if not parts or not _word(_at(statement, after), "ON"):
        return False
    table, after = read_name(statement, after + 1)
    columns = []
    if _at(statement, after) is not None and statement[after].text == "(":
        close = closing(statement, after)
        for part in split_top(statement[after + 1 : close]):
            names, _a = read_name(part, 0)
            if names:
                columns.append(names[-1])
    name, owner = _split(parts, schema)
    table_name, table_schema = _split(table, schema)
    result.indexes.append(
        IndexDef(
            name,
            owner,
            f"{table_schema}.{table_name}" if table_schema else table_name,
            columns,
            unique,
            start,
            end,
        )
    )
    return True


def declared_table(statement: list[Token], lines: LineMap) -> TableDef | None:
    """``DECLARE name TABLE ( … )`` aus einem DCLGEN-Member oder Programm."""
    parts, after = read_name(statement, 1)
    if not parts or not _word(_at(statement, after), "TABLE"):
        return None
    name, owner = _split(parts, None)
    table = TableDef(
        "declared",
        name,
        owner,
        lines.line(statement[0].offset),
        lines.line(statement[-1].offset),
    )
    open_at = after + 1
    if _at(statement, open_at) is not None and statement[open_at].text == "(":
        close = closing(statement, open_at)
        _elements(statement[open_at + 1 : close], lines, table, None)
    return table


def _elements(tokens: list[Token], lines: LineMap, table: TableDef, schema: str | None) -> None:
    for element in split_top(tokens):
        head = element[0].text.upper() if element[0].kind == "word" else ""
        if head == "CONSTRAINT":
            element = element[2:]
            head = element[0].text.upper() if element and element[0].kind == "word" else ""
        if head in {"PRIMARY", "FOREIGN", "UNIQUE", "CHECK", "PERIOD", "LIKE"}:
            _table_constraint(element, lines, table, schema)
            continue
        column = _column(element, lines, len(table.columns) + 1, schema)
        if column is not None:
            table.columns.append(column)
            if column.primary_key and column.name.upper() not in {
                key.upper() for key in table.primary_key
            }:
                table.primary_key.append(column.name)


def _name_list(tokens: list[Token], open_at: int) -> tuple[list[str], int]:
    if _at(tokens, open_at) is None or tokens[open_at].text != "(":
        return [], open_at
    close = closing(tokens, open_at)
    names = []
    for part in split_top(tokens[open_at + 1 : close]):
        parts, _a = read_name(part, 0)
        if parts:
            names.append(parts[-1])
    return names, close + 1


def _table_constraint(
    element: list[Token], lines: LineMap, table: TableDef, schema: str | None
) -> None:
    head = element[0].text.upper()
    if head == "PRIMARY":
        names, _after = _name_list(element, 2)
        table.primary_key = names
        wanted = {name.upper() for name in names}
        for column in table.columns:
            if column.name.upper() in wanted:
                column.primary_key = True
    elif head == "FOREIGN":
        names, after = _name_list(element, 2)
        if not _word(_at(element, after), "REFERENCES"):
            return
        target, after = read_name(element, after + 1)
        if not target:
            return
        ref_columns, _a = _name_list(element, after)
        target_name, target_schema = _split(target, schema)
        qualified = f"{target_schema}.{target_name}" if target_schema else target_name
        table.foreign_keys.append(
            {
                "columns": names,
                "table": qualified,
                "ref_columns": ref_columns,
                "line": lines.line(element[0].offset),
            }
        )
        for column in table.columns:
            if len(names) == 1 and column.name.upper() == names[0].upper():
                column.references = (
                    f"{qualified}({ref_columns[0]})" if ref_columns else qualified
                )


def _column(
    element: list[Token], lines: LineMap, position: int, schema: str | None
) -> ColumnDef | None:
    if not element[0].is_name:
        return None
    name = element[0].text
    index = 1
    type_tokens: list[Token] = []
    while index < len(element):
        token = element[index]
        if token.kind == "word" and token.text.upper() in _TYPE_END:
            # `TIMESTAMP WITH TIME ZONE` gehört zum Typ, `WITH DEFAULT` nicht.
            if token.text.upper() == "WITH" and _word(_at(element, index + 1), "TIME", "LOCAL"):
                pass
            else:
                break
        if token.text == "(":
            close = closing(element, index)
            type_tokens.extend(element[index : close + 1])
            index = close + 1
            continue
        type_tokens.append(token)
        index += 1
    column = ColumnDef(
        name,
        _text_of(type_tokens),
        lines.line(element[0].offset),
        lines.line(element[-1].offset),
        position,
    )
    while index < len(element):
        token = element[index]
        upper = token.text.upper() if token.kind == "word" else ""
        if upper == "NOT" and _word(_at(element, index + 1), "NULL"):
            column.nullable = False
            index += 2
            continue
        if upper in {"WITH", "DEFAULT"}:
            if upper == "WITH" and not _word(_at(element, index + 1), "DEFAULT"):
                index += 1
                continue
            index += 2 if upper == "WITH" else 1
            value, used = _default_value(element, index)
            column.default = value or ("WITH DEFAULT" if upper == "WITH" else None)
            index += used
            continue
        if upper == "PRIMARY" and _word(_at(element, index + 1), "KEY"):
            column.primary_key = True
            column.nullable = False
            index += 2
            continue
        if upper == "REFERENCES":
            target, after = read_name(element, index + 1)
            if target:
                ref_columns, after = _name_list(element, after)
                target_name, target_schema = _split(target, schema)
                qualified = f"{target_schema}.{target_name}" if target_schema else target_name
                column.references = (
                    f"{qualified}({ref_columns[0]})" if ref_columns else qualified
                )
            index = max(after, index + 1)
            continue
        if token.text == "(":
            index = closing(element, index) + 1
            continue
        index += 1
    return column


def _default_value(element: list[Token], index: int) -> tuple[str | None, int]:
    value = _at(element, index)
    if value is None:
        return None, 0
    if value.kind == "string":
        return f"'{value.text}'", 1
    if value.kind == "number":
        return value.text, 1
    if value.kind == "punct" and value.text in "+-" and _at(element, index + 1) is not None:
        return value.text + element[index + 1].text, 2
    if _word(value, "CURRENT") and _at(element, index + 1) is not None:
        return f"CURRENT {element[index + 1].text.upper()}", 2
    if _word(value, "USER", "NULL", "CURRENT_DATE", "CURRENT_TIMESTAMP", "CURRENT_TIME"):
        return value.text.upper(), 1
    return None, 0


def _alter(
    statement: list[Token], lines: LineMap, schema: str | None, result: DdlResult
) -> bool:
    parts, after = read_name(statement, 2)
    table = _find_table(result, parts, schema) if parts else None
    if table is None:
        return False
    rest = statement[after:]
    handled = False
    index = 0
    while index < len(rest):
        if not _word(rest[index], "ADD"):
            index += 1
            continue
        index += 1
        if _word(_at(rest, index), "COLUMN"):
            index += 1
        if _word(_at(rest, index), "CONSTRAINT"):
            index += 2
        end = next(
            (i for i in range(index, len(rest)) if _word(rest[i], "ADD", "ALTER", "DROP")),
            len(rest),
        )
        element = rest[index:end]
        if not element:
            break
        head = element[0].text.upper() if element[0].kind == "word" else ""
        if head in {"PRIMARY", "FOREIGN", "UNIQUE", "CHECK"}:
            _table_constraint(element, lines, table, schema)
        else:
            column = _column(element, lines, len(table.columns) + 1, schema)
            if column is not None and table.column(column.name) is None:
                table.columns.append(column)
        handled = True
        index = end
    return handled


def _comment(statement: list[Token], schema: str | None, result: DdlResult, label: bool) -> None:
    def apply(target: TableDef | ColumnDef, text: str) -> None:
        if label:
            target.label = text
        else:
            target.comment = text

    index = 2
    target_kind = "TABLE"
    if _word(_at(statement, index), "TABLE", "COLUMN", "VIEW", "ALIAS"):
        target_kind = statement[index].text.upper()
        index += 1
    parts, after = read_name(statement, index)
    if not parts:
        return
    if _at(statement, after) is not None and statement[after].text == "(":
        # COMMENT ON T (A IS '…', B IS '…')
        table = _find_table(result, parts, schema)
        if table is None:
            return
        close = closing(statement, after)
        for part in split_top(statement[after + 1 : close]):
            names, rest = read_name(part, 0)
            text = next((t.text for t in part[rest:] if t.kind == "string"), None)
            column = table.column(names[-1]) if names else None
            if column is not None and text is not None:
                apply(column, text)
        return
    text = next((t.text for t in statement[after:] if t.kind == "string"), None)
    if text is None:
        return
    if target_kind == "COLUMN" and len(parts) >= 2:
        table = _find_table(result, parts[:-1], schema)
        column = table.column(parts[-1]) if table is not None else None
        if column is not None:
            apply(column, text)
        return
    table = _find_table(result, parts, schema)
    if table is not None:
        apply(table, text)
