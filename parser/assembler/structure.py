"""Struktur einer Assembler-Datei: Abschnitte, Datenstrukturen, Makrodefinitionen, Routinen und Felder.

Routinen sind Marken im Code, so wie COBOL-Absätze: Jede Marke vor einem Befehl beginnt eine Routine, die bis zur
nächsten Marke reicht; der Code vor der ersten Marke eines Abschnitts ist dessen Eingangsroutine (Name des
Abschnitts). Ob eine Routine per ``BAL``/``BAS`` als Unterprogramm aufgerufen wird, steht nach dem Kontrollfluss an
ihr (``meta.subroutine``). Marken vor ``DS``/``DC``/``EQU`` sind Felder. ``EQU *`` und ``DS 0H`` sind Marken im Code,
wenn ein Befehl folgt, sonst Felder.

Makros werden nie expandiert: Eine Makrodefinition ist eine eigene Einheit, ein Aufruf eine Kante dorthin.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .dialects import Dialect
from .statements import Statement, split_operands

SYMBOL = re.compile(r"^[A-Z@#$_][A-Z0-9@#$_]*$", re.IGNORECASE)
_ZERO_DUPLICATION = re.compile(r"^0[A-Z]")
_REGISTER_EQUATE = re.compile(r"^(?:R|REG|GR)\d{1,2}$")
_CONSTANT = re.compile(
    r"^(?P<dup>\d+|\([^)]*\))?(?P<type>[A-Z])(?P<mod>[ADEUBH](?=L|'|\(|$))?"
    r"(?:L(?P<len>\d+))?(?:'(?P<value>.*)'|\((?P<addr>.*)\))?$"
)
_IMPLICIT_LENGTH = {
    "F": 4,
    "H": 2,
    "D": 8,
    "E": 4,
    "A": 4,
    "V": 4,
    "Y": 2,
    "S": 2,
    "Q": 4,
    "R": 4,
    "J": 4,
    "L": 16,
}
_ALIGNED = frozenset("FHDEAVYSQRJL")
_MAX_LIST = 50


@dataclass
class Unit:
    kind: str  # asm_section, asm_dsect, asm_macro
    name: str
    qname: str
    start_line: int
    end_line: int
    meta: dict = field(default_factory=dict)
    offset: int | None = 0  # Lagezähler in Datenstrukturen, solange er sich bestimmen lässt


@dataclass
class Routine:
    name: str
    qname: str
    unit: Unit
    start_line: int
    end_line: int
    meta: dict = field(default_factory=dict)
    statements: list[Statement] = field(default_factory=list)


@dataclass
class Field:
    name: str
    qname: str
    parent_qname: str
    parent_name: str
    statement: Statement
    meta: dict


@dataclass
class Structure:
    units: list[Unit] = field(default_factory=list)
    routines: list[Routine] = field(default_factory=list)
    fields: list[Field] = field(default_factory=list)
    # (Einheit oder None für die Datei, Anweisung) für COPY und Makroaufrufe außerhalb des Codes
    unit_statements: list[tuple[Unit | None, Statement]] = field(default_factory=list)
    macro_calls: list[tuple[Unit, Statement]] = field(default_factory=list)  # in Makrodefinitionen
    entries: set[str] = field(default_factory=set)
    externals: set[str] = field(default_factory=set)
    registers: dict[str, int] = field(default_factory=dict)  # Registergleichsetzungen (R15 EQU 15)
    address_constants: dict[str, str] = field(
        default_factory=dict
    )  # Feld -> Ziel einer V-/A-Konstante


def build_structure(
    statements: list[Statement], root_qname: str, root_name: str, dialect: Dialect
) -> Structure:
    result = Structure()
    units: dict[str, Unit] = {}
    current: Unit | None = None
    current_routine: dict[str, Routine] = {}
    macro: Unit | None = None
    macro_dsect: Unit | None = None  # Dummy-Abschnitt, den die Makrodefinition beschreibt
    macro_depth = 0
    expect_prototype = False
    macro_start = 0
    seen: set[str] = set()

    def unit(kind: str, name: str, statement: Statement) -> Unit:
        key = f"{kind}:{name}"
        if key not in units:
            prefix = "macro." if kind == "asm_macro" else ""
            units[key] = Unit(
                kind,
                name,
                f"{root_qname}::{prefix}{name}",
                statement.start_line,
                statement.end_line,
            )
            result.units.append(units[key])
        return units[key]

    for index, statement in enumerate(statements):
        operation = statement.operation
        label = statement.label.upper()
        if operation == "END":
            break
        if operation == "MACRO":
            macro_depth += 1
            expect_prototype = macro_depth == 1
            macro_start = statement.start_line if expect_prototype else macro_start
            continue
        if macro_depth:
            if expect_prototype:
                expect_prototype = False
                macro = unit("asm_macro", operation, statement)
                macro.start_line = min(macro.start_line, macro_start)
                macro.meta["prototype"] = statement.text.strip()[:160]
                macro_dsect = None
                continue
            if operation == "MEND":
                macro_depth -= 1
                if macro_depth == 0 and macro is not None:
                    macro.end_line = statement.end_line
                    macro = None
                    macro_dsect = None
                continue
            if macro is not None and macro_depth == 1:
                macro_dsect = _macro_dsect(
                    result, unit, macro, macro_dsect, statement, dialect, seen
                )
            if macro is not None and macro_depth == 1 and _is_macro_call(operation, dialect):
                result.macro_calls.append((macro, statement))
            continue

        if operation in dialect.sections:
            if operation == "LOCTR" and current is not None:
                continue
            current = unit("asm_section", label or "PRIVATE", statement)
            current.meta.setdefault("directive", operation)
            current.end_line = max(current.end_line, statement.end_line)
            continue
        if operation in dialect.data_sections:
            current = unit("asm_dsect", label or "PRIVATE", statement)
            current.end_line = max(current.end_line, statement.end_line)
            continue
        if current is not None:
            current.end_line = max(current.end_line, statement.end_line)
        if operation in ("ENTRY", "EXTRN", "WXTRN"):
            names = {item.strip().upper() for item in split_operands(statement.operands)}
            target = result.entries if operation == "ENTRY" else result.externals
            target.update(name for name in names if SYMBOL.match(name))
            continue
        if operation in ("AMODE", "RMODE"):
            section = units.get(f"asm_section:{label}")
            if section is not None:
                section.meta[operation.lower()] = statement.operands.strip()
            continue
        if operation == "EQU":
            _equate(result, statement, label)
        if operation in dialect.storage:
            _address_constant(result, statement, label)
        if operation == "COPY":
            result.unit_statements.append((current, statement))
            continue
        if operation == "ORG" and current is not None:
            current.offset = None
        if operation in dialect.directives or operation in dialect.conditional_assembly:
            labeled = bool(label and SYMBOL.match(label))
            if operation in ("EQU", *dialect.storage) and labeled:
                if current is None:
                    _add_field(result, None, root_qname, root_name, statement, dialect, seen)
                else:
                    _place_label(
                        result,
                        current,
                        current_routine,
                        statement,
                        statements,
                        index,
                        dialect,
                        seen,
                    )
            elif (
                operation in dialect.storage and current is not None and current.kind == "asm_dsect"
            ):
                _place_offset(
                    current, statement, _storage_meta(statement.operands.strip(), operation)
                )
            continue

        # Befehl oder Makroaufruf
        labeled = bool(label and SYMBOL.match(label))
        opens_section = labeled and (
            operation in dialect.section_macros
            or (
                operation == dialect.procedure_macro
                and _procedure_type(statement) in dialect.procedure_entry_types
                and (current is None or current.name == "PRIVATE")
            )
        )
        if opens_section:
            current = unit("asm_section", label, statement)
            current.meta.setdefault("directive", operation)
        elif (
            labeled
            and operation == dialect.procedure_macro
            and _procedure_type(statement) in dialect.procedure_entry_types
        ):
            result.entries.add(label)
        if current is None:
            current = unit("asm_section", "PRIVATE", statement)
        current.end_line = max(current.end_line, statement.end_line)
        if current.kind == "asm_dsect" or operation in dialect.data_macros:
            if label and SYMBOL.match(label):
                _add_field(result, current, current.qname, current.name, statement, dialect, seen)
            result.unit_statements.append((current, statement))
            continue
        routine = current_routine.get(current.qname)
        if labeled and f"{current.qname}.{label}" not in seen:
            routine = _new_routine(result, current, label, statement, seen)
            current_routine[current.qname] = routine
            if opens_section:
                routine.meta["section_entry"] = True
            if operation == dialect.procedure_macro and _procedure_type(statement):
                routine.meta["procedure_type"] = _procedure_type(statement)
        elif routine is None:
            routine = _new_routine(result, current, current.name, statement, seen)
            routine.meta["section_entry"] = True
            current_routine[current.qname] = routine
        routine.statements.append(statement)
        routine.end_line = statement.end_line

    for item in result.units:
        if item.kind != "asm_macro":
            item.end_line = max(
                [item.end_line]
                + [r.end_line for r in result.routines if r.unit is item]
                + [f.statement.end_line for f in result.fields if f.parent_qname == item.qname]
            )
    return result


def _macro_dsect(
    result: Structure,
    unit,
    macro: Unit,
    current: Unit | None,
    statement: Statement,
    dialect: Dialect,
    seen: set[str],
) -> Unit | None:
    """Satzaufbau in einer Makrodefinition (``IECDSECS``, ``DCBD``): ``NAME DSECT`` mit festen Feldnamen, oder Felder
    ohne eigenen Dummy-Abschnitt (``IECSDSL1``), die am Makro hängen.

    Das Makro wird nicht expandiert; seine Felder stehen mit ihren Zeilen in der Makrodatei, so wie die Felder eines
    ``COPY``-Members. Namen mit ``&`` entstehen erst beim Aufruf und bleiben draußen. Bedingte Assemblierung
    (``AIF``/``AGO``) macht die Lage der Felder unbestimmbar, die Namen bleiben gültig.
    """
    operation = statement.operation
    label = statement.label.upper()
    fixed = bool(label and SYMBOL.match(label))
    if operation in dialect.data_sections:
        if not fixed:
            return None
        dsect = unit("asm_dsect", label, statement)
        dsect.meta.setdefault("macro", macro.name)
        dsect.end_line = max(dsect.end_line, statement.end_line)
        return dsect
    if operation in dialect.sections:
        return None
    if current is None:
        # Felder ohne eigenen DSECT (``IECSDSL1 (1)`` erzeugt sie im Abschnitt des Aufrufers): Felder des Makros.
        if fixed and operation in ("EQU", *dialect.storage):
            _add_field(result, macro, macro.qname, macro.name, statement, dialect, seen)
        return None
    if operation in dialect.conditional_assembly or operation == "ORG":
        current.offset = None
        return current
    if operation in ("EQU", *dialect.storage):
        if fixed:
            _add_field(result, current, current.qname, current.name, statement, dialect, seen)
        elif operation in dialect.storage:
            _place_offset(current, statement, _storage_meta(statement.operands.strip(), operation))
        current.end_line = max(current.end_line, statement.end_line)
    return current


def _is_macro_call(operation: str, dialect: Dialect) -> bool:
    return not (
        operation.startswith("&")
        or operation in dialect.directives
        or operation in dialect.conditional_assembly
        or dialect.is_instruction(operation)
    )


def _procedure_type(statement: Statement) -> str:
    """``TYP=`` eines Prozedurbeginns (``@ENTR TYP=E``); leer, wenn nicht angegeben."""
    return _keywords(statement.operands).get("TYP", "")


def _new_routine(
    result: Structure, unit: Unit, name: str, statement: Statement, seen: set[str]
) -> Routine:
    qname = f"{unit.qname}.{name}"
    seen.add(qname)
    routine = Routine(name, qname, unit, statement.start_line, statement.end_line)
    result.routines.append(routine)
    return routine


def _place_label(
    result: Structure,
    unit: Unit,
    current_routine: dict[str, Routine],
    statement: Statement,
    statements: list[Statement],
    index: int,
    dialect: Dialect,
    seen: set[str],
) -> None:
    """``EQU *``/``DS 0H`` vor einem Befehl beginnt eine Routine; alles andere ist ein Feld."""
    label = statement.label.upper()
    position = (statement.operation == "EQU" and statement.operands.strip() == "*") or (
        statement.operation == "DS"
        and bool(_ZERO_DUPLICATION.match(statement.operands.strip().upper()))
    )
    if position and unit.kind == "asm_section" and _code_follows(statements, index, dialect):
        if f"{unit.qname}.{label}" not in seen:
            current_routine[unit.qname] = _new_routine(result, unit, label, statement, seen)
        return
    _add_field(result, unit, unit.qname, unit.name, statement, dialect, seen)


def _code_follows(statements: list[Statement], index: int, dialect: Dialect) -> bool:
    for following in statements[index + 1 :]:
        operation = following.operation
        if operation in ("EQU", *dialect.storage) and following.label:
            if following.operation == "EQU" and following.operands.strip() == "*":
                continue
            if following.operation == "DS" and _ZERO_DUPLICATION.match(
                following.operands.strip().upper()
            ):
                continue
            return False
        if operation in dialect.directives or operation in dialect.conditional_assembly:
            if (
                operation in dialect.sections
                or operation in dialect.data_sections
                or operation == "END"
            ):
                return False
            if operation in dialect.storage:
                return False
            continue
        return operation not in dialect.data_macros
    return False


def _add_field(
    result: Structure,
    unit: Unit | None,
    parent_qname: str,
    parent_name: str,
    statement: Statement,
    dialect: Dialect,
    seen: set[str],
) -> None:
    label = statement.label.upper()
    qname = f"{parent_qname}.{label}"
    if qname in seen:
        return
    meta: dict = {"definition": statement.operation}
    operands = statement.operands.strip()
    if statement.operation == "EQU":
        if _REGISTER_EQUATE.match(label) and label in result.registers:
            return
        meta["value"] = operands[:60]
    elif statement.operation in dialect.storage:
        meta.update(_storage_meta(operands, statement.operation))
    else:
        meta["macro"] = statement.operation
        keywords = _keywords(operands)
        link = next((keywords[k] for k in dialect.dataset_keywords if k in keywords), None)
        if link:
            meta["ddname"] = link
    if unit is not None and unit.kind == "asm_dsect":
        _place_offset(unit, statement, meta)
    meta.pop("_align", None)
    seen.add(qname)
    result.fields.append(Field(label, qname, parent_qname, parent_name, statement, meta))


def _place_offset(unit: Unit, statement: Statement, meta: dict) -> None:
    """Lage im Dummy-Abschnitt, solange ``ORG`` oder ein unbekannter Typ sie nicht unbestimmbar macht."""
    if unit.offset is None:
        return
    if statement.operation == "EQU":
        if statement.operands.strip() == "*":
            meta["offset"] = unit.offset
        return
    align = meta.pop("_align", None)
    length = meta.get("length")
    if align:
        unit.offset = -(-unit.offset // align) * align
    meta["offset"] = unit.offset
    unit.offset = unit.offset + length if isinstance(length, int) else None


def _storage_meta(operands: str, operation: str) -> dict:
    items = split_operands(operands)
    meta: dict = {"type": operands[:40]}
    total = 0
    align = None
    for position, item in enumerate(items):
        match = _CONSTANT.match(item.strip().upper()) if item.strip() else None
        if match is None:
            total = None
            break
        dup_text = match["dup"]
        dup = int(dup_text) if dup_text and dup_text.isdigit() else (1 if not dup_text else None)
        kind = match["type"]
        explicit = int(match["len"]) if match["len"] else None
        if match["mod"] == "D" and kind in "FAV":
            implicit = 8
        else:
            implicit = _IMPLICIT_LENGTH.get(kind)
        length = explicit or implicit or _nominal_length(kind, match["value"]) or None
        if position == 0 and explicit is None and kind in _ALIGNED:
            align = length
        if position == 0 and operation == "DC" and match["value"] is not None:
            meta["value"] = match["value"][:60]
        if position == 0 and kind == "V" and match["addr"]:
            meta["vcon"] = match["addr"].strip().upper()
        if dup is None or length is None or total is None:
            total = None
            continue
        total += dup * length
    if total is not None:
        meta["length"] = total
    if align:
        meta["_align"] = align
    return meta


def _nominal_length(kind: str, value: str | None) -> int | None:
    if value is None:
        return 1 if kind in "CXBPZ" else None
    if kind == "C":
        return len(value.replace("''", "'").replace("&&", "&"))
    if kind == "X":
        return -(-len(value.replace(",", "")) // 2)
    if kind == "P":
        digits = sum(ch.isdigit() for ch in value)
        return -(-(digits + 1) // 2)
    if kind == "Z":
        return sum(ch.isdigit() for ch in value)
    if kind == "B":
        return -(-len(value) // 8)
    return None


def _equate(result: Structure, statement: Statement, label: str) -> None:
    value = statement.operands.strip()
    if label and value.isdigit() and 0 <= int(value) <= 15:
        result.registers[label] = int(value)


def _address_constant(result: Structure, statement: Statement, label: str) -> None:
    match = re.match(
        r"^(?:\d*)([VA])\(([A-Z@#$_][A-Z0-9@#$_]*)\)$", statement.operands.strip().upper()
    )
    if label and match:
        result.address_constants[label] = f"{match[1]}:{match[2]}"


def _keywords(operands: str) -> dict[str, str]:
    result = {}
    for item in split_operands(operands):
        key, sep, value = item.partition("=")
        if sep:
            result[key.strip().upper()] = value.strip().strip("'").upper()[:60]
    return result


def keywords(operands: str) -> dict[str, str]:
    return _keywords(operands)


def limited(values) -> list[str]:
    return sorted(values)[:_MAX_LIST]
