"""Kontrollfluss und Einbindungen einer Assembler-Datei als Kanten nach dem Parser-Vertrag (E-15).

- ``GOTO``: Sprung auf eine Marke. Sprünge über ein Register (``B 0(R15)``) sind ``dynamic``.
- ``PERFORM``: Unterprogrammaufruf mit Rückkehr (``BAL``/``BAS``/``BRAS``) auf eine Marke derselben Datei.
- ``CALL``: Aufruf eines anderen Programms, global über den Namen aufgelöst: ``BALR``/``BASR`` auf ein Register,
  das zuvor eine V-Konstante geladen hat (``L R15,=V(PROG)``), die Makros ``CALL``/``LINK``/``XCTL``/``LOAD``/
  ``ATTACH`` sowie ``EXEC CICS LINK/XCTL PROGRAM(...)``. Ohne belegbares Ziel ``dynamic``.
- ``COPY`` und ``USES_MACRO``: Einbindung eines Members bzw. Makroaufruf, global über den Namen aufgelöst.
- BS2000: ``BIND SYMBOL=`` lädt und bindet ein Programm (``CALL``, Art ``bind``); ``@PASS NAME=`` ruft eine Prozedur
  derselben Datei (``PERFORM``), ``EXTNAME=`` eine externe, ``ADDR=`` die Adresse, die ein ``BIND SYMBLAD=``
  hinterlegt hat. ``ZCALL KDCS,KCPAA`` ist ein openUTM-Aufruf: Operation, Modifikation, Folge-TAC und Format stehen
  aus den ``MVC KCOP,…``-Befehlen davor in derselben Routine als Metadaten am ``CALL``; ein Folge-TAC wird zusätzlich
  ``STARTS_TAC`` (Bedeutung der Felder: ``parser/utm/kdcs_ops.py``).

Rücksprünge (``BR R14``, ``RETURN``) stehen als ``meta.exits`` an der Routine, das Weiterlaufen in die nächste
Marke als ``meta.falls_through``. Registerinhalte werden nur innerhalb einer Routine und nur für geladene
Adresskonstanten verfolgt; an jeder Marke beginnt die Verfolgung neu.
"""

from __future__ import annotations

import re

from core.model import ParsedEdge
from utm.kdcs_ops import (
    KDCS_ENTRY,
    TRACKED_FIELDS,
    area_direction,
    operation_name,
    resource_fields,
)

from .dialects import Dialect
from .statements import Statement, split_operands
from .structure import SYMBOL, Routine, Structure, keywords

_TARGET = re.compile(r"^(?P<symbol>[A-Z@#$_][A-Z0-9@#$_]*)(?P<offset>[+-]\d+)?(?P<index>\(.*\))?$")
_LITERAL_ADDRESS = re.compile(r"^=(?:\d*)([VA])\(([A-Z@#$_][A-Z0-9@#$_]*)\)$")
_CICS_PROGRAM = re.compile(
    r"\bEXEC\s+CICS\s+(LINK|XCTL)\b.*?\bPROGRAM\s*\(\s*(?:'([^']+)'|([A-Z0-9@#$_-]+))\s*\)",
    re.IGNORECASE,
)
_ARGUMENT_REGISTERS = (0, 1, 15)
_CONVENTIONAL_REGISTER = re.compile(r"^R(1[0-5]|[0-9])$")
_FIELD_BASE = re.compile(r"^([A-Z@#$_][A-Z0-9@#$_]*)")
_CHARACTER_LITERAL = re.compile(r"^=\d*C(?:L\d+)?'(.*)'$")
_MAX_LINES = 10


