"""openUTM-Generierung (KDCDEF-Steueranweisungen): welcher Transaktionscode welches Teilprogramm startet.

Ein openUTM-Teilprogramm nennt seinen TAC nirgends. Die Zuordnung steht nur in der Generierung::

    DEFAULT TAC TYPE=D,PROGRAM=(STD)
    TAC 2,LOCK=2,PROGRAM=UPDATE
    EXIT PROGRAM=FILES,USAGE=START

Daraus werden ``utm_tac`` (TAC → ``CALL`` auf das Programm), ``utm_exit`` (Start-, Shut-, Input-Exit → ``CALL``)
und ``utm_ltac`` (TAC eines Partners über ``LPAP``). ``DEFAULT <anweisung>`` gilt für alle folgenden Anweisungen
dieser Art bis zum nächsten ``DEFAULT``; ``(STD)`` setzt einen Wert zurück. Folge-TACs aus ``PEND PR`` und
Co. (``cobol/kdcs.py``, Kante ``STARTS_TAC``) finden den TAC über den globalen Resolver.

Kennwörter (``USER …,PASS=``) und Schlüssel werden nicht übernommen. Was nicht verstanden wird, bleibt im Text
und in den Chunks, aber ohne Struktur.
"""

from __future__ import annotations

import re
from pathlib import PurePosixPath

from code_parser import CodeParser
from core.model import Chunk, Entity, ParseResult, ParsedEdge

LANGUAGE = "kdcdef"
_STATEMENT = re.compile(r"^\s*([A-Z][A-Z0-9-]*)\b\s*(.*)$", re.I | re.S)
_COMMENT = re.compile(r"^\s*(?:REM\b|\*|#)", re.I)
_KNOWN = frozenset(
    {
        "ABSTRACT",
        "ACCESS-POINT",
        "APPLICATION-CONTEXT",
        "BCAMAPPL",
        "CHAR-SET",
        "CLUSTER",
        "CON",
        "CREATE-CONTROL-STATEMENTS",
        "DATABASE",
        "DEFAULT",
        "EDIT",
        "END",
        "EXIT",
        "FORMSYS",
        "KSET",
        "LOCALE",
        "LPAP",
        "LSES",
        "LTAC",
        "LTERM",
        "MASTER-OSI-LPAP",
        "MASTER-LU62-LPAP",
        "MAX",
        "MESSAGE",
        "MPOOL",
        "MUX",
        "OPTION",
        "OSI-CON",
        "OSI-LPAP",
        "PROGRAM",
        "PTERM",
        "QUEUE",
        "RESERVE",
        "ROOT",
        "SATSEL",
        "SESCHA",
        "SFUNC",
        "SIGNON",
        "SUBNET",
        "TAC",
        "TACCLASS",
        "TAC-PRIORITIES",
        "TLS",
        "TPOOL",
        "TRANSFER-SYNTAX",
        "ULS",
        "USER",
        "UTMD",
    }
)
_SECRET_OPERANDS = frozenset({"PASS", "PASSWORD", "PRINCIPAL", "KEY", "KEYS", "AUTHENTICATION"})
# Administrationsprogramm und Event-Services von openUTM selbst.
SYSTEM_PROGRAMS = frozenset({"KDCADM", "KDCADMI", "KDCMSGTC", "KDCBADTC", "KDCSGNTC"})
_TAC_META = (
    "TYPE",
    "LOCK",
    "ADMIN",
    "TACCLASS",
    "CALL",
    "STATUS",
    "DBKEY",
    "ACCESS-LIST",
    "QLEV",
    "EXIT",
)


def looks_like_kdcdef(text: str) -> bool:
    """Inhaltsblick für Dateien ohne sprechende Endung (Bibliothekselemente heißen nur beim Namen)."""
    head = text[:8192]
    has_max = re.search(r"(?im)^\s*MAX\s+[^\n]*\b(?:KDCFILE|APPLINAME|APPLIMODE)\s*=", head)
    has_tac = re.search(r"(?im)^\s*TAC\s+\S+[^\n]*\bPROGRAM\s*=", head)
    has_program = re.search(r"(?im)^\s*PROGRAM\s+\S+[^\n]*\bCOMP\s*=", head)
    return bool(has_max and (has_tac or has_program)) or bool(has_tac and has_program)


def _statements(source: str):
    """Logische Anweisungen mit physischer Start-/Endzeile.

    Fortsetzung: Komma am Zeilenende, ``\\`` am Ende oder ein Zeichen in Spalte 72 (BS2000-Lochkartenformat).
    """
    current: dict | None = None
    for line_number, raw in enumerate(source.splitlines(), 1):
        line = raw.rstrip("\r")
        marker = len(line) >= 72 and not line[71].isspace()
        body = (line[:71] if marker else line).rstrip()
        if current is None:
            if not body.strip() or _COMMENT.match(body):
                continue
            current = {"text": "", "line": line_number, "end_line": line_number}
        current["text"] += (" " if current["text"] else "") + body.strip().rstrip("\\").strip()
        current["end_line"] = line_number
        continues = marker or body.endswith(",") or body.endswith("\\")
        if not continues:
            yield current
            current = None
    if current is not None:
        yield current


def _split_operands(text: str) -> list[str]:
    """Kommagetrennte Operanden; Klammern und ``C'…'``/``'…'`` bleiben zusammen."""
    parts: list[str] = []
    depth = 0
    quote = False
    buffer = ""
    for char in text:
        if char == "'":
            quote = not quote
        elif not quote and char == "(":
            depth += 1
        elif not quote and char == ")":
            depth = max(0, depth - 1)
        if char == "," and depth == 0 and not quote:
            parts.append(buffer.strip())
            buffer = ""
            continue
        buffer += char
    if buffer.strip():
        parts.append(buffer.strip())
    return parts


