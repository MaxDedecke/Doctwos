"""Kleiner XML-Baum mit physischen Zeilen (expat), ohne DTD oder externe Entitäten."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from xml.parsers import expat

from markup.parse import _without_external_doctype

_DECLARATION = re.compile(r"\A\s*<\?xml[^>]*\?>")


@dataclass
class Node:
    tag: str
    attrs: dict[str, str]
    line: int
    end_line: int = 0
    children: list["Node"] = field(default_factory=list)
    text: str = ""

    def find(self, tag: str) -> "Node | None":
        return next((child for child in self.children if child.tag == tag), None)

    def all(self, *tags: str) -> list["Node"]:
        return [child for child in self.children if child.tag in tags]

    def walk(self):
        yield self
        for child in self.children:
            yield from child.walk()


def parse_xml(source: str) -> Node:
    """Wurzelknoten; die XML-Deklaration wird zeilentreu ausgeblendet, weil der Text schon dekodiert ist."""
    text = _without_external_doctype(source)
    match = _DECLARATION.match(text)
    if match:
        text = re.sub(r"[^\n]", " ", match.group(0)) + text[match.end() :]
    parser = expat.ParserCreate()
    stack: list[Node] = []
    roots: list[Node] = []

    def start(tag, attrs):
        node = Node(tag, attrs, parser.CurrentLineNumber)
        (stack[-1].children if stack else roots).append(node)
        stack.append(node)

    def end(_tag):
        stack.pop().end_line = parser.CurrentLineNumber

    def data(chunk):
        if stack and len(stack[-1].text) < 4000:
            stack[-1].text += chunk

    def reject(*_args):
        raise ValueError("XML-Entitäten und DTD-Deklarationen werden nicht gelesen")

    parser.StartElementHandler = start
    parser.EndElementHandler = end
    parser.CharacterDataHandler = data
    parser.EntityDeclHandler = reject
    parser.ExternalEntityRefHandler = reject
    parser.Parse(text, True)
    return roots[0]
