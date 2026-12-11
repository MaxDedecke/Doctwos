"""Welche Spalten liest oder schreibt eine SQL-Anweisung? Leichtgewichtig, ohne Katalog und ohne Raten.

Gelesen wird der Text einer einzelnen Anweisung (eingebettetes SQL, Sicht, Skript). Spalten mit Tabellen- oder
Aliasbezug gehören zu dieser Tabelle; eine unqualifizierte Spalte gehört zur einzigen Tabelle der Anweisung, bei
mehreren Tabellen bleibt sie offen und nennt alle als Kandidaten (``candidates``). Welcher Kandidat die Spalte
wirklich hat, entscheidet später das Schema, falls es im Index liegt.

Rollen (``role``): ``select`` (Auswahlliste), ``where`` (Bedingungen, Verknüpfung, Sortierung, Gruppierung),
``set`` (UPDATE … SET), ``insert`` (Spaltenliste eines INSERT), ``fetch`` (FETCH über einen Cursor).
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .tokens import Token, closing, read_name, split_top

_KEYWORDS = frozenset(
    """
    ALL AND ANY AS ASC AT BETWEEN BY CASE CAST CONCAT CROSS CURRENT CURSOR DATE DAY DAYS DECLARE DEFAULT DELETE
    DESC DISTINCT ELSE END ESCAPE EXCEPT EXISTS FETCH FINAL FIRST FOR FROM FULL GROUP HAVING HOLD HOUR HOURS IN
    INNER INSERT INTERSECT INTO IS JOIN LEFT LIKE LIMIT MATCHED MERGE MICROSECOND MICROSECONDS MINUTE MINUTES
    MONTH MONTHS NEXT NOT NULL OF OFFSET ON ONLY OPTIMIZE OR ORDER OUTER OVER PARTITION READ RETURN RIGHT ROW ROWS
    ROWSET SECOND SECONDS SELECT SET SKIP SOME TABLE THEN TIME TIMESTAMP TIMEZONE TO UNION UPDATE UR CS RR RS
    USER USING VALUES WHEN WHERE WITH WITHOUT YEAR YEARS QUERYNO LOCKED DATA EXCLUSIVE SHARE MODE KEEP UPDATE
    USE AND LOCK NO ACCESS SQLID SCHEMA SERVER PATH PACKAGESET DEGREE TRUE FALSE UNKNOWN SYSTEM_USER SESSION_USER
    CHAR CHARACTER VARCHAR DECIMAL DEC NUMERIC INTEGER INT SMALLINT BIGINT FLOAT REAL DOUBLE GRAPHIC VARGRAPHIC
    BLOB CLOB DBCLOB BINARY VARBINARY DECFLOAT XML BOOLEAN ROWID PRECISION VARYING ISOLATION ASENSITIVE
    INSENSITIVE SENSITIVE SCROLL STATIC DYNAMIC RETURNS RESULT PRIOR ABSOLUTE RELATIVE LAST BEFORE AFTER INDICATOR
    """.split()
)
_TABLE_END = frozenset(
    {
        "WHERE",
        "GROUP",
        "HAVING",
        "ORDER",
        "FETCH",
        "FOR",
        "UNION",
        "EXCEPT",
        "INTERSECT",
        "WITH",
        "OPTIMIZE",
        "QUERYNO",
        "SKIP",
        "ON",
        "USING",
        "JOIN",
        "INNER",
        "LEFT",
        "RIGHT",
        "FULL",
        "CROSS",
        "SET",
        "VALUES",
        "SELECT",
        "WHEN",
        "LIMIT",
        "OFFSET",
    }
)
_PREDICATE = frozenset({"WHERE", "ON", "HAVING", "GROUP", "ORDER", "BY"})


@dataclass(frozen=True)
class TableRef:
    name: str
    schema: str | None = None
    alias: str | None = None

    @property
    def qualified(self) -> str:
        return f"{self.schema}.{self.name}" if self.schema else self.name


@dataclass
class ColumnUse:
    column: str
    access: str  # read | write
    role: str
    table: TableRef | None = None
    candidates: tuple[TableRef, ...] = ()
    host_variables: list[str] = field(default_factory=list)
    offset: int = 0


@dataclass
class StatementColumns:
    tables: list[TableRef]
    uses: list[ColumnUse]
    # Auswahlliste je Position (für FETCH über einen Cursor): Spalten jedes Ausdrucks.
    select_items: list[list[ColumnUse]] = field(default_factory=list)


def _word(token: Token, *values: str) -> bool:
    return token.kind == "word" and token.text.upper() in values


def table_refs(tokens: list[Token]) -> tuple[list[TableRef], set[int]]:
    """Alle Tabellenbezüge einer Anweisung (auch in Unterabfragen) und die Indizes ihrer Namen- und Alias-Token."""
    refs: list[TableRef] = []
    used: set[int] = set()
    n = len(tokens)

    def take(index: int, allow_alias: bool = True) -> int:
        if index < n and tokens[index].kind == "punct" and tokens[index].text == "(":
            # Abgeleitete Tabelle `( SELECT … ) [AS] X`: der Alias ist kein Tabellenname.
            end = closing(tokens, index)
            after = end + 1
            if after < n and _word(tokens[after], "AS"):
                used.add(after)
                after += 1
            if after < n and tokens[after].is_name and tokens[after].text.upper() not in _TABLE_END:
                used.add(after)
                after += 1
            return after
        if index < n and _word(tokens[index], "TABLE", "FINAL", "OLD", "NEW"):
            return index + 1
        parts, after = read_name(tokens, index)
        if not parts or parts[-1] in _KEYWORDS and len(parts) == 1:
            return index + 1
        used.update(range(index, after))
        alias = None
        if allow_alias:
            look = after
            if look < n and _word(tokens[look], "AS"):
                used.add(look)
                look += 1
            if (
                look < n
                and tokens[look].is_name
                and tokens[look].text.upper() not in _TABLE_END
                and tokens[look].text.upper() not in _KEYWORDS
            ):
                alias = tokens[look].text.upper()
                used.add(look)
                after = look + 1
        refs.append(
            TableRef(
                name=parts[-1],
                schema=parts[-2] if len(parts) >= 2 else None,
                alias=alias,
            )
        )
        return after

    index = 0
    statement = tokens[0].text.upper() if tokens and tokens[0].kind == "word" else ""
    while index < n:
        token = tokens[index]
        upper = token.text.upper() if token.kind == "word" else ""
        if upper == "FROM" and not (index > 0 and _word(tokens[index - 1], "DISTINCT", "IS")):
            index += 1
            # FROM-Liste: Einträge durch Kommas getrennt, bis eine Klausel beginnt.
            while index < n:
                index = take(index)
                if index < n and tokens[index].kind == "punct" and tokens[index].text == ",":
                    index += 1
                    continue
                break
            continue
        if upper == "JOIN":
            index = take(index + 1)
            continue
        if upper == "UPDATE" and index == 0:
            index = take(index + 1)
            continue
        if upper == "INTO" and statement in {"INSERT", "MERGE"} and not _in_values(tokens, index):
            index = take(index + 1, allow_alias=statement == "MERGE")
            continue
        if upper == "USING" and statement == "MERGE":
            index = take(index + 1)
            continue
        if upper == "TRUNCATE":
            look = index + 1
            if look < n and _word(tokens[look], "TABLE"):
                look += 1
            index = take(look, allow_alias=False)
            continue
        index += 1
    return refs, used


def _in_values(tokens: list[Token], index: int) -> bool:
    # `SELECT … INTO :H` und `FETCH … INTO :H` nennen Hostvariablen, keine Tabelle.
    return index + 1 < len(tokens) and tokens[index + 1].kind == "host"


def _resolve(
    parts: list[str], refs: list[TableRef]
) -> tuple[TableRef | None, tuple[TableRef, ...], bool]:
    """(Tabelle, Kandidaten, bekannt) für einen Spaltennamen mit seinen Qualifizierern."""
    if len(parts) == 1:
        unique = _dedupe_refs(refs)
        if len(unique) == 1:
            return unique[0], (), True
        return None, tuple(unique), bool(unique)
    qualifier = parts[-2].upper()
    schema = parts[-3].upper() if len(parts) >= 3 else None
    for ref in refs:
        if ref.alias == qualifier and schema is None:
            return ref, (), True
    for ref in refs:
        if ref.name.upper() == qualifier and (
            schema is None or ref.schema is None or ref.schema.upper() == schema
        ):
            return ref, (), True
    # Ein unbekannter Qualifizierer (Alias einer abgeleiteten Tabelle) ist keine Tabelle des Schemas.
    return None, (), False


def _dedupe_refs(refs: list[TableRef]) -> list[TableRef]:
    seen: set[str] = set()
    out = []
    for ref in refs:
        if ref.qualified.upper() not in seen:
            seen.add(ref.qualified.upper())
            out.append(ref)
    return out


def _columns_in(
    tokens: list[Token],
    start: int,
    end: int,
    refs: list[TableRef],
    skip: set[int],
    access: str,
    role: str,
) -> list[ColumnUse]:
    uses: list[ColumnUse] = []
    index = start
    while index < end:
        token = tokens[index]
        if index in skip or not token.is_name:
            index += 1
            continue
        upper = token.text.upper()
        if token.kind == "word" and upper in _KEYWORDS:
            # `CURRENT DATE`, `CURRENT TIMESTAMP` und Ähnliches sind Sonderregister, keine Spalten.
            index += 1
            if upper == "CURRENT" and index < end and tokens[index].kind == "word":
                index += 1
            continue
        if index > start and tokens[index - 1].kind == "punct" and tokens[index - 1].text == ".":
            index += 1
            continue
        if index > 0 and _word(tokens[index - 1], "AS"):
            index += 1  # Spaltenalias
            continue
        parts, after = read_name(tokens, index)
        if after < end and tokens[after].kind == "punct" and tokens[after].text == "(":
            index = after  # Funktionsname; die Argumente werden weiter gelesen
            continue
        table, candidates, known = _resolve(parts, refs)
        if known:
            uses.append(
                ColumnUse(
                    column=parts[-1],
                    access=access,
                    role=role,
                    table=table,
                    candidates=candidates,
                    offset=token.offset,
                )
            )
        index = after
    return uses


def _hosts(tokens: list[Token]) -> list[str]:
    return [token.text.upper() for token in tokens if token.kind == "host"]


def _first_host(part: list[Token]) -> str | None:
    hosts = _hosts(part)
    return hosts[0] if hosts else None


def _find(tokens: list[Token], start: int, end: int, *words: str) -> int | None:
    depth = 0
    for index in range(start, end):
        token = tokens[index]
        if token.kind == "punct" and token.text == "(":
            depth += 1
        elif token.kind == "punct" and token.text == ")":
            depth -= 1
        elif depth == 0 and _word(token, *words):
            return index
    return None


def _offsets(part: list[Token]) -> tuple[int, int] | None:
    return (part[0].offset, part[-1].offset) if part else None


def _select(
    tokens: list[Token], start: int, end: int, refs: list[TableRef], skip: set[int]
) -> tuple[list[ColumnUse], list[list[ColumnUse]], list[str | None]]:
    """SELECT ab ``start``: Spalten der Auswahlliste je Ausdruck, Bedingungen und INTO-Hostvariablen."""
    select_at = start + 1
    if select_at < end and _word(tokens[select_at], "DISTINCT", "ALL"):
        select_at += 1
    into_at = _find(tokens, select_at, end, "INTO")
    from_at = _find(tokens, select_at, end, "FROM")
    list_end = min(i for i in (into_at, from_at, end) if i is not None)
    items = split_top(tokens[select_at:list_end])
    item_uses: list[list[ColumnUse]] = []
    position = select_at
    for item in items:
        first = tokens.index(item[0], position)
        last = first + len(item)
        item_uses.append(_columns_in(tokens, first, last, refs, skip, "read", "select"))
        position = last
    hosts: list[str | None] = []
    if into_at is not None:
        into_end = from_at if from_at is not None and from_at > into_at else end
        hosts = [_first_host(part) for part in split_top(tokens[into_at + 1 : into_end])]
        for uses, host in zip(item_uses, hosts):
            for use in uses:
                if host:
                    use.host_variables.append(host)
    rest_start = from_at if from_at is not None else list_end
    rest = _columns_in(tokens, rest_start, end, refs, skip, "read", "where")
    return [use for uses in item_uses for use in uses] + rest, item_uses, hosts


def analyze(tokens: list[Token], statement_type: str) -> StatementColumns:
    """Spaltenzugriffe einer Anweisung; ``statement_type`` wie im COBOL-Klassifikator (SELECT, INSERT, …)."""
    if not tokens:
        return StatementColumns([], [])
    refs, skip = table_refs(tokens)
    # Ein Cursorname oder Anweisungsname ist keine Spalte.
    n = len(tokens)
    kind = statement_type.upper()
    if kind == "DECLARE_CURSOR":
        select_at = _find(tokens, 0, n, "SELECT")
        if select_at is None:
            return StatementColumns(refs, [])
        uses, items, _hosts_unused = _select(tokens, select_at, n, refs, skip)
        return StatementColumns(refs, uses, items)
    if kind in {"SELECT", "VALUES"}:
        if kind == "VALUES":
            return StatementColumns(refs, [])
        uses, items, _hosts_list = _select(tokens, 0, n, refs, skip)
        return StatementColumns(refs, uses, items)
    if kind == "INSERT":
        return StatementColumns(refs, _insert(tokens, refs, skip))
    if kind == "UPDATE":
        return StatementColumns(refs, _update(tokens, 0, n, refs, skip))
    if kind == "DELETE":
        where = _find(tokens, 0, n, "WHERE")
        uses = _columns_in(tokens, where, n, refs, skip, "read", "where") if where else []
        return StatementColumns(refs, uses)
    if kind == "MERGE":
        return StatementColumns(refs, _merge(tokens, refs, skip))
    return StatementColumns(refs, [])


def _insert(tokens: list[Token], refs: list[TableRef], skip: set[int]) -> list[ColumnUse]:
    n = len(tokens)
    into_at = _find(tokens, 0, n, "INTO")
    if not refs or into_at is None:
        return []
    target = refs[0]
    _parts, index = read_name(tokens, into_at + 1)
    columns: list[ColumnUse] = []
    if index < n and tokens[index].kind == "punct" and tokens[index].text == "(":
        end = closing(tokens, index)
        for part in split_top(tokens[index + 1 : end]):
            parts, _after = read_name(part, 0)
            if parts:
                columns.append(
                    ColumnUse(
                        column=parts[-1],
                        access="write",
                        role="insert",
                        table=target,
                        offset=part[0].offset,
                    )
                )
        index = end + 1
    others: list[ColumnUse] = []
    values_at = _find(tokens, index, n, "VALUES")
    select_at = _find(tokens, index, n, "SELECT")
    if values_at is not None and values_at + 1 < n and tokens[values_at + 1].text == "(":
        end = closing(tokens, values_at + 1)
        values = split_top(tokens[values_at + 2 : end])
        for column, value in zip(columns, values):
            column.host_variables.extend(_hosts(value))
    elif select_at is not None:
        source_uses, _items, _hosts_list = _select(tokens, select_at, n, refs[1:], skip)
        others.extend(source_uses)
    return columns + others


def _update(
    tokens: list[Token], start: int, end: int, refs: list[TableRef], skip: set[int]
) -> list[ColumnUse]:
    set_at = _find(tokens, start, end, "SET")
    if set_at is None or not refs:
        return []
    target = refs[0]
    where_at = _find(tokens, set_at, end, "WHERE")
    set_end = where_at if where_at is not None else end
    uses: list[ColumnUse] = []
    position = set_at + 1
    for assignment in split_top(tokens[set_at + 1 : set_end]):
        first = tokens.index(assignment[0], position)
        last = first + len(assignment)
        position = last
        equals = next(
            (i for i, t in enumerate(assignment) if t.kind == "punct" and t.text == "="), None
        )
        if equals is None:
            continue
        left, right = assignment[:equals], assignment[equals + 1 :]
        targets: list[list[str]] = []
        if left and left[0].kind == "punct" and left[0].text == "(":
            # SET (A, B) = (:X, :Y)
            for part in split_top(left[1:-1]):
                names, _a = read_name(part, 0)
                if names:
                    targets.append(names)
            values = (
                split_top(right[1:-1])
                if right and right[0].kind == "punct" and right[0].text == "("
                else [right]
            )
        else:
            names, _a = read_name(left, 0)
            if names:
                targets.append(names)
            values = [right]
        for names, value in zip(targets, values + [values[-1]] * (len(targets) - len(values))):
            uses.append(
                ColumnUse(
                    column=names[-1],
                    access="write",
                    role="set",
                    table=target,
                    host_variables=_hosts(value),
                    offset=left[0].offset if left else first,
                )
            )
        uses.extend(
            _columns_in(tokens, first + equals + 1, last, refs, skip, "read", "set")
        )
    if where_at is not None:
        uses.extend(_columns_in(tokens, where_at, end, refs, skip, "read", "where"))
    return uses


def _merge(tokens: list[Token], refs: list[TableRef], skip: set[int]) -> list[ColumnUse]:
    n = len(tokens)
    if not refs:
        return []
    target = refs[0]
    uses: list[ColumnUse] = []
    on_at = _find(tokens, 0, n, "ON")
    first_when = _find(tokens, 0, n, "WHEN")
    if on_at is not None:
        uses.extend(
            _columns_in(tokens, on_at, first_when or n, refs, skip, "read", "where")
        )
    index = first_when or n
    while index < n:
        token = tokens[index]
        if _word(token, "UPDATE"):
            end = _find(tokens, index + 1, n, "WHEN") or n
            uses.extend(_update(tokens, index, end, [target, *refs[1:]], skip))
            index = end
            continue
        if _word(token, "INSERT") and index + 1 < n and tokens[index + 1].text == "(":
            end = closing(tokens, index + 1)
            columns = []
            for part in split_top(tokens[index + 2 : end]):
                names, _a = read_name(part, 0)
                if names:
                    columns.append(
                        ColumnUse(
                            column=names[-1],
                            access="write",
                            role="insert",
                            table=target,
                            offset=part[0].offset,
                        )
                    )
            values_at = _find(tokens, end, n, "VALUES")
            if values_at is not None and values_at + 1 < n and tokens[values_at + 1].text == "(":
                values_end = closing(tokens, values_at + 1)
                for column, value in zip(columns, split_top(tokens[values_at + 2 : values_end])):
                    column.host_variables.extend(_hosts(value))
                    first = tokens.index(value[0], values_at)
                    uses.extend(
                        _columns_in(tokens, first, first + len(value), refs, skip, "read", "insert")
                    )
                index = values_end + 1
            else:
                index = end + 1
            uses.extend(columns)
            continue
        index += 1
    return uses


def fetch_columns(
    tokens: list[Token], cursor_items: list[list[ColumnUse]]
) -> list[ColumnUse]:
    """FETCH … INTO :A, :B über die Auswahlliste des Cursors: Spalte i landet in Hostvariable i."""
    n = len(tokens)
    into_at = _find(tokens, 0, n, "INTO")
    if into_at is None:
        return []
    hosts = [_first_host(part) for part in split_top(tokens[into_at + 1 :])]
    uses: list[ColumnUse] = []
    for item, host in zip(cursor_items, hosts):
        for source in item:
            uses.append(
                ColumnUse(
                    column=source.column,
                    access="read",
                    role="fetch",
                    table=source.table,
                    candidates=source.candidates,
                    host_variables=[host] if host else [],
                    offset=tokens[into_at].offset,
                )
            )
    return uses