class FlowBuilder:
    def __init__(self, structure: Structure, dialect: Dialect, root_qname: str):
        self.structure = structure
        self.dialect = dialect
        self.root_qname = root_qname
        self.routines = {r.name: r for r in structure.routines}
        self.edges: list[ParsedEdge] = []
        self._macro_edges: dict[tuple[str, str], ParsedEdge] = {}
        # Feld -> Programm, dessen Adresse ``BIND SYMBLAD=`` dort ablegt (für ``@PASS ADDR=``).
        self._loaded: dict[str, str] = {}
        # Zeichenkonstanten der Datei (``FOLGE DC CL8'TAC'``) für Werte, die per ``MVC`` in KCRN landen.
        self._constants = {
            f.name: f.meta["value"]
            for f in structure.fields
            if f.meta.get("definition") == "DC"
            and "value" in f.meta
            and str(f.meta.get("type", "")).upper().startswith("C")
        }
        self._utm: dict[str, tuple[str, bool]] = {}
        self._utm_operations = self._operations_in_file() if dialect.utm_call else []
        # Marke der Modultabelle -> (Modulname, Zeile der Tabelle), für die Weitergabe an Folgemodule.
        self._modules = self._module_table()
        self._selects = frozenset(
            operation
            for transfer in dialect.module_transfers.values()
            for operation in transfer.selects
        )

    def build(self) -> list[ParsedEdge]:
        for routine in self.structure.routines:
            self._routine(routine)
        self._fall_through()
        for unit, statement in self.structure.unit_statements:
            source = unit.qname if unit is not None else self.root_qname
            if statement.operation == "COPY":
                self._copy(source, statement)
            else:
                field = next((f for f in self.structure.fields if f.statement is statement), None)
                self._macro(field.qname if field else source, statement)
        for unit, statement in self.structure.macro_calls:
            self._macro(unit.qname, statement)
        return self.edges

    # --- Routinen -------------------------------------------------------------------------------------------
    def _routine(self, routine: Routine) -> None:
        registers: dict[int, str] = {}
        routine.meta["ends"] = False
        self._utm = {}
        for statement in routine.statements:
            operation = statement.operation
            operands = split_operands(statement.operands)
            ends = False
            if operation == "MVC" and self.dialect.utm_call:
                self._utm_move(operands)
            if operation in self._selects and len(operands) >= 2:
                label = operands[1].strip().upper()
                if label in self._modules:
                    self._module_edge(routine, statement, label, "xctl")
            if self.dialect.is_instruction(operation):
                ends = self._instruction(routine, statement, operation, operands, registers)
            elif operation == "EXEC":
                ends = self._exec(routine, statement)
            else:
                ends = self._macro_instruction(routine, statement, operation, operands, registers)
            routine.meta["ends"] = ends

    def _instruction(
        self,
        routine: Routine,
        statement: Statement,
        operation: str,
        operands: list[str],
        registers: dict,
    ) -> bool:
        dialect = self.dialect
        if operation in dialect.no_branch:
            return False
        if operation in dialect.branch_first:
            return self._branch(routine, statement, operands[0] if operands else "", operation)
        if operation in dialect.branch_mask:
            mask = _number(operands[0]) if operands else None
            if mask == 0 or len(operands) < 2:
                return False
            return self._branch(
                routine,
                statement,
                operands[1],
                operation,
                unconditional=mask == 15,
                condition=f"{operation} {mask}",
            )
        if operation in dialect.branch_count and len(operands) >= 2:
            self._branch(routine, statement, operands[1], operation, unconditional=False)
            return False
        if operation in dialect.branch_index and len(operands) >= 3:
            self._branch(routine, statement, operands[2], operation, unconditional=False)
            return False
        if dialect.compare_branch.match(operation) and operands:
            self._branch(routine, statement, operands[-1], operation, unconditional=False)
            return False
        if operation in dialect.branch_register or operation in dialect.branch_register_mask:
            return self._register_branch(routine, statement, operation, operands)
        if operation in dialect.link_label and len(operands) >= 2:
            self._link_label(routine, statement, operands[1], registers)
            self._clobber(registers, operands[0])
            return False
        if operation in dialect.link_register and len(operands) >= 2:
            target = self._register(operands[1])
            if target != 0:
                self._call_register(
                    routine, statement, target, operands[1], registers, "branch_and_link"
                )
                self._clobber(registers, operands[0])
            return False
        self._track(registers, operation, operands)
        return False

    def _branch(
        self,
        routine: Routine,
        statement: Statement,
        operand: str,
        operation: str,
        *,
        unconditional: bool | None = None,
        condition: str | None = None,
    ) -> bool:
        if unconditional is None:
            unconditional = operation in self.dialect.unconditional
        target = operand.strip().upper()
        meta = {"instruction": operation}
        if not unconditional:
            meta["condition"] = condition or operation
        if target.startswith("*"):
            return unconditional  # relativer Sprung innerhalb derselben Routine
        match = _TARGET.match(target)
        if match is None or (match["index"] and match["symbol"] not in self.routines):
            self._edge("GOTO", routine.qname, target, "dynamic", statement, meta)
            return unconditional
        symbol = match["symbol"]
        if match["index"]:
            meta["indexed"] = True
        if match["offset"]:
            meta["offset"] = int(match["offset"])
        destination = self.routines.get(symbol)
        if destination is None:
            self._edge("GOTO", routine.qname, symbol, "unresolved", statement, meta)
        else:
            meta["target_qualified_name"] = destination.qname
            self._edge("GOTO", routine.qname, symbol, "resolved", statement, meta)
        return unconditional

    def _register_branch(
        self, routine: Routine, statement: Statement, operation: str, operands: list[str]
    ) -> bool:
        if operation in self.dialect.branch_register_mask:
            if len(operands) < 2:
                return False
            mask = _number(operands[0])
            if mask == 0:
                return False
            unconditional = mask == 15
            register_text = operands[1]
        else:
            unconditional = operation == "BR"
            register_text = operands[0] if operands else ""
        register = self._register(register_text)
        if register == 0:
            return False
        if register == self.dialect.return_register:
            exit_entry = {"statement": _statement_text(statement), "line": statement.start_line}
            if not unconditional:
                exit_entry["condition"] = operation
            routine.meta.setdefault("exits", []).append(exit_entry)
            return unconditional
        meta = {"instruction": operation, "target_register": register_text.strip().upper()}
        if not unconditional:
            meta["condition"] = operation
        self._edge("GOTO", routine.qname, register_text.strip().upper(), "dynamic", statement, meta)
        return unconditional

    def _link_label(
        self, routine: Routine, statement: Statement, operand: str, registers: dict
    ) -> None:
        target = operand.strip().upper()
        match = _TARGET.match(target)
        meta = {"instruction": statement.operation, "invocation_kind": "branch_and_link"}
        if match is None or match["index"] and match["symbol"] not in self.routines:
            base = re.search(r"\(\s*(?:[^,()]*,)?\s*([^,()]+)\s*\)$", target)
            register = self._register(base[1]) if base else None
            self._call_register(routine, statement, register, target, registers, "branch_and_link")
            return
        symbol = match["symbol"]
        destination = self.routines.get(symbol)
        if destination is not None:
            destination.meta["subroutine"] = True
            meta["target_qualified_name"] = destination.qname
            self._edge("PERFORM", routine.qname, symbol, "resolved", statement, meta)
        elif symbol in self.structure.externals:
            self._edge("CALL", routine.qname, symbol, "unresolved", statement, meta)
        else:
            self._edge("PERFORM", routine.qname, symbol, "unresolved", statement, meta)

    def _call_register(
        self,
        routine: Routine,
        statement: Statement,
        register: int | None,
        text: str,
        registers: dict,
        kind: str,
    ) -> None:
        meta = {"instruction": statement.operation, "invocation_kind": kind}
        target = registers.get(register) if register is not None else None
        if target:
            meta["via"] = "address_constant"
            self._edge("CALL", routine.qname, target, "unresolved", statement, meta)
        else:
            meta["target_register"] = text.strip().upper()
            self._edge("CALL", routine.qname, text.strip().upper(), "dynamic", statement, meta)
        for number in _ARGUMENT_REGISTERS:
            registers.pop(number, None)

    def _macro_instruction(
        self,
        routine: Routine,
        statement: Statement,
        operation: str,
        operands: list[str],
        registers: dict,
    ) -> bool:
        dialect = self.dialect
        if operation.startswith("&"):
            return False
        self._macro(routine.qname, statement)
        transfer = dialect.module_transfers.get(operation)
        if transfer is not None and operands and operands[0].strip().upper() == transfer.function:
            values = keywords(statement.operands)
            kind = (
                "link"
                if values.get(transfer.mode_keyword, "").upper() in transfer.returns
                else "xctl"
            )
            for key in transfer.keywords:
                label = values.get(key, "").strip().upper()
                if label in self._modules:
                    self._module_edge(routine, statement, label, kind)
            # Mit Register (``MODID=(R2)``) gilt die zuvor geladene Marke; die Kante steht dort.
            ends = kind == "xctl"
        elif operation in dialect.call_keyword:
            values = keywords(statement.operands)
            kind, key = dialect.call_keyword[operation]
            meta = {"instruction": operation, "invocation_kind": kind}
            target = values.get(key, "")
            if target and SYMBOL.match(target):
                self._edge("CALL", routine.qname, target, "unresolved", statement, meta)
                address = values.get(dialect.load_address_keyword.get(operation, ""), "")
                if address and SYMBOL.match(address):
                    self._loaded[address] = target
            elif target or any(k in values for k in dialect.dynamic_call_keywords):
                self._edge(
                    "CALL",
                    routine.qname,
                    statement.operands[:60].upper(),
                    "dynamic",
                    statement,
                    meta,
                )
            ends = kind == "xctl"
        elif operation == dialect.procedure_call:
            self._procedure_call(routine, statement)
            ends = False
        elif operation == dialect.utm_call and operands:
            ends = self._utm_call(routine, statement, operands, registers)
        elif operation in dialect.call_positional and operands:
            meta = {"instruction": operation, "invocation_kind": dialect.call_positional[operation]}
            first = operands[0].strip().upper()
            if SYMBOL.match(first):
                self._edge("CALL", routine.qname, first, "unresolved", statement, meta)
            else:
                register = self._register(first.strip("()"))
                self._call_register(
                    routine, statement, register, first, registers, meta["invocation_kind"]
                )
            ends = False
        else:
            ends = operation in dialect.returns
        if ends:
            routine.meta.setdefault("exits", []).append(
                {"statement": _statement_text(statement), "line": statement.start_line}
            )
        return ends

    def _procedure_call(self, routine: Routine, statement: Statement) -> None:
        """``@PASS NAME=`` (Prozedur derselben Datei), ``EXTNAME=`` (extern) oder ``ADDR=`` (Adressfeld)."""
        values = keywords(statement.operands)
        meta = {"instruction": statement.operation, "invocation_kind": "procedure_call"}
        name, external, address = values.get("NAME"), values.get("EXTNAME"), values.get("ADDR")
        if name and SYMBOL.match(name):
            destination = self.routines.get(name)
            if destination is not None:
                destination.meta["subroutine"] = True
                meta["target_qualified_name"] = destination.qname
            self._edge(
                "PERFORM",
                routine.qname,
                name,
                "resolved" if destination else "unresolved",
                statement,
                meta,
            )
        elif external and SYMBOL.match(external):
            self._edge("CALL", routine.qname, external, "unresolved", statement, meta)
        elif address and address in self._loaded:
            meta["via"] = "load_address"
            meta["address_field"] = address
            self._edge("CALL", routine.qname, self._loaded[address], "unresolved", statement, meta)
        elif name or external or address:
            target = (name or external or address or "").strip()
            self._edge("CALL", routine.qname, target[:60], "dynamic", statement, meta)

    # --- openUTM --------------------------------------------------------------------------------------------
    def _utm_move(self, operands: list[str]) -> None:
        if len(operands) < 2:
            return
        base = _FIELD_BASE.match(operands[0].strip().upper())
        if base is None or base[1] not in TRACKED_FIELDS:
            return
        source = operands[1].strip()
        literal = _CHARACTER_LITERAL.match(source.upper())
        symbol = source.upper()
        if literal:
            self._utm[base[1]] = (literal[1].replace("''", "'").strip(), False)
        elif base[1] == "KCOP" and operation_name(symbol):
            self._utm[base[1]] = (symbol, False)  # Name aus KCOPA (``MVC KCOP,INIT``)
        elif symbol in self._constants:
            self._utm[base[1]] = (self._constants[symbol].strip(), False)
        elif SYMBOL.match(symbol):
            self._utm[base[1]] = (symbol, True)

    def _utm_call(
        self, routine: Routine, statement: Statement, operands: list[str], registers: dict
    ) -> bool:
        first = operands[0].strip().upper()
        for number in (*_ARGUMENT_REGISTERS, 14):
            registers.pop(number, None)
        if first != KDCS_ENTRY:
            meta = {"instruction": statement.operation, "invocation_kind": "utm_subroutine"}
            if SYMBOL.match(first):
                self._edge("CALL", routine.qname, first, "unresolved", statement, meta)
            else:
                meta["target_register"] = first
                self._edge("CALL", routine.qname, first, "dynamic", statement, meta)
            return False
        op_value = self._utm.get("KCOP")
        operation = operation_name(op_value[0]) if op_value and not op_value[1] else None
        modifier_value = self._utm.get("KCOM")
        modifier = (
            modifier_value[0].upper() if modifier_value and not modifier_value[1] else None
        ) or None
        resources = []
        for kind, field_name in resource_fields(operation, modifier):
            value = self._utm.get(field_name)
            if value and value[0]:
                resources.append({"kind": kind, "name": value[0], "dynamic": value[1]})
        meta = {
            "instruction": statement.operation,
            "invocation_kind": "utm_kdcs",
            "utm_operation": operation,
            "utm_modifier": modifier,
            "operation_basis": "move_in_routine" if operation else "not_in_routine",
            "utm_resources": resources or None,
            "parameter_area": operands[1].strip().upper() if len(operands) > 1 else None,
            "message_area": operands[2].strip().upper() if len(operands) > 2 else None,
            "area_direction": area_direction(operation) if len(operands) > 2 else None,
        }
        if operation is None and self._utm_operations:
            meta["operation_candidates"] = self._utm_operations
        self._edge(
            "CALL",
            routine.qname,
            KDCS_ENTRY,
            "unresolved",
            statement,
            {k: v for k, v in meta.items() if v is not None},
        )
        for resource in resources:
            if resource["kind"] == "TAC":
                self._edge(
                    "STARTS_TAC",
                    routine.qname,
                    resource["name"],
                    "dynamic" if resource["dynamic"] else "unresolved",
                    statement,
                    {
                        "instruction": statement.operation,
                        "operation": operation,
                        "modifier": modifier,
                    },
                )
        return (
            operation == "PEND"
        )  # beendet den Verarbeitungsschritt; der Aufrufer trägt den Ausgang ein

    def _operations_in_file(self) -> list[str]:
        found: set[str] = set()
        for routine in self.structure.routines:
            for statement in routine.statements:
                if statement.operation != "MVC":
                    continue
                operands = split_operands(statement.operands)
                base = _FIELD_BASE.match(operands[0].strip().upper()) if operands else None
                if len(operands) < 2 or base is None or base[1] != "KCOP":
                    continue
                source = operands[1].strip().upper()
                literal = _CHARACTER_LITERAL.match(source)
                name = operation_name(literal[1] if literal else source)
                if name:
                    found.add(name)
        return sorted(found)

    def _exec(self, routine: Routine, statement: Statement) -> bool:
        match = _CICS_PROGRAM.search(statement.text)
        if match is None:
            return False
        operation = match[1].upper()
        meta = {"instruction": "EXEC CICS", "invocation_kind": f"cics_{operation.lower()}"}
        if match[2]:
            self._edge(
                "CALL", routine.qname, match[2].strip().upper(), "unresolved", statement, meta
            )
        else:
            self._edge("CALL", routine.qname, match[3].upper(), "dynamic", statement, meta)
        if operation == "XCTL":
            routine.meta.setdefault("exits", []).append(
                {"statement": _statement_text(statement), "line": statement.start_line}
            )
            return True
        return False

    # --- Modultabelle ---------------------------------------------------------------------------------------
    def _module_table(self) -> dict[str, tuple[str, int]]:
        if not self.dialect.module_tables:
            return {}
        statements = [s for r in self.structure.routines for s in r.statements] + [
            s for _unit, s in self.structure.unit_statements
        ]
        csect = next((u.name.upper() for u in self.structure.units if u.kind == "asm_section"), "")
        found: dict[str, tuple[str, int]] = {}
        for statement in statements:
            table = self.dialect.module_tables.get(statement.operation)
            if table is None:
                continue
            values = keywords(statement.operands)
            # ``keywords`` kürzt lange Werte; die Liste wird ungekürzt aus den Operanden gelesen.
            listed = next(
                (
                    item.strip()[len(table.keyword) + 1 :]
                    for item in split_operands(statement.operands)
                    if item.strip().upper().startswith(f"{table.keyword}=")
                ),
                "",
            )
            if not (listed.startswith("(") and listed.endswith(")")):
                continue
            items = [item.strip().upper() for item in split_operands(listed[1:-1])]
            svc = values.get(table.svc_keyword, "").strip() or table.svc_default
            base = csect[:3] if len(csect) == table.full_length else ""
            prefix = (
                base
                if base in {"IFG", "IGG"}
                else ("IFG" if svc in table.ifg_svcs else "IGG")
                if base == "IGC"
                else ""
            )
            for label, ident in zip(items[0::2], items[1::2]):
                if ident == table.switch_marker:
                    prefix = "IGG" if prefix else ""
                    continue
                if ident == table.skip_marker or not label or not SYMBOL.match(label):
                    continue
                if len(ident) == table.full_length and SYMBOL.match(ident):
                    name = ident
                elif len(ident) == table.short_length and prefix:
                    name = f"{prefix}{svc}{ident}"
                else:
                    continue  # Präfix nicht bestimmbar: kein Name raten
                if len(name) == table.full_length:
                    found[label] = (name, statement.start_line)
        return found

    def _module_edge(self, routine: Routine, statement: Statement, label: str, kind: str) -> None:
        module, line = self._modules[label]
        if any(u.kind == "asm_section" and u.name.upper() == module for u in self.structure.units):
            return  # das Modul lädt sich selbst (``IECRES LOAD,MODNM=…,BRANCH=NO`` zum Festhalten)
        meta = {
            "instruction": statement.operation,
            "invocation_kind": kind,
            "module_table": label,
            "table_line": line,
        }
        self._edge("CALL", routine.qname, module, "unresolved", statement, meta)

    # --- Register -------------------------------------------------------------------------------------------
    def _register(self, text: str) -> int | None:
        token = text.strip().upper()
        conventional = _CONVENTIONAL_REGISTER.match(token)
        if token.isdigit():
            value = int(token)
        elif token in self.structure.registers:
            value = self.structure.registers[token]
        elif conventional:
            value = int(
                conventional[1]
            )  # R0–R15 aus einem Makro (YREGS, ZSTRT), nicht in der Datei
        else:
            value = None
        return value if value is not None and 0 <= value <= 15 else None

    def _track(self, registers: dict, operation: str, operands: list[str]) -> None:
        if not operands:
            return
        register = self._register(operands[0])
        if register is None:
            return
        if operation in self.dialect.load_address and len(operands) >= 2:
            source = operands[1].strip().upper()
            literal = _LITERAL_ADDRESS.match(source)
            constant = self.structure.address_constants.get(source)
            if literal:
                kind, name = literal[1], literal[2]
            elif constant:
                kind, _, name = constant.partition(":")
            else:
                kind, name = "", ""
            if name and (kind == "V" or name in self.structure.externals):
                registers[register] = name
                return
        if operation == "LR" and len(operands) >= 2:
            source = self._register(operands[1])
            if source in registers:
                registers[register] = registers[source]
                return
        if not self.dialect.keeps_registers.match(operation):
            registers.pop(register, None)

    def _clobber(self, registers: dict, operand: str) -> None:
        register = self._register(operand)
        if register is not None:
            registers.pop(register, None)

    # --- Einbindungen ---------------------------------------------------------------------------------------
    def _copy(self, source: str, statement: Statement) -> None:
        member = statement.operands.strip().strip("'").upper()
        if SYMBOL.match(member):
            self._edge("COPY", source, member, "unresolved", statement, {"instruction": "COPY"})

    def _macro(self, source: str, statement: Statement) -> None:
        name = statement.operation
        if self.dialect.system_macro_category(name) in self.dialect.quiet_categories:
            return
        key = (source, name)
        existing = self._macro_edges.get(key)
        if existing is not None:
            existing.meta["count"] += 1
            if len(existing.meta["lines"]) < _MAX_LINES:
                existing.meta["lines"].append(statement.start_line)
            return
        local = next(
            (u for u in self.structure.units if u.kind == "asm_macro" and u.name == name), None
        )
        meta = {"instruction": name, "count": 1, "lines": [statement.start_line]}
        if local is not None:
            meta["target_qualified_name"] = local.qname
        edge = self._edge(
            "USES_MACRO", source, name, "resolved" if local else "unresolved", statement, meta
        )
        self._macro_edges[key] = edge

    # --- Abschluss ------------------------------------------------------------------------------------------
    def _fall_through(self) -> None:
        by_unit: dict[str, list[Routine]] = {}
        for routine in self.structure.routines:
            by_unit.setdefault(routine.unit.qname, []).append(routine)
        for routines in by_unit.values():
            ordered = sorted(routines, key=lambda r: r.start_line)
            for routine, following in zip(ordered, ordered[1:]):
                if not routine.meta.get("ends"):
                    routine.meta["falls_through"] = {"paragraph": following.qname, "certain": True}
        for routine in self.structure.routines:
            routine.meta.pop("ends", None)

    def _edge(
        self, kind: str, source: str, target: str, resolution: str, statement: Statement, meta: dict
    ) -> ParsedEdge:
        edge = ParsedEdge(
            type=kind,
            src_name=source,
            dst_name=target,
            resolution=resolution,  # type: ignore[arg-type]
            src_start_line=statement.start_line,
            src_end_line=statement.end_line,
            meta={"language": "assembler", "dialect": self.dialect.name, **meta},
        )
        self.edges.append(edge)
        return edge


def _number(text: str) -> int | None:
    token = text.strip()
    return int(token) if token.isdigit() else None


def _statement_text(statement: Statement) -> str:
    if statement.operation == "EXEC":
        return " ".join(statement.text.split())[:120]
    return f"{statement.operation} {statement.operands}".strip()[:120]
