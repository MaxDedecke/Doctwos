"""Anweisungen im festen Spaltenformat der Großrechner-Assembler (HLASM, BS2000-Assembler, BMS-Makros).

Name ab Spalte 1, dann Operation, Operanden und Bemerkung, jeweils durch Leerzeichen getrennt. Ein Zeichen in
Spalte 72 setzt die Anweisung in Spalte 16 der Folgezeile fort; Spalten 73–80 sind Folgenummern. Die Operanden enden
am ersten Leerzeichen außerhalb eines Literals. Endet eine Zeile mit Komma und Leerzeichen, geht es in der Folgezeile
mit Operanden weiter (alternatives Fortsetzungsformat der Makroaufrufe), der Rest der Zeile ist Bemerkung.
Kommentarzeilen beginnen mit ``*`` oder, in Makrodefinitionen, mit ``.*``.

Zeilennummern sind die physischen Zeilen der Datei (1-basiert); eine fortgesetzte Anweisung reicht von ihrer ersten
bis zur letzten Fortsetzungszeile.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterator

CONTINUATION_COLUMN = 71  # 0-basiert: Spalte 72
CONTINUATION_START = 15  # 0-basiert: Spalte 16
_ATTRIBUTES = frozenset("LTKNDISO")
_SYMBOL_START = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZ@#$_&")


@dataclass(frozen=True)
class Statement:
    label: (
        str  # Name ab Spalte 1, so wie geschrieben (ohne Großschreibung, ``&NAME`` bleibt stehen)
    )
    operation: str  # in Großbuchstaben
    operands: str  # Operandenfeld ohne Bemerkung, Fortsetzungen zusammengefügt
    start_line: int
    end_line: int
    text: str = (
        ""  # ganze Anweisung (Spalten 1–71, Fortsetzungen ab Spalte 16), z. B. für ``EXEC CICS``
    )


def read_statements(text: str) -> Iterator[Statement]:
    lines = text.splitlines()
    index = 0
    while index < len(lines):
        line = lines[index].expandtabs()
        if not line[:CONTINUATION_COLUMN].strip() or line.startswith("*") or line.startswith(".*"):
            index += 1
            continue
        parts = [line]
        while continues(parts[-1]) and index + 1 < len(lines):
            index += 1
            parts.append(lines[index].expandtabs())
        statement = _statement(parts, index - len(parts) + 2, index + 1)
        if statement is not None:
            yield statement
        index += 1


def continues(line: str) -> bool:
    return len(line) > CONTINUATION_COLUMN and not line[CONTINUATION_COLUMN].isspace()


def _statement(parts: list[str], start_line: int, end_line: int) -> Statement | None:
    head = parts[0][:CONTINUATION_COLUMN]
    label = ""
    if not head[:1].isspace():
        label, _, head = head.partition(" ")
    words = head.split(None, 1)
    if not words:
        return None
    operation = words[0].upper()
    rest = words[1] if len(words) > 1 else ""
    text = " ".join(
        [parts[0][:CONTINUATION_COLUMN].rstrip()]
        + [part[:CONTINUATION_COLUMN][CONTINUATION_START:].strip() for part in parts[1:]]
    )
    return Statement(label, operation, operand_text([rest, *parts[1:]]), start_line, end_line, text)


def operand_text(parts: list[str]) -> str:
    """Operanden bis zum ersten Leerzeichen außerhalb eines Literals, über Fortsetzungszeilen hinweg."""
    text = ""
    in_quote = False
    for index, part in enumerate(parts):
        segment = part if index == 0 else part[:CONTINUATION_COLUMN][CONTINUATION_START:]
        if not in_quote:
            segment = segment.lstrip()
        ended = False
        previous = text[-1:] if text else ""
        for position, char in enumerate(segment):
            if char == "'" and not in_quote and _is_attribute(previous, text, segment, position):
                text += char
            elif char == "'":
                in_quote = not in_quote
                text += char
            elif not in_quote and char.isspace():
                ended = True
                break
            else:
                text += char
            previous = char
        if ended and not text.endswith(","):
            break
    return text


def _is_attribute(previous: str, text: str, segment: str, position: int) -> bool:
    """``L'FELD`` ist ein Längenattribut, kein Literalbeginn: Attributbuchstabe am Anfang eines Ausdrucks und
    danach ein Symbol."""
    if previous.upper() not in _ATTRIBUTES:
        return False
    before = text[-2:-1]
    if before and (before.isalnum() or before in "@#$_"):
        return False
    following = segment[position + 1 : position + 2].upper()
    return bool(following) and following in _SYMBOL_START


def split_operands(text: str) -> list[str]:
    """Operanden auf oberster Ebene, getrennt an Kommas außerhalb von Klammern und Literalen."""
    items: list[str] = []
    current = ""
    depth = 0
    in_quote = False
    for position, char in enumerate(text):
        if char == "'" and not in_quote and _is_attribute(current[-1:], current, text, position):
            pass
        elif char == "'":
            in_quote = not in_quote
        elif not in_quote and char == "(":
            depth += 1
        elif not in_quote and char == ")":
            depth -= 1
        elif not in_quote and depth == 0 and char == ",":
            items.append(current)
            current = ""
            continue
        current += char
    if current or items:
        items.append(current)
    return items
