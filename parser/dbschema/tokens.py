"""SQL-Tokenizer mit Textposition: Kommentare fallen weg, Zeichenketten bleiben als ein Token erhalten."""

from __future__ import annotations

import bisect
import re
from dataclasses import dataclass

# Wort: Buchstabe, dann Buchstaben, Ziffern, `_`, `#`, `@`, `$` (DB2-Namen). Ein Bindestrich zwischen zwei
# Wortzeichen gehört wie in COBOL zum Namen (`EMP-ID`); eine Subtraktion schreibt man mit Abstand.
_WORD = re.compile(r"[A-Za-z_@#$][A-Za-z0-9_@#$]*(?:-[A-Za-z0-9_@#$]+)*")
_HOST = _WORD
_NUMBER = re.compile(r"\d+(?:\.\d+)?(?:[eE][+-]?\d+)?")


@dataclass(frozen=True)
class Token:
    kind: str  # word | quoted | host | string | number | punct
    text: str  # Wort in Großbuchstaben, Name ohne Anführungszeichen, Zeichenkette ohne Begrenzer
    offset: int

    @property
    def upper(self) -> str:
        return self.text.upper() if self.kind in {"word", "host"} else self.text

    def is_word(self, *values: str) -> bool:
        return self.kind == "word" and (not values or self.text.upper() in values)

    @property
    def is_name(self) -> bool:
        return self.kind in {"word", "quoted"}


def tokenize(text: str) -> list[Token]:
    tokens: list[Token] = []
    i, n = 0, len(text)
    while i < n:
        ch = text[i]
        if ch.isspace():
            i += 1
            continue
        if text.startswith("--", i):
            end = text.find("\n", i)
            i = n if end < 0 else end
            continue
        if text.startswith("/*", i):
            end = text.find("*/", i + 2)
            i = n if end < 0 else end + 2
            continue
        if ch == "'":
            j, value = i + 1, []
            while j < n:
                if text[j] == "'":
                    if text.startswith("''", j):
                        value.append("'")
                        j += 2
                        continue
                    j += 1
                    break
                value.append(text[j])
                j += 1
            tokens.append(Token("string", "".join(value), i))
            i = j
            continue
        if ch == '"':
            end = text.find('"', i + 1)
            end = n if end < 0 else end
            # db2look schreibt Schemanamen auf acht Stellen aufgefüllt: "PROD    ".
            tokens.append(Token("quoted", text[i + 1 : end].strip(), i))
            i = end + 1
            continue
        if ch == ":" and i + 1 < n and (text[i + 1].isalpha() or text[i + 1] in "_@#$"):
            match = _HOST.match(text, i + 1)
            name = match.group(0)
            end = match.end()
            # Qualifizierte Hostvariable `:STRUKTUR.FELD`.
            while end < n and text[end] == "." and _HOST.match(text, end + 1):
                part = _HOST.match(text, end + 1)
                name += "." + part.group(0)
                end = part.end()
            tokens.append(Token("host", name.rstrip("-"), i))
            i = end
            continue
        match = _WORD.match(text, i)
        if match:
            tokens.append(Token("word", match.group(0), i))
            i = match.end()
            continue
        match = _NUMBER.match(text, i)
        if match:
            tokens.append(Token("number", match.group(0), i))
            i = match.end()
            continue
        if text.startswith("||", i):
            tokens.append(Token("punct", "||", i))
            i += 2
            continue
        tokens.append(Token("punct", ch, i))
        i += 1
    return tokens


def split_statements(
    tokens: list[Token], terminators: tuple[str, ...] = (";",)
) -> list[list[Token]]:
    """Anweisungen an Abschlusszeichen außerhalb von Klammern; ein Rest ohne Abschluss zählt mit."""
    statements: list[list[Token]] = []
    current: list[Token] = []
    depth = 0
    for token in tokens:
        if token.kind == "punct" and token.text == "(":
            depth += 1
        elif token.kind == "punct" and token.text == ")":
            depth = max(0, depth - 1)
        if token.kind == "punct" and token.text in terminators and depth == 0:
            if current:
                statements.append(current)
            current = []
            continue
        current.append(token)
    if current:
        statements.append(current)
    return statements


def split_top(tokens: list[Token], separator: str = ",") -> list[list[Token]]:
    """Teilt eine Tokenliste an Trennzeichen auf oberster Klammerebene."""
    parts: list[list[Token]] = [[]]
    depth = 0
    for token in tokens:
        if token.kind == "punct" and token.text == "(":
            depth += 1
        elif token.kind == "punct" and token.text == ")":
            depth -= 1
        if depth == 0 and token.kind == "punct" and token.text == separator:
            parts.append([])
            continue
        parts[-1].append(token)
    return [part for part in parts if part]


def closing(tokens: list[Token], start: int) -> int:
    """Index der schließenden Klammer zur öffnenden bei ``start`` (oder das Listenende)."""
    depth = 0
    for index in range(start, len(tokens)):
        token = tokens[index]
        if token.kind == "punct" and token.text == "(":
            depth += 1
        elif token.kind == "punct" and token.text == ")":
            depth -= 1
            if depth == 0:
                return index
    return len(tokens) - 1


def read_name(tokens: list[Token], index: int) -> tuple[list[str], int]:
    """Mehrteiliger Name ``a.b.c`` ab ``index``: Teile und Index hinter dem Namen."""
    parts: list[str] = []
    if index >= len(tokens) or not tokens[index].is_name:
        return parts, index
    parts.append(_name_text(tokens[index]))
    index += 1
    while (
        index + 1 < len(tokens)
        and tokens[index].kind == "punct"
        and tokens[index].text == "."
        and tokens[index + 1].is_name
    ):
        parts.append(_name_text(tokens[index + 1]))
        index += 2
    return parts, index


def _name_text(token: Token) -> str:
    # Namen bleiben wie geschrieben; verglichen wird ohne Groß-/Kleinschreibung (DB2 faltet auf Groß-,
    # PostgreSQL auf Kleinbuchstaben).
    return token.text


class LineMap:
    """Zeichenposition → physische Zeile; ``line_starts`` sind die Zeilen der einzelnen Textzeilen."""

    def __init__(self, text: str, first_line: int = 1, line_numbers: list[int] | None = None):
        self._starts = [0] + [m.end() for m in re.finditer("\n", text)]
        self._first = first_line
        self._numbers = line_numbers

    def line(self, offset: int) -> int:
        index = bisect.bisect_right(self._starts, offset) - 1
        if self._numbers and 0 <= index < len(self._numbers):
            return self._numbers[index]
        return self._first + index
