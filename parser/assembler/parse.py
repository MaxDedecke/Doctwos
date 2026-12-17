"""Assembler-Dateien (IBM HLASM, BS2000 ASSEMBH) als ``ParseResult``: Datei, Abschnitte, Routinen, Felder und Kanten.

Eine Datei ist eine ``asm_source`` mit dem Membernamen (Dateiname ohne Endung), denn so finden ``COPY`` und
Makroaufrufe sie. Aufrufbar von außen (COBOL ``CALL``, JCL ``EXEC PGM=``, CICS ``LINK``) sind die Abschnitte und
die mit ``ENTRY`` erklärten Einsprungpunkte (``callables`` im Sprachprofil).
"""

from __future__ import annotations

from pathlib import PurePosixPath

from code_parser import CodeParser
from core.model import Chunk, Entity, ParseResult

from .access import AccessBuilder
from .dialects import detect_dialect, dialect_named
from .flow import FlowBuilder
from .statements import read_statements
from .structure import build_structure, limited

LANGUAGE = "assembler"


def parse_assembler_file(
    source: str, path: str, *, dialect: str | None = None, **_: object
) -> ParseResult:
    normalized = PurePosixPath(path.replace("\\", "/")).as_posix()
    name = PurePosixPath(normalized).stem.upper() or "SOURCE"
    lines = source.splitlines()
    statements = list(read_statements(source))
    rules = dialect_named(dialect or detect_dialect(s.operation for s in statements))
    structure = build_structure(statements, normalized, name, rules)
    edges = FlowBuilder(structure, rules, normalized).build()
    edges += AccessBuilder(structure, rules, statements, normalized).build()

    base = {"language": LANGUAGE, "dialect": rules.name}
    entities = [
        Entity(
            type="asm_source",
            name=name,
            start_line=1,
            end_line=max(1, len(lines)),
            qualified_name=normalized,
            meta={**base, "is_file_root": True},
        )
    ]
    entries = structure.entries - {u.name for u in structure.units}
    for unit in structure.units:
        meta = {**base, **unit.meta}
        if unit.kind == "asm_section":
            if structure.externals:
                meta["externals"] = limited(structure.externals)
            if entries:
                meta["entries"] = limited(entries)
        entities.append(
            Entity(
                type=unit.kind,
                name=unit.name,
                start_line=unit.start_line,
                end_line=unit.end_line,
                parent_name=name,
                parent_qualified_name=normalized,
                qualified_name=unit.qname,
                meta=meta,
            )
        )
    for routine in structure.routines:
        entities.append(
            Entity(
                type="asm_entry" if routine.name in entries else "asm_routine",
                name=routine.name,
                start_line=routine.start_line,
                end_line=routine.end_line,
                parent_name=routine.unit.name,
                parent_qualified_name=routine.unit.qname,
                qualified_name=routine.qname,
                meta={**base, "section": routine.unit.name, **routine.meta},
            )
        )
    for item in structure.fields:
        entities.append(
            Entity(
                type="asm_field",
                name=item.name,
                start_line=item.statement.start_line,
                end_line=item.statement.end_line,
                parent_name=item.parent_name,
                parent_qualified_name=item.parent_qname,
                qualified_name=item.qname,
                meta={**base, **item.meta},
            )
        )

    boundaries = frozenset(
        [r.start_line for r in structure.routines] + [u.start_line for u in structure.units]
    )
    chunks = [
        Chunk(
            content=item["content"],
            start_line=item["start_line"],
            end_line=item["end_line"],
            meta={"language": LANGUAGE, "symbol_type": "source", "program": name},
        )
        for item in CodeParser(LANGUAGE).chunk_file(source, boundary_lines=boundaries)
    ]
    return ParseResult(
        program_name=name,
        path=path,
        source_format="fixed",
        entities=entities,
        edges=edges,
        chunks=chunks,
        errors=[] if statements else ["Keine Assembler-Anweisungen gefunden."],
    )
