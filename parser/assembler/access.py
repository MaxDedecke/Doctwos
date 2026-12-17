"""Datenzugriffe einer Assembler-Datei (Stufe 3): welcher Befehl welches Feld liest oder schreibt.

Jeder Befehl mit Speicheroperanden wird mit der Tabelle ``storage_access`` des Dialekts gelesen (``MVC`` schreibt
den ersten und liest den zweiten Operanden, ``CLC`` vergleicht beide, ``LA`` nimmt nur die Adresse). Ein symbolischer
Operand (``KDSALDO``, ``KDSALDO+2``, ``KDSALDO(4)``, ``REC.KDSALDO``) wird so aufgelöst, wie der Assembler es tut:

- ``USING``/``DROP`` gelten in Textfolge der Datei, nicht nach Routinen; ein neues ``USING`` auf dasselbe Register
  ersetzt das alte, ``LABEL USING`` qualifiziert Felder als ``LABEL.FELD``, ``USING X,FELD`` ist abhängig.
- Ein Feld dieser Datei wird direkt verknüpft; gibt es den Namen mehrmals, entscheidet das aktive ``USING``
  (der Dummy-Abschnitt, auf den es zeigt). Bleibt es mehrdeutig, wird nicht geraten.
- Ein Feld aus einem ``COPY``-Member oder dem Satzaufbau eines Makros (``IECSDSL1``, ``DCBD``; ``structure.py``) bleibt
  hier offen und trägt die Member und Makros der Datei (``copy_members``, ``macro_members``) und die Ziele der aktiven
  ``USING`` (``using_targets``); der Auflöser nach dem Sync verknüpft es nur, wenn genau ein Feld dieses Namens in diesen
  Dateien steht (``parser/tasks/edge_resolver.py``).
- Explizite Adressen (``0(R1)``, ``12(R13)``) nennen kein Feld; sie werden nur an der Routine gezählt
  (``meta.explicit_addresses``), damit die Lücke sichtbar bleibt.

Kanten nach dem Parser-Vertrag (E-15): ``READS``/``WRITES`` (und ``USES`` für reine Adressen) mit ``operation``
(dem Befehl), ``operand_role`` und ``statement_line``: Lese- und Schreibkante derselben Anweisung tragen dieselbe
Zeile, so findet die Datenherkunft die Quelle eines ``MVC`` ohne Zeilennähe-Heuristik.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from core.model import ParsedEdge

from .dialects import Dialect
from .statements import Statement, split_operands
from .structure import SYMBOL, Field, Routine, Structure, _is_macro_call

_OPERAND = re.compile(
    r"^(?:(?P<qualifier>[A-Z@#$_][A-Z0-9@#$_]*)\.)?(?P<symbol>[A-Z@#$_][A-Z0-9@#$_]*)"
    r"(?P<offset>[+-][^(]*)?(?P<base>\(.*\))?$"
)
# Selbstdefinierende Werte: ``EQU X'80'`` ist ein Bitwert, ``EQU DSCB+53`` dagegen eine Speicherstelle.
_SELF_DEFINING = re.compile(r"^(?:\(?\d[0-9+\-/() ]*|[XBC]'[^']*'(?:[+\-]\d+)?)$", re.IGNORECASE)
_EXPLICIT = re.compile(r"^[0-9][0-9A-Z+*-]*\(.*\)$|^\(.*\)$")
_CONVENTIONAL_REGISTER = re.compile(r"^R(1[0-5]|[0-9])$")
_ROLES = {
    "R": (("READS", "source"),),
    "W": (("WRITES", "target"),),
    "RW": (("READS", "target"), ("WRITES", "target")),
    "C": (("READS", "condition"),),
    "A": (("USES", "address"),),
}
_MAX_HINTS = 20
_MAX_MACROS = 60
_MAX_LINES = 10


@dataclass(frozen=True)
class _Using:
    target: str  # Symbol im ersten Operanden (Dummy-Abschnitt, Feld oder Abschnitt)
    unit: str | None  # Abschnitt oder Dummy-Abschnitt dieser Datei, auf den es zeigt
    base: str  # Register (``R5``) oder Feld eines abhängigen USING
    label: str  # ``LABEL USING``; leer bei gewöhnlichem USING


class AccessBuilder:
    def __init__(
        self,
        structure: Structure,
        dialect: Dialect,
        statements: list[Statement],
        root_qname: str,
    ):
        self.structure = structure
        self.dialect = dialect
        self.statements = statements
        self.root_qname = root_qname
        self.edges: list[ParsedEdge] = []
        self.fields: dict[str, list[Field]] = {}
        for item in structure.fields:
            if item.meta.get("definition") == "EQU" and _SELF_DEFINING.match(
                str(item.meta.get("value", ""))
            ):
                continue  # Gleichsetzung mit einem Wert (``X'80'``, ``12``), keine Speicherstelle
            self.fields.setdefault(item.name, []).append(item)
        self.units = {u.name: u for u in structure.units if u.kind in ("asm_section", "asm_dsect")}
        self.code_names = (
            {r.name for r in structure.routines}
            | {u.name for u in structure.units}
            | structure.entries
            | structure.externals
        )
        self.copy_members = sorted(
            {
                s.operands.strip().strip("'").upper()
                for _, s in structure.unit_statements
                if s.operation == "COPY" and SYMBOL.match(s.operands.strip().strip("'"))
            }
        )[:_MAX_HINTS]
        # Makros, die die Datei aufruft: ihre Definition kann den Satzaufbau beschreiben (``IECSDSL1``, ``DCBD``).
        self.macro_members = sorted(
            {
                s.operation
                for s in statements
                if SYMBOL.match(s.operation) and _is_macro_call(s.operation, dialect)
            }
            - {"MACRO", "MEND"}
        )[:_MAX_MACROS]

    def build(self) -> list[ParsedEdge]:
        if not self.dialect.storage_access:
            return self.edges
        usings = self._using_timeline()
        for routine in self.structure.routines:
            for statement in routine.statements:
                spec = self.dialect.storage_access.get(statement.operation)
                if spec is not None:
                    self._statement(routine, statement, spec, usings.get(statement.start_line, ()))
        return self.edges

    # --- USING/DROP in Textfolge ----------------------------------------------------------------------------
    def _using_timeline(self) -> dict[int, tuple[_Using, ...]]:
        active: list[_Using] = []
        snapshot: dict[int, tuple[_Using, ...]] = {}
        section = None
        depth = 0
        for statement in self.statements:
            operation = statement.operation
            if operation == "MACRO":
                depth += 1
                continue
            if depth:
                depth -= operation == "MEND"
                continue
            if operation == "END":
                break
            if operation in self.dialect.sections and statement.label:
                section = statement.label.upper()
            if operation == "USING":
                active = self._using(statement, active, section)
            elif operation == "DROP":
                active = self._drop(statement, active)
            elif self.dialect.storage_access.get(operation) is not None:
                snapshot[statement.start_line] = tuple(active)
        return snapshot

    def _using(
        self, statement: Statement, active: list[_Using], section: str | None
    ) -> list[_Using]:
        operands = [item.strip().upper() for item in split_operands(statement.operands)]
        if len(operands) < 2:
            return active
        first = operands[0]
        if first.startswith("("):  # Bereichsform USING (BEGIN,END),R5
            first = split_operands(first[1:-1])[0].strip()
        match = _OPERAND.match(first)
        target = section if first == "*" else match["symbol"] if match else None
        if not target:
            return active
        label = statement.label.upper() if SYMBOL.match(statement.label or "") else ""
        unit = self._unit_of(target)
        result = list(active)
        for base in operands[1:]:
            key = self._register_name(base) or base
            if not label:
                result = [u for u in result if u.label or u.base != key]
            result.append(_Using(target, unit, key, label))
        return result

    def _drop(self, statement: Statement, active: list[_Using]) -> list[_Using]:
        operands = [
            item.strip().upper() for item in split_operands(statement.operands) if item.strip()
        ]
        if not operands:
            return []
        dropped = {self._register_name(item) or item for item in operands}
        return [u for u in active if u.base not in dropped and u.label not in dropped]

    def _unit_of(self, symbol: str) -> str | None:
        if symbol in self.units:
            return symbol
        candidates = {
            f.parent_name for f in self.fields.get(symbol, []) if f.parent_name in self.units
        }
        return next(iter(candidates)) if len(candidates) == 1 else None

    def _register_name(self, text: str) -> str | None:
        token = text.strip().upper()
        if token.isdigit():
            value = int(token)
        elif token in self.structure.registers:
            value = self.structure.registers[token]
        elif _CONVENTIONAL_REGISTER.match(token):
            value = int(token[1:])
        else:
            return None
        return f"R{value}" if 0 <= value <= 15 else None

    # --- Befehle --------------------------------------------------------------------------------------------
    def _statement(
        self,
        routine: Routine,
        statement: Statement,
        spec: tuple[str | None, ...],
        usings: tuple[_Using, ...],
    ) -> None:
        operands = split_operands(statement.operands)
        for position, access in enumerate(spec):
            if access is None or position >= len(operands):
                continue
            text = operands[position].strip().upper()
            if not text or text.startswith(("=", "*", "L'")):
                continue  # Literal oder Lagezähler: kein Feld
            if _EXPLICIT.match(text):
                self._explicit(routine, statement)
                continue
            match = _OPERAND.match(text)
            if match is None:
                continue
            symbol = match["symbol"]
            if symbol in self.code_names and symbol not in self.fields:
                continue  # Marke im Code (Sprungtabelle, Adresse einer Routine)
            if self._register_name(symbol) is not None and symbol not in self.fields:
                continue
            for edge_type, role in _ROLES[access]:
                self._edge(routine, statement, edge_type, role, symbol, match["qualifier"], usings)

    def _edge(
        self,
        routine: Routine,
        statement: Statement,
        edge_type: str,
        role: str,
        symbol: str,
        qualifier: str | None,
        usings: tuple[_Using, ...],
    ) -> None:
        meta: dict = {
            "language": "assembler",
            "dialect": self.dialect.name,
            "instruction": statement.operation,
            "operation": statement.operation,
            "operand_role": role,
            "statement_line": statement.start_line,
        }
        if qualifier:
            meta["qualifier"] = qualifier
        target, ambiguous = self._local_field(symbol, qualifier, usings)
        resolution = "unresolved"
        if target is not None:
            meta["target_qualified_name"] = target.qname
            resolution = "resolved"
            via = next((u for u in usings if u.unit == target.parent_name), None)
            if via is not None:
                meta["using"] = {"target": via.target, "base": via.base}
        elif ambiguous:
            meta["ambiguous"] = True
        else:
            hints = sorted(
                {u.target for u in usings if u.unit is None}
                | ({u.target for u in usings if u.label == qualifier} if qualifier else set())
            )
            if hints:
                meta["using_targets"] = hints[:_MAX_HINTS]
            if self.copy_members:
                meta["copy_members"] = self.copy_members
            if self.macro_members:
                meta["macro_members"] = self.macro_members
        self.edges.append(
            ParsedEdge(
                type=edge_type,
                src_name=routine.qname,
                dst_name=symbol,
                resolution=resolution,  # type: ignore[arg-type]
                src_start_line=statement.start_line,
                src_end_line=statement.end_line,
                meta=meta,
            )
        )

    def _local_field(
        self, symbol: str, qualifier: str | None, usings: tuple[_Using, ...]
    ) -> tuple[Field | None, bool]:
        candidates = self.fields.get(symbol, [])
        if qualifier:
            units = {u.unit for u in usings if u.label == qualifier}
            candidates = [f for f in candidates if f.parent_name in units]
        if len(candidates) == 1:
            return candidates[0], False
        if len(candidates) > 1:
            units = {u.unit for u in usings}
            narrowed = [f for f in candidates if f.parent_name in units]
            if len(narrowed) == 1:
                return narrowed[0], False
            return None, True
        return None, False

    def _explicit(self, routine: Routine, statement: Statement) -> None:
        entry = routine.meta.setdefault("explicit_addresses", {"count": 0, "lines": []})
        entry["count"] += 1
        if len(entry["lines"]) < _MAX_LINES and statement.start_line not in entry["lines"]:
            entry["lines"].append(statement.start_line)