def _operands(text: str) -> tuple[list[str], dict[str, str]]:
    positional: list[str] = []
    keywords: dict[str, str] = {}
    for part in _split_operands(text):
        key, sep, value = part.partition("=")
        if sep and re.fullmatch(r"[A-Za-z][A-Za-z0-9-]*", key.strip()):
            keywords[key.strip().upper()] = _unquote(value.strip())
        elif part:
            positional.append(_unquote(part))
    return positional, keywords


def _unquote(value: str) -> str:
    match = re.fullmatch(r"[CcXx]?'(.*)'", value)
    return match.group(1) if match else value


def _program_name(value: str | None) -> str | None:
    if not value:
        return None
    value = value.strip()
    if value.startswith("(") or value.upper() in {"*NONE", "NONE"}:
        return None  # (STD) oder leer: kein Programm
    return value.upper()


def parse_kdcdef_file(source: str, path: str, **_: object) -> ParseResult:
    normalized = PurePosixPath(path.replace("\\", "/")).as_posix()
    root = Entity(
        type="kdcdef_file",
        name=PurePosixPath(normalized).name or normalized,
        start_line=1,
        end_line=max(1, len(source.splitlines())),
        qualified_name=normalized,
        meta={"language": LANGUAGE, "is_file_root": True},
    )
    entities = [root]
    edges: list[ParsedEdge] = []
    defaults: dict[str, dict[str, str]] = {}
    programs: dict[str, dict[str, str]] = {}
    seen: set[str] = set()
    application: dict[str, str] = {}

    def add(entity_type: str, kind: str, name: str, line: int, end_line: int, meta: dict) -> Entity:
        qname = f"{normalized}::{kind}:{name}"
        if qname in seen:
            qname = f"{qname}@{line}"
        seen.add(qname)
        entity = Entity(
            type=entity_type,
            name=name,
            start_line=line,
            end_line=end_line,
            parent_name=root.name,
            parent_qualified_name=normalized,
            qualified_name=qname,
            meta={"language": LANGUAGE, **meta},
        )
        entities.append(entity)
        return entity

    def call(entity: Entity, program: str, kind: str, line: int, end_line: int) -> None:
        edges.append(
            ParsedEdge(
                type="CALL",
                src_name=entity.qualified_name or entity.name,
                dst_name=program,
                resolution="unresolved",
                src_start_line=line,
                src_end_line=end_line,
                meta={
                    "language": LANGUAGE,
                    "invocation_kind": kind,
                    "target_program_name": program,
                },
            )
        )

    for statement in _statements(source):
        match = _STATEMENT.match(statement["text"])
        if not match:
            continue
        keyword, rest = match.group(1).upper(), match.group(2).strip()
        line, end_line = statement["line"], statement["end_line"]
        if keyword == "DEFAULT":
            target, _, operands = rest.partition(" ")
            _, values = _operands(operands)
            merged = {**defaults.get(target.upper(), {}), **values}
            defaults[target.upper()] = {k: v for k, v in merged.items() if v.upper() != "(STD)"}
            continue
        if keyword not in _KNOWN:
            continue
        positional, values = _operands(rest)
        values = {**defaults.get(keyword, {}), **values}
        if keyword == "MAX":
            for key in ("APPLINAME", "APPLIMODE"):
                if key in values:
                    application[key.lower()] = values[key]
        elif keyword == "PROGRAM" and positional:
            programs[positional[0].upper()] = values
        elif keyword == "TAC" and positional:
            name = positional[0]
            program = _program_name(values.get("PROGRAM"))
            meta = {
                "tac": name,
                "program": program,
                **{k.lower().replace("-", "_"): v for k, v in values.items() if k in _TAC_META},
            }
            entity = add("utm_tac", "tac", name, line, end_line, meta)
            if program:
                call(entity, program, "utm_tac", line, end_line)
        elif keyword == "LTAC" and positional:
            meta = {
                "ltac": positional[0],
                "lpap": values.get("LPAP"),
                "rtac": values.get("RTAC") or positional[0],
                "type": values.get("TYPE"),
            }
            add("utm_ltac", "ltac", positional[0], line, end_line, meta)
        elif keyword == "EXIT":
            program = _program_name(values.get("PROGRAM"))
            usage = (values.get("USAGE") or "").upper() or None
            if program:
                entity = add(
                    "utm_exit",
                    "exit",
                    f"{usage or 'EXIT'}:{program}",
                    line,
                    end_line,
                    {"program": program, "usage": usage},
                )
                call(entity, program, "utm_exit", line, end_line)

    # Compiler-/Sprachangabe der PROGRAM-Anweisung an TAC und Exit, ohne Kennwörter.
    for entity in entities[1:]:
        program = entity.meta.get("program")
        declared = programs.get(program or "")
        if declared:
            entity.meta["compiler"] = declared.get("COMP")
        for key in list(entity.meta):
            if key.upper() in _SECRET_OPERANDS:
                entity.meta.pop(key)
    root.meta.update(application)

    chunks = [
        Chunk(
            content=item["content"],
            start_line=item["start_line"],
            end_line=item["end_line"],
            meta={"language": LANGUAGE, "symbol_type": "source"},
        )
        for item in CodeParser(LANGUAGE).chunk_file(source)
    ]
    return ParseResult(
        program_name=PurePosixPath(normalized).stem or LANGUAGE,
        path=path,
        source_format="free",
        entities=entities,
        edges=edges,
        chunks=chunks,
    )
