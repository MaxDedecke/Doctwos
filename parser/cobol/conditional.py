"""Auswertung von COBOL-Compilerbedingungen (O-124): ``>>DEFINE``, ``>>IF``/``>>ELIF``/``>>ELSE``/``>>END-IF``,
``>>EVALUATE``/``>>WHEN``/``>>WHEN OTHER``/``>>END-EVALUATE`` (IBM Enterprise COBOL 6, GnuCOBOL, ISO 2002).

Werte kommen aus dem Buildprofil (``defines``) und aus ``>>DEFINE`` im Quelltext (``AS PARAMETER`` übernimmt den
Profilwert, ``OFF`` hebt auf). Ausdrücke: Zahlen, Literale, ``B'0'``/``B'1'``, Namen, ``+ - * /``, Vergleiche
(Zeichen und Wortformen), ``name IS [NOT] DEFINED`` und ``DEFINED(name)``, ``NOT``/``AND``/``OR``, Klammern.

Dreiwertig: Was sich nicht sicher entscheiden lässt (unbekannter Name, unbekannte Syntax), bleibt erhalten und trägt
seine Bedingung (``LogicalLine.condition``, an Kanten als ``meta.condition``). Nur sicher inaktive Zweige werden zu
Kommentaren; Zeilennummern bleiben unberührt.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

from .model import LogicalLine

_IF = re.compile(r"^>>\s*IF\s+(.+?)\s*$", re.I)
_ELIF = re.compile(r"^>>\s*(?:ELIF|ELSE-IF)\s+(.+?)\s*$", re.I)
_ELSE = re.compile(r"^>>\s*ELSE\s*$", re.I)
_END_IF = re.compile(r"^>>\s*END-IF\s*$", re.I)
_EVALUATE = re.compile(r"^>>\s*EVALUATE\s+(.+?)\s*$", re.I)
_WHEN_OTHER = re.compile(r"^>>\s*WHEN\s+OTHER\s*$", re.I)
_WHEN = re.compile(r"^>>\s*WHEN\s+(.+?)\s*$", re.I)
_END_EVALUATE = re.compile(r"^>>\s*END-EVALUATE\s*$", re.I)
_DEFINE = re.compile(
    r"^>>\s*DEFINE\s+(?:CONSTANT\s+)?([A-Z][A-Z0-9_-]*)\s*(?:AS\s+)?(.*?)\s*(?:OVERRIDE\s*)?$", re.I
)

_UNKNOWN = (
    object()
)  # Wert, der sich nicht sicher bestimmen lässt (z. B. >>DEFINE in unsicherem Zweig)


@dataclass
class _Frame:
    """Ein ``>>IF`` oder ``>>EVALUATE``: Zustand des aktuellen Zweigs und was vorher schon galt."""

    subject: str | None = (
        None  # Gegenstand eines >>EVALUATE (None bei >>IF, "TRUE" bei EVALUATE TRUE)
    )
    taken: bool = False  # ein früherer Zweig war sicher aktiv
    open_before: list[str] = field(default_factory=list)  # frühere Zweige mit unbekannter Bedingung
    active: bool | None = None
    label: str | None = None
    started: bool = False  # EVALUATE: erstes WHEN gesehen

    def enter(self, value: bool | None, expr: str | None) -> None:
        if self.taken:
            self.active, self.label = False, None
        elif value is False:
            self.active, self.label = False, None
        else:
            parts = [f"NOT ({previous})" for previous in self.open_before]
            if value is None and expr:
                parts.append(expr)
            self.active = True if not parts else None
            self.label = " AND ".join(parts) or None
        if value is True:
            self.taken = True  # spätere Zweige setzen voraus, dass dieser nicht galt
        elif value is None and expr and not self.taken:
            self.open_before.append(expr)
        self.started = True


def apply(lines: list[LogicalLine], defines: dict[str, str]) -> list[LogicalLine]:
    """Wertet die Direktiven aus; sicher inaktive Zeilen werden Kommentar, unsichere tragen ihre Bedingung."""
    external = {key.upper(): value for key, value in (defines or {}).items()}
    names: dict[str, object] = {key: _literal(value) for key, value in external.items()}
    stack: list[_Frame] = []
    for line in lines:
        directive = (line.directive or "").strip()
        if directive.startswith(">>") and _directive(directive, stack, names, external):
            continue
        state, condition = _state(stack)
        if state is False:
            line.is_comment = True
        elif condition:
            line.condition = condition
    return lines


def _directive(directive: str, stack: list[_Frame], names: dict, external: dict) -> bool:
    """Verarbeitet eine Bedingungs-Direktive; False, wenn es keine ist (z. B. >>SOURCE)."""
    if match := _IF.match(directive):
        frame = _Frame()
        frame.enter(_evaluate(match.group(1), names), match.group(1))
        stack.append(frame)
    elif (match := _ELIF.match(directive)) and stack:
        stack[-1].enter(_evaluate(match.group(1), names), match.group(1))
    elif _ELSE.match(directive) and stack:
        stack[-1].enter(True, None)
    elif _END_IF.match(directive) or _END_EVALUATE.match(directive):
        if stack:
            stack.pop()
    elif match := _EVALUATE.match(directive):
        frame = _Frame(subject=match.group(1).strip())
        frame.active = False  # bis zum ersten >>WHEN gilt nichts
        stack.append(frame)
    elif _WHEN_OTHER.match(directive) and stack:
        stack[-1].enter(True, None)
    elif (match := _WHEN.match(directive)) and stack:
        frame = stack[-1]
        expr = _when_condition(frame.subject or "TRUE", match.group(1))
        frame.enter(_evaluate(expr, names), expr)
    elif match := _DEFINE.match(directive):
        state, _ = _state(stack)
        if state is not False:
            _define(match.group(1).upper(), match.group(2).strip(), names, external, state is None)
    else:
        return False
    return True


def _define(name: str, spec: str, names: dict, external: dict, uncertain: bool) -> None:
    upper = spec.upper()
    if uncertain:
        names[name] = _UNKNOWN
    elif upper == "OFF":
        names.pop(name, None)
    elif upper == "PARAMETER":
        if name in external:
            names[name] = _literal(external[name])
        else:
            names.pop(name, None)
    elif spec:
        value = _evaluate_value(spec, names)
        names[name] = _UNKNOWN if value is None else value
    else:
        names[name] = True


def _when_condition(subject: str, value: str) -> str:
    if subject.upper() == "TRUE":
        return value
    if subject.upper() == "FALSE":
        return f"NOT ({value})"
    if " THRU " in f" {value.upper()} " or " THROUGH " in f" {value.upper()} ":
        low, high = re.split(r"\s+(?:THRU|THROUGH)\s+", value, maxsplit=1, flags=re.I)
        return f"({subject}) >= ({low}) AND ({subject}) <= ({high})"
    return f"({subject}) = ({value})"


def _state(stack: list[_Frame]) -> tuple[bool | None, str | None]:
    labels: list[str] = []
    for frame in stack:
        if frame.active is False:
            return False, None
        if frame.active is None and frame.label:
            labels.append(frame.label)
    return (None, " AND ".join(labels)) if labels else (True, None)


# ── Ausdrücke ────────────────────────────────────────────────────────────────

_TOKEN = re.compile(
    r"\s*(?:(B'[01]')|('(?:[^']|'')*'|\"(?:[^\"]|\"\")*\")|(\d+(?:\.\d+)?)|"
    r"([A-Z][A-Z0-9_-]*)|(<=|>=|<>|=|<|>|\(|\)|\+|-|\*|/))",
    re.I,
)


def _literal(text: str) -> object:
    if not str(text).strip():
        return True
    value = _evaluate_value(str(text), {})
    return text if value is None else value


def _evaluate(expr: str, names: dict) -> bool | None:
    value = _evaluate_value(expr, names)
    return _truth(value)


def _evaluate_value(expr: str, names: dict) -> object:
    tokens = _tokens(expr)
    if tokens is None:
        return None
    parser = _Parser(tokens, names)
    try:
        value = parser.boolean()
    except (_Syntax, InvalidOperation, ZeroDivisionError):
        return None
    return value if parser.done() else None


def _tokens(expr: str) -> list[tuple[str, str]] | None:
    tokens, position = [], 0
    text = expr.strip()
    while position < len(text):
        match = _TOKEN.match(text, position)
        if not match or match.end() == position:
            return None
        position = match.end()
        boolean, string, number, word, op = match.groups()
        if boolean:
            tokens.append(("bool", boolean[2]))
        elif string:
            tokens.append(("str", string[1:-1].replace(string[0] * 2, string[0])))
        elif number:
            tokens.append(("num", number))
        elif word:
            tokens.append(("word", word.upper()))
        else:
            tokens.append(("op", op))
    return tokens


class _Syntax(Exception):
    pass


def _truth(value: object) -> bool | None:
    if isinstance(value, bool):
        return value
    if isinstance(value, Decimal):
        return value != 0
    return None


def _and(left, right):
    left, right = _truth(left), _truth(right)
    if left is False or right is False:
        return False
    return True if left is True and right is True else None


def _or(left, right):
    left, right = _truth(left), _truth(right)
    if left is True or right is True:
        return True
    return False if left is False and right is False else None


class _Parser:
    _WORD_RELATIONS = {"EQUAL": "=", "GREATER": ">", "LESS": "<"}

    def __init__(self, tokens: list[tuple[str, str]], names: dict):
        self.tokens, self.names, self.index = tokens, names, 0

    def done(self) -> bool:
        return self.index == len(self.tokens)

    def peek(self, offset: int = 0) -> tuple[str, str] | None:
        index = self.index + offset
        return self.tokens[index] if index < len(self.tokens) else None

    def take(self, kind: str | None = None, value: str | None = None) -> tuple[str, str] | None:
        token = self.peek()
        if token and (kind is None or token[0] == kind) and (value is None or token[1] == value):
            self.index += 1
            return token
        return None

    def boolean(self):
        value = self.conjunction()
        while self.take("word", "OR"):
            value = _or(value, self.conjunction())
        return value

    def conjunction(self):
        value = self.negation()
        while self.take("word", "AND"):
            value = _and(value, self.negation())
        return value

    def negation(self):
        if self.take("word", "NOT"):
            value = _truth(self.negation())
            return None if value is None else not value
        return self.relation()

    def relation(self):
        defined = self.defined()
        if defined is not NotImplemented:
            return defined
        left = self.sum()
        operator = self.operator()
        if operator is None:
            return left
        return _compare(left, operator, self.sum())

    def defined(self):
        token = self.peek()
        if token == ("word", "DEFINED") and self.peek(1) == ("op", "("):
            self.index += 2
            name = self.take("word")
            if not name or not self.take("op", ")"):
                raise _Syntax
            return self._is_defined(name[1])
        if token and token[0] == "word" and self.peek(1) == ("word", "IS"):
            negated = self.peek(2) == ("word", "NOT")
            if self.peek(3 if negated else 2) == ("word", "DEFINED"):
                self.index += 4 if negated else 3
                value = self._is_defined(token[1])
                return None if value is None else (not value if negated else value)
        return NotImplemented

    def _is_defined(self, name: str) -> bool | None:
        value = self.names.get(name)
        return None if value is _UNKNOWN else name in self.names

    def operator(self) -> str | None:
        self.take("word", "IS")
        negated = bool(self.take("word", "NOT"))
        token = self.peek()
        if token and token[0] == "op" and token[1] in ("=", "<>", "<", ">", "<=", ">="):
            self.index += 1
            operator = token[1]
        elif token and token[0] == "word" and token[1] in self._WORD_RELATIONS:
            self.index += 1
            operator = self._WORD_RELATIONS[token[1]]
            self.take("word", "TO") or self.take("word", "THAN")
            if operator != "=" and self.take("word", "OR"):
                if not self.take("word", "EQUAL"):
                    raise _Syntax
                self.take("word", "TO")
                operator += "="
        elif negated:
            raise _Syntax
        else:
            return None
        if negated:
            operator = {"=": "<>", "<>": "=", "<": ">=", ">": "<=", "<=": ">", ">=": "<"}[operator]
        return operator

    def sum(self):
        value = self.product()
        while (token := self.peek()) and token in (("op", "+"), ("op", "-")):
            self.index += 1
            value = _arith(value, token[1], self.product())
        return value

    def product(self):
        value = self.factor()
        while (token := self.peek()) and token in (("op", "*"), ("op", "/")):
            self.index += 1
            value = _arith(value, token[1], self.factor())
        return value

    def factor(self):
        token = self.take()
        if token is None:
            raise _Syntax
        kind, text = token
        if kind == "op" and text == "(":
            value = self.boolean()
            if not self.take("op", ")"):
                raise _Syntax
            return value
        if kind == "op" and text == "-":
            value = self.factor()
            return -value if isinstance(value, Decimal) else None
        if kind == "num":
            return Decimal(text)
        if kind == "str":
            return text
        if kind == "bool":
            return text == "1"
        if kind == "word" and text in ("TRUE", "FALSE"):
            return text == "TRUE"
        if kind == "word" and text not in ("AND", "OR", "NOT", "IS"):
            value = self.names.get(text, _UNKNOWN)
            return None if value is _UNKNOWN else value
        raise _Syntax


def _arith(left, operator: str, right):
    if not isinstance(left, Decimal) or not isinstance(right, Decimal):
        return None
    if operator == "+":
        return left + right
    if operator == "-":
        return left - right
    if operator == "*":
        return left * right
    return left / right


def _compare(left, operator: str, right) -> bool | None:
    if left is None or right is None or isinstance(left, bool) != isinstance(right, bool):
        return None
    if isinstance(left, bool):
        if operator not in ("=", "<>"):
            return None
        return (left == right) if operator == "=" else (left != right)
    if isinstance(left, Decimal) != isinstance(right, Decimal):
        return None
    if isinstance(left, str):
        left, right = left.rstrip(), str(right).rstrip()
    return {
        "=": left == right,
        "<>": left != right,
        "<": left < right,
        ">": left > right,
        "<=": left <= right,
        ">=": left >= right,
    }[operator]
