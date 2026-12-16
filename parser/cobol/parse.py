"""
parser/cobol/parse.py
========================
F-020…034/F-041: Orchestrierung der gesamten Pipeline zu einem `ParseResult`
für **eine** Datei, komplett in-memory — kein DB-Zugriff (Plan §6.3,
docs/ENTSCHEIDUNGEN.md E-6). Reihenfolge:

    source_format.detect_format/split_logical_lines
      -> embedded.mask
      -> lexer.tokenize
      -> divisions.scan
      -> data_division.parse
      -> procedure.scan
      -> copybook.scan
      -> sql.scan
      -> xref.scan
      -> chunking.chunk

`chunking.chunk()` gehört formal zu AP-4 (E-6), wird hier aber schon
aufgerufen, weil `ParseResult.chunks` laut §6.3 Teil des Rückgabewerts ist
und die Funktion selbst keine DB-Anbindung braucht — dieselbe Begründung wie
beim Vorziehen von `chunking.py` selbst.

F-029 „kein Abbruch": eine Datei ohne einen einzigen PROCEDURE-DIVISION-
Paragraphen (z.B. kaputt oder unvollständig, siehe `99_garbage.cbl`) liefert
bei `chunking.chunk()` eine leere Liste — die Funktion chunkt ausschließlich
Paragraphen. Damit die Datei trotzdem durchsuchbar bleibt (Plan §6.1 Regel 2,
"generisches Text-Chunking"), springt dann `_fallback_chunks()` ein: dieselbe
zeilenweise Packstrategie wie `chunking._split_paragraph()`, nur über die
gesamte Datei statt über einen Paragraphen.
"""

from __future__ import annotations

import os

from . import antlr_bridge
from . import copybook as copybook_mod
from . import conditional as conditional_mod
from . import data_division as data_division_mod
from . import dynamic_targets as dynamic_targets_mod
from . import divisions as divisions_mod
from . import embedded as embedded_mod
from . import exec as exec_mod
from . import io as io_mod
from . import kdcs as kdcs_mod
from . import lexer as lexer_mod
from . import procedure as procedure_mod
from . import replace as replace_mod
from . import source_format as source_format_mod
from . import sql as sql_mod
from . import xref as xref_mod
from .chunking import DEFAULT_CHUNK_SIZE
from .chunking import chunk as chunk_paragraphs
from .copybook import CopybookIndex
from .model import (
    Chunk,
    CobolProgram,
    DataItem,
    Division,
    ExecBlock,
    Entity,
    FileDescriptor,
    ParseDiagnostic,
    ParsedEdge,
    ParseResult,
    SourceFormat,
    SqlBlock,
    program_own_range,
)
from .profile import BuildProfile
from .names import canonical_identifier
from core.evidence import source_evidence, variant_key
from dbschema.entities import table_entities


def _determine_source_format(
    text: str, profile: BuildProfile | None
) -> tuple[SourceFormat, list[ParseDiagnostic]]:
    """O-121: ein Profil-Wert ist eine bestätigte Tatsache, die Heuristik
    (`source_format.detect_format()`) bleibt eine unbestätigte Vermutung -
    Abnahme "keine automatische Dialekterkennung als Gewissheit ausgeben".
    Ohne Profil-Bestätigung markiert eine eigene Diagnose das Ergebnis
    entsprechend, statt es kommentarlos wie eine Tatsache zu behandeln."""
    if profile is not None and profile.source_format is not None:
        return profile.source_format, []

    detected = source_format_mod.detect_format(text)
    if source_format_mod.initial_format_directive(text) is not None:
        # Eine anfängliche SOURCE-FORMAT-Direktive ist eine ausdrückliche
        # Quellvorgabe, keine bloße Vermutung. Spätere Direktiven werden bei
        # split_logical_lines() je Zeile angewandt.
        return detected, []
    diagnostic = ParseDiagnostic(
        code="SOURCE_FORMAT_HEURISTIC",
        severity="info",
        phase="profile",
        message=(
            f"Quellformat '{detected}' heuristisch erkannt, kein Buildprofil "
            "oder eine anfängliche SOURCE-FORMAT-Direktive hat es bestätigt "
            "(siehe O-121)."
        ),
        line=0,
        column=0,
    )
    return detected, [diagnostic]


def parse_program(
    text: str,
    path: str,
    copybook_index: CopybookIndex | None = None,
    profile: BuildProfile | None = None,
) -> ParseResult:
    errors: list[str] = []

    source_format, profile_diagnostics = _determine_source_format(text, profile)
    logical_lines = source_format_mod.split_logical_lines(
        text,
        source_format,
        profile.source_columns if profile is not None else None,
        profile.debug_mode if profile is not None else False,
    )
    logical_lines = conditional_mod.apply(
        logical_lines, profile.defines if profile is not None else {}
    )
    # O-136: globales REPLACE/REPLACE OFF (nicht an ein COPY gebunden) - läuft
    # nach conditional.py (ein REPLACE in einem sicher inaktiven >>IF-Zweig
    # bleibt wirkungslos) und vor embedded.py (REPLACE gilt laut COBOL85 auch
    # für eingebetteten SQL/CICS-Text). Ersetzt nur die für Struktur/Xref
    # relevante Sicht - der an chunking.py/_attach_source_evidence gehende
    # Originaltext (text.splitlines()) bleibt unverändert.
    logical_lines = replace_mod.apply(logical_lines)
    masked_lines, embedded_blocks = embedded_mod.mask(logical_lines)
    tokens = lexer_mod.tokenize(masked_lines)
    lexer_diagnostics = lexer_mod.diagnostics(
        tokens, profile.literal_delimiter if profile is not None else "both"
    )

    # Phase 3 (E-11): divisions.py/data_division.py bauen sich ihren eigenen
    # ANTLR-Parse-Tree aus denselben masked_lines - procedure.py/copybook.py/
    # xref.py bleiben unverändert auf dem flachen Token-Strom von lexer.py.
    # Beide liefern deshalb potenziell dieselben ANTLR-Diagnosen ein zweites
    # Mal - antlr_bridge.consolidate_diagnostics() dedupliziert (O-119).
    #
    # O-138: eine Datei kann mehrere bzw. verschachtelte Programme enthalten
    # (`programUnit+`/`programUnit*` in der Grammatik) - divisions_mod.scan()
    # liefert deshalb eine LISTE von CobolProgram, jedes mit ausschließlich
    # seinen eigenen Paragraphen/Sections/Feldern. Alle nachfolgenden Scans
    # laufen je Programm einmal, damit gleichnamige Paragraphen/Felder
    # verschiedener Programme nie vermischt werden (Abnahme O-138).
    programs, div_errors, div_diagnostics = divisions_mod.scan(masked_lines)
    errors.extend(div_errors)

    source_lines = text.splitlines()
    entities: list[Entity] = []
    edges: list[ParsedEdge] = []
    chunks: list[Chunk] = []
    dd_diagnostics_all: list[ParseDiagnostic] = []
    single_program = len(programs) == 1

    for program in programs:
        # own_range grenzt COPY-/EXEC-SQL-Vorkommen bei mehreren Programmen
        # auf die eigenen Divisions DIESES Programms ein (sonst würde ein
        # COPY/EXEC SQL aus Programm A auch bei Programm B noch einmal
        # auftauchen). None im Einzelprogramm-Normalfall - siehe
        # copybook.py/sql.py-Docstrings für die Begründung.
        own_range = None if single_program else program_own_range(program)

        items, file_descriptors, dd_errors, dd_diagnostics = data_division_mod.parse(
            program, masked_lines
        )
        errors.extend(dd_errors)
        dd_diagnostics_all.extend(dd_diagnostics)

        timeline = procedure_mod.ControlTimeline()
        proc_edges, proc_errors = procedure_mod.scan(program, tokens, masked_lines, timeline)
        errors.extend(proc_errors)

        copy_edges, copy_errors = copybook_mod.scan(
            program,
            tokens,
            copybook_index,
            own_range,
            search_order=profile.copy_search_order if profile is not None else (),
        )
        errors.extend(copy_errors)

        sql_blocks, sql_edges, sql_errors = sql_mod.scan(program, embedded_blocks, items, own_range)
        errors.extend(sql_errors)
        sql_include_edges = _sql_include_edges(program, sql_blocks)
        exec_blocks, exec_edges, exec_errors = exec_mod.scan(program, embedded_blocks, own_range)
        errors.extend(exec_errors)
        kdcs_blocks, kdcs_edges, kdcs_calls = kdcs_mod.scan(program, tokens, own_range)
        exec_blocks.extend(kdcs_blocks)
        exec_edges.extend(kdcs_edges)
        for edge in proc_edges:
            if edge.type == "CALL" and edge.src_start_line in kdcs_calls:
                edge.meta = {**(edge.meta or {}), **kdcs_calls[edge.src_start_line]}

        data_division_index = next(
            (index for index, division in enumerate(program.divisions) if division.name == "DATA"),
            None,
        )
        data_division = (
            program.divisions[data_division_index] if data_division_index is not None else None
        )
        data_end_line = (
            program.divisions[data_division_index + 1].start_line - 1
            if data_division_index is not None and data_division_index + 1 < len(program.divisions)
            else data_division.end_line
            if data_division is not None
            else None
        )
        data_copy_edges = [
            edge
            for edge in copy_edges
            if data_division is not None
            and data_division.start_line <= edge.src_start_line <= data_end_line
        ]
        inherited_fields = copybook_mod.inherited_fields(
            data_copy_edges,
            copybook_index,
            profile.copy_search_order if profile is not None else (),
        )
        xref_edges, xref_errors = xref_mod.scan(program, tokens, items, inherited_fields, timeline)
        errors.extend(xref_errors)

        fd_edges = data_division_mod.file_descriptor_edges(program, file_descriptors, items)
        io_edges = io_mod.scan(program, tokens, file_descriptors, items)
        for edge in io_edges:
            path = timeline.at(edge.src_start_line)
            if path:
                edge.meta["control_path"] = path
        xref_edges = _drop_xref_edges_covered_by_io(io_edges, xref_edges)
        dynamic_targets_mod.annotate(
            [*proc_edges, *exec_edges], tokens, program.start_line, program.end_line
        )
        procedure_mod.mark_fall_through(program, proc_edges, exec_blocks, timeline)
        edges.extend(
            [
                *proc_edges,
                *copy_edges,
                *sql_edges,
                *sql_include_edges,
                *exec_edges,
                *procedure_mod.block_edges(program, [*exec_blocks, *sql_blocks], timeline),
                *fd_edges,
                *io_edges,
                *xref_edges,
            ]
        )
        entities.extend(_build_entities(program, items, file_descriptors, sql_blocks, exec_blocks))

        program_chunks = chunk_paragraphs(program, source_lines, source_format)
        if not program_chunks:
            # Einzelprogramm-Normalfall (siehe divisions_mod.scan()): der
            # Fallback deckt wie vor O-138 die GESAMTE Datei ab, nicht nur
            # program.start_line/end_line - unverändertes Verhalten für alle
            # bestehenden Golden Files (F-029, z.B. 99_garbage.cbl).
            fallback_bounds = None if single_program else (program.start_line, program.end_line)
            program_chunks = _fallback_chunks(program, source_lines, source_format, fallback_bounds)
        else:
            # O-359: Wenn nach Syntaxfehlern oder unvollständiger Grammatikabdeckung
            # Codebereiche nicht durch Paragraphenchunks abgedeckt sind,
            # diese als Fallback-Chunks erfassen, damit kein Quelltext still verloren geht.
            uncovered_chunks = _collect_uncovered_chunks(
                program,
                program_chunks,
                source_lines,
                source_format,
                nested_ranges=_nested_program_ranges(program, programs),
            )
            program_chunks.extend(uncovered_chunks)
            # O-384: Kopfbereich (IDENTIFICATION/ENVIRONMENT/DATA DIVISION) bis zum ersten Absatz, damit
            # programmlokale Datenfelder, FDs und EXEC SQL INCLUDE/DECLARE abrufbaren Originaltext haben.
            program_chunks.extend(_head_chunks(program, source_lines, source_format))
        chunks.extend(program_chunks)

    result = ParseResult(
        program_name=programs[0].name,
        path=path,
        source_format=source_format,
        variant_key=variant_key(profile),
        entities=entities,
        edges=edges,
        chunks=chunks,
        errors=errors,
        diagnostics=profile_diagnostics
        + lexer_diagnostics
        + antlr_bridge.consolidate_diagnostics(div_diagnostics, dd_diagnostics_all),
    )
    _attach_source_evidence(result, profile, logical_lines)
    return result


def _build_entities(
    program: CobolProgram,
    items: list[DataItem],
    file_descriptors: list[FileDescriptor],
    sql_blocks: list[SqlBlock],
    exec_blocks: list[ExecBlock],
) -> list[Entity]:
    entities: list[Entity] = []
    used_qnames: set[str] = set()

    def add_entity(entity: Entity) -> None:
        qname = entity.qualified_name or entity.name
        if qname in used_qnames:
            candidate = f"{qname}@{entity.start_line}"
            counter = 1
            disambiguated = candidate
            while disambiguated in used_qnames:
                counter += 1
                disambiguated = f"{candidate}#{counter}"
            entity.qualified_name = disambiguated
            qname = disambiguated
        used_qnames.add(qname)
        entities.append(entity)

    # O-138: ein echt verschachteltes Unterprogramm bekommt einen
    # elternqualifizierten qualified_name ("AUSSEN.INNEN") - sonst würden
    # zwei gleichnamige Unterprogramme unter verschiedenen Elternprogrammen
    # derselben Datei kollidieren (uq_code_entities_source_qname). Eigene
    # Sections/Paragraphen/Felder bleiben trotzdem am einfachen `program.name`
    # verankert (siehe unten) - das ist die Invariante, auf die sich
    # structure_persist.py::_belongs_to_program() verlässt.
    add_entity(
        Entity(
            type="program",
            name=program.name,
            start_line=program.start_line,
            end_line=program.end_line,
            parent_name=program.parent_name,
            qualified_name=_qualify(program.parent_name, program.name),
            parent_qualified_name=program.parent_name,
        )
    )

    section_qnames: dict[str, str] = {}
    for section in program.sections:
        qname = _qualify(program.name, section.name)
        section_qnames[section.name] = qname
        add_entity(
            Entity(
                type="section",
                name=section.name,
                start_line=section.start_line,
                end_line=section.end_line,
                parent_name=program.name,
                qualified_name=qname,
                parent_qualified_name=program.name,
            )
        )

    def paragraph_qname(paragraph) -> str:
        parent = (
            section_qnames.get(paragraph.section, program.name)
            if paragraph.section
            else program.name
        )
        return _qualify(parent, paragraph.name)

    paragraphs_by_name = {paragraph.name: paragraph for paragraph in program.paragraphs}
    for paragraph in program.paragraphs:
        parent_qname = (
            section_qnames.get(paragraph.section, program.name)
            if paragraph.section
            else program.name
        )
        meta: dict = {}
        if paragraph.name in program.exits:
            meta["exits"] = program.exits[paragraph.name]
        if paragraph.name in program.fall_through:
            following, certain = program.fall_through[paragraph.name]
            meta["falls_through"] = {
                "paragraph": paragraph_qname(paragraphs_by_name[following]),
                "certain": certain,
            }
        add_entity(
            Entity(
                type="paragraph",
                name=paragraph.name,
                start_line=paragraph.start_line,
                end_line=paragraph.end_line,
                parent_name=paragraph.section or program.name,
                qualified_name=_qualify(parent_qname, paragraph.name),
                parent_qualified_name=parent_qname,
                meta=meta,
            )
        )

    entities.extend(
        _build_field_entities(program.name, items, file_descriptors, used_qnames=used_qnames)
    )

    for entry in program.entry_points:
        add_entity(
            Entity(
                type="entry",
                name=entry.name,
                start_line=entry.start_line,
                end_line=entry.end_line,
                parent_name=program.name,
                qualified_name=_qualify(program.name, entry.name),
                parent_qualified_name=program.name,
                meta={"paragraph": entry.paragraph},
            )
        )

    for block in sql_blocks:
        add_entity(
            Entity(
                type="sql_block",
                name=block.name,
                start_line=block.start_line,
                end_line=block.end_line,
                parent_name=program.name,
                qualified_name=_qualify(program.name, block.name),
                parent_qualified_name=program.name,
                meta={
                    "statement_type": block.statement_type,
                    "tables": block.tables,
                    "host_variables": block.host_variables,
                    "cursor_name": block.cursor_name,
                    "include_name": block.include_name,
                },
            )
        )
        if block.include_name:
            include_qname = f"{_qualify(program.name, block.name)}.INCLUDE@{block.start_line}"
            add_entity(
                Entity(
                    type="sql_include",
                    name=block.include_name,
                    start_line=block.start_line,
                    end_line=block.end_line,
                    parent_name=block.name,
                    qualified_name=include_qname,
                    parent_qualified_name=_qualify(program.name, block.name),
                    meta={"statement_type": "INCLUDE"},
                )
            )

        for entity in _declared_table_entities(program.name, block):
            if entity.qualified_name not in used_qnames:
                add_entity(entity)

        for table in block.tables:
            table_qname = f"{program.name}.SQL-TABLE@{table.upper()}"
            if table_qname in used_qnames:
                continue
            add_entity(
                Entity(
                    type="sql_table",
                    name=table,
                    start_line=block.start_line,
                    end_line=block.end_line,
                    parent_name=program.name,
                    qualified_name=table_qname,
                    parent_qualified_name=program.name,
                    meta={"table_name": table},
                )
            )

    # Blocks, operations and resources are separate entities: each is a
    # stable deep-link target, while edges preserve the source relationship.
    seen_resource_qnames: set[str] = set()
    for block in exec_blocks:
        block_qname = _qualify(program.name, block.name)
        add_entity(
            Entity(
                type="exec_block",
                name=block.name,
                start_line=block.start_line,
                end_line=block.end_line,
                parent_name=program.name,
                qualified_name=block_qname,
                parent_qualified_name=program.name,
                meta={
                    **block.meta,
                    "dialect": block.dialect,
                    "operation": block.operation,
                    "resources": [resource.name for resource in block.resources],
                },
            )
        )
        add_entity(
            Entity(
                type="exec_operation",
                name=block.operation,
                start_line=block.start_line,
                end_line=block.end_line,
                parent_name=block.name,
                qualified_name=f"{block_qname}.{block.operation}@{block.start_line}",
                parent_qualified_name=block_qname,
                meta={"dialect": block.dialect},
            )
        )
        for resource in block.resources:
            resource_qname = (
                f"{program.name}.EXEC-RESOURCE@{block.dialect}:{resource.kind}:{resource.name}"
            )
            if resource_qname in seen_resource_qnames:
                continue
            seen_resource_qnames.add(resource_qname)
            add_entity(
                Entity(
                    type="exec_resource",
                    name=resource.name,
                    start_line=block.start_line,
                    end_line=block.end_line,
                    parent_name=program.name,
                    qualified_name=resource_qname,
                    parent_qualified_name=program.name,
                    meta={
                        "dialect": block.dialect,
                        "resource_kind": resource.kind,
                        "dynamic": resource.dynamic,
                    },
                )
            )

    # Kinder eines verschachtelten Programms bleiben am einfachen Programmnamen verankert (siehe oben), ihr
    # Elternverweis muss aber das Programm selbst treffen ("AUSSEN.INNEN"), sonst fehlt die Hierarchie.
    program_qname = _qualify(program.parent_name, program.name)
    if program_qname != program.name:
        for entity in entities:
            if entity.type != "program" and entity.parent_qualified_name == program.name:
                entity.parent_qualified_name = program_qname
    return entities


def _sql_include_edges(program: CobolProgram, blocks: list[SqlBlock]) -> list[ParsedEdge]:
    """Make ``EXEC SQL INCLUDE member`` a first-class local relationship."""
    edges: list[ParsedEdge] = []
    for block in blocks:
        if not block.include_name:
            continue
        block_qname = _qualify(program.name, block.name)
        edges.append(
            ParsedEdge(
                type="INCLUDES",
                src_name=block_qname,
                dst_name=block.include_name,
                resolution="resolved",
                src_start_line=block.start_line,
                src_end_line=block.end_line,
                scope=program.name,
                meta={
                    "program": program.name,
                    "language": "cobol",
                    "target_qualified_name": f"{block_qname}.INCLUDE@{block.start_line}",
                },
            )
        )
    return edges


_STANDALONE_LEVEL = 77
_RENAMES_LEVEL = 66
_CONDITION_LEVEL = 88


def _build_field_entities(
    root_name: str,
    items: list[DataItem],
    file_descriptors: list[FileDescriptor],
    used_qnames: set[str] | None = None,
) -> list[Entity]:
    """FD/SD- und DataItem-Entities unter einer Wurzel (Programm- oder
    Copybook-Name) - gemeinsam genutzt von _build_entities() und
    parse_copybook(), weil beide dieselbe Gruppenhierarchie in
    qualified_names auflösen müssen (E-2: Copybook-Felder brauchen exakt
    dieselbe Qualified-Name-Form wie Programm-Felder, sonst funktioniert die
    XREF-Vererbung über COPY-Grenzen hinweg nicht).

    field_qnames deckt sowohl FD/SD-Namen als auch DataItem-Namen ab -
    DataItem.parent (data_division.py) referenziert wahlweise eines von
    beiden, ohne dass am Namen selbst zu erkennen ist, welches gemeint war.
    """
    entities: list[Entity] = []
    if used_qnames is None:
        used_qnames = set()
    field_qnames: dict[str, str] = {}

    for fd in file_descriptors:
        base_qname = _qualify(root_name, fd.name)
        candidate = base_qname
        if candidate in used_qnames:
            candidate = f"{base_qname}@{fd.start_line}"
            counter = 1
            while candidate in used_qnames:
                counter += 1
                candidate = f"{base_qname}@{fd.start_line}#{counter}"
        qname = candidate
        used_qnames.add(qname)
        field_qnames[fd.name] = qname
        fd_meta = {}
        if fd.assign:
            fd_meta["assign"] = fd.assign
        if fd.file_status:
            fd_meta["file_status"] = fd.file_status
        entities.append(
            Entity(
                type="file_fd",
                name=fd.name,
                start_line=fd.start_line,
                end_line=fd.end_line,
                parent_name=root_name,
                qualified_name=qname,
                parent_qualified_name=root_name,
                meta=fd_meta,
            )
        )

    # Gruppenhierarchie über einen Level-Stack spiegeln (wie data_division.py),
    # damit gleichnamige Geschwister (z.B. mehrere FILLER) oder tiefere Felder
    # nicht versehentlich die parent_qname nachfolgender Geschwister vergiften.
    stack: list[tuple[int, str]] = []

    for item in items:
        if item.level in (_STANDALONE_LEVEL, _RENAMES_LEVEL):
            parent_qname = root_name
        elif item.level == _CONDITION_LEVEL:
            parent_qname = (
                stack[-1][1]
                if stack
                else (field_qnames.get(item.parent, root_name) if item.parent else root_name)
            )
        else:
            while stack and stack[-1][0] >= item.level:
                stack.pop()
            parent_qname = (
                stack[-1][1]
                if stack
                else (field_qnames.get(item.parent, root_name) if item.parent else root_name)
            )

        # COBOL erlaubt neben namenlosen FILLERs auch gleichnamige Geschwister
        # für alternative REDEFINES-Beschreibungen. Der Klartextname allein ist
        # deshalb kein stabiler Entity-Schlüssel. Die erste Deklaration behält
        # ihren lesbaren Qualified Name; jede weitere erhält ihre physische
        # Startzeile als stabile Disambiguierung. Mehrfache Deklarationen auf
        # derselben physischen Zeile werden über einen Zähler (#2, #3, ...)
        # garantiert kollisionsfrei dedupliziert (O-311).
        base_qname = _qualify(parent_qname, item.name)
        if canonical_identifier(item.name) == "FILLER":
            preferred_qname = f"{base_qname}@{item.start_line}"
        else:
            preferred_qname = base_qname

        if preferred_qname not in used_qnames:
            qname = preferred_qname
        else:
            candidate = (
                f"{base_qname}@{item.start_line}"
                if not preferred_qname.endswith(f"@{item.start_line}")
                else preferred_qname
            )
            counter = 1
            disambiguated = candidate
            while disambiguated in used_qnames:
                counter += 1
                disambiguated = f"{candidate}#{counter}"
            qname = disambiguated

        used_qnames.add(qname)
        field_qnames[item.name] = qname
        if item.level not in (_STANDALONE_LEVEL, _RENAMES_LEVEL, _CONDITION_LEVEL):
            stack.append((item.level, qname))

        entities.append(
            Entity(
                type="data_item",
                name=item.name,
                start_line=item.start_line,
                end_line=item.end_line,
                parent_name=item.parent or root_name,
                qualified_name=qname,
                parent_qualified_name=parent_qname,
                meta={
                    "level": item.level,
                    "picture": item.picture,
                    "usage": item.usage,
                    "redefines": item.redefines,
                    "renames": item.renames,
                    "renames_thru": item.renames_thru,
                    "occurs": item.occurs,
                    "occurs_depending_on": item.occurs_depending_on,
                    "value": item.value,
                    "values": item.values,
                },
            )
        )

    return entities


def _declared_table_entities(owner: str, block: SqlBlock) -> list[Entity]:
    """DCLGEN: `DECLARE … TABLE` als Tabelle mit Spalten unter dem Programm oder Copybook."""
    table = block.declared_table
    if table is None:
        return []
    return table_entities(
        table,
        qualified_name=f"{owner}.DB-TABLE@{table.qualified.upper()}",
        parent_name=block.name,
        parent_qualified_name=f"{owner}.{block.name}",
        origin="dclgen",
    )


def _qualify(parent_qname: str | None, name: str) -> str:
    return f"{parent_qname}.{name}" if parent_qname else name


def _pack_whole_file(
    source_lines: list[str],
    chunk_size: int,
    bounds: tuple[int, int] | None = None,
) -> list[tuple[str, int, int]]:
    """Zeilenweises, nicht-überlappendes Packen in (content, start_line,
    end_line)-Tripel - dieselbe Strategie wie chunking._split_paragraph(),
    nur ohne Paragraphengrenzen. Gemeinsam genutzt von _fallback_chunks()
    (F-029) und parse_copybook() (Copybooks haben keine PROCEDURE-DIVISION-
    Paragraphen, an denen chunking.chunk() entlang chunken könnte).

    bounds ist ein 1-basiertes, inklusives (start_line, end_line) - Default
    None packt wie vor O-138 die GESAMTE `source_lines`-Liste; O-138 nutzt
    das, um den F-029-Fallback bei mehreren Programmen pro Datei auf den
    Zeilenbereich EINES Programms einzugrenzen, statt versehentlich auch die
    Nachbarprogramme mit einzupacken."""
    start_line, end_line = bounds if bounds is not None else (1, len(source_lines))
    packed: list[tuple[str, int, int]] = []
    n = end_line
    i = start_line - 1
    while i < n:
        current: list[str] = []
        current_len = 0
        j = i
        while j < n:
            line = source_lines[j]
            if current_len > 0 and current_len + len(line) > chunk_size:
                break
            current.append(line)
            current_len += len(line) + 1
            j += 1
        if j == i:
            current.append(source_lines[j])
            j += 1
        packed.append(("\n".join(current), i + 1, j))
        i = j
    return packed


def _fallback_chunks(
    program: CobolProgram,
    source_lines: list[str],
    source_format: SourceFormat,
    bounds: tuple[int, int] | None = None,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
) -> list[Chunk]:
    return [
        Chunk(
            content=content,
            start_line=start_line,
            end_line=end_line,
            meta={"program": program.name, "format": source_format, "fallback": True},
        )
        for content, start_line, end_line in _pack_whole_file(source_lines, chunk_size, bounds)
    ]


def _is_code_line(line: str, source_format: SourceFormat = "free") -> bool:
    # Fixed format: Spalten 1-6 und 73-80 tragen Sequenznummern, kein Code. Eine
    # Zeile, die nur den abschließenden Punkt eines Paragraphen enthält, ist keine
    # unstrukturierte Lücke (O-374).
    body = line[6:72] if source_format == "fixed" else line
    stripped = body.strip()
    if not stripped or stripped == ".":
        return False
    if len(line) >= 7 and line[6] in ("*", "/"):
        return False
    if stripped.startswith("*") or stripped.startswith("/"):
        return False
    return True


def _drop_xref_edges_covered_by_io(
    io_edges: list[ParsedEdge], xref_edges: list[ParsedEdge]
) -> list[ParsedEdge]:
    """Jede I/O-Kante ersetzt genau eine gleiche Xref-Kante (Typ, Quelle, Ziel, Zeile).

    Seit der Zugriffsrichtung (READS/WRITES) melden xref.scan() und io.scan() denselben
    Operanden eines WRITE/READ-Statements beide. Die I/O-Kante ist die genauere und
    uebernimmt die zusaetzlichen Xref-Metadaten (operand_role, control_context, ...).
    Mehrfach vorkommende gleiche Referenzen auf einer Zeile bleiben erhalten, weil je
    I/O-Kante nur ein Xref-Treffer verbraucht wird.
    """

    def key(edge: ParsedEdge) -> tuple:
        return (edge.type, edge.src_name, edge.dst_name, edge.src_start_line)

    pending: dict[tuple, list[ParsedEdge]] = {}
    for edge in xref_edges:
        pending.setdefault(key(edge), []).append(edge)
    consumed: set[int] = set()
    for io_edge in io_edges:
        matches = pending.get(key(io_edge))
        if not matches:
            continue
        twin = matches.pop(0)
        consumed.add(id(twin))
        for meta_key, value in (twin.meta or {}).items():
            io_edge.meta.setdefault(meta_key, value)
    return [edge for edge in xref_edges if id(edge) not in consumed]


def _nested_program_ranges(
    program: CobolProgram, programs: list[CobolProgram]
) -> list[tuple[int, int]]:
    """Zeilenbereiche der in `program` verschachtelten Programme (beliebig tief)."""
    path = f"{program.parent_name}.{program.name}" if program.parent_name else program.name
    return [
        (other.start_line, other.end_line)
        for other in programs
        if other.parent_name
        and (other.parent_name == path or other.parent_name.startswith(path + "."))
    ]


def _head_chunks(
    program: CobolProgram,
    source_lines: list[str],
    source_format: SourceFormat,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
) -> list[Chunk]:
    """Chunks für den Bereich vor dem ersten Absatz; kein `fallback`, die Struktur ist vollständig erkannt."""
    if not program.paragraphs:
        return []
    head_start = program.start_line
    head_end = min(paragraph.start_line for paragraph in program.paragraphs) - 1
    # Die Überschrift der PROCEDURE DIVISION gehört zu den Absätzen, nicht zum Kopf.
    proc_div = next((d for d in program.divisions if d.name == "PROCEDURE"), None)
    if proc_div is not None:
        head_end = min(head_end, proc_div.start_line - 1)
    if head_end < head_start or not any(
        _is_code_line(source_lines[ln - 1], source_format)
        for ln in range(head_start, head_end + 1)
        if ln - 1 < len(source_lines)
    ):
        return []
    return [
        Chunk(
            content=content,
            start_line=start_line,
            end_line=end_line,
            meta={"program": program.name, "format": source_format, "division": "declarations"},
        )
        for content, start_line, end_line in _pack_whole_file(
            source_lines, chunk_size, (head_start, head_end)
        )
    ]


def _collect_uncovered_chunks(
    program: CobolProgram,
    program_chunks: list[Chunk],
    source_lines: list[str],
    source_format: SourceFormat,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    nested_ranges: list[tuple[int, int]] | None = None,
) -> list[Chunk]:
    """O-359: Codebereiche, die kein Paragraphenchunk abdeckt (Lücken zwischen Paragraphen, Rest nach dem letzten).

    Nicht als Lücke zählen: Zeilen verschachtelter Programme (sie haben eigene Chunks), Section-Kopfzeilen der
    PROCEDURE DIVISION und ein allein stehendes END PROGRAM."""
    if not program.paragraphs or not program_chunks:
        return []

    skipped: set[int] = set()
    for first, last in nested_ranges or ():
        skipped.update(range(first, last + 1))
    section_heads = {s.start_line for s in program.sections if s.division == "PROCEDURE"}

    def meaningful(line_no: int) -> bool:
        if line_no in section_heads or not 0 < line_no <= len(source_lines):
            return False
        line = source_lines[line_no - 1]
        return _is_code_line(line, source_format) and not line.strip().upper().startswith(
            "END PROGRAM"
        )

    def chunks_for(first: int, last: int) -> list[Chunk]:
        found: list[Chunk] = []
        run_start = None
        for line_no in range(first, last + 2):
            inside = line_no <= last and line_no not in skipped
            if inside and run_start is None:
                run_start = line_no
            if not inside and run_start is not None:
                run_end = line_no - 1
                if any(meaningful(ln) for ln in range(run_start, run_end + 1)):
                    for content, s, e in _pack_whole_file(
                        source_lines, chunk_size, (run_start, run_end)
                    ):
                        found.append(
                            Chunk(
                                content=content,
                                start_line=s,
                                end_line=e,
                                meta={
                                    "program": program.name,
                                    "format": source_format,
                                    "fallback": True,
                                    "partial": True,
                                    "unstructured": True,
                                },
                            )
                        )
                run_start = None
        return found

    uncovered: list[Chunk] = []
    sorted_paras = sorted(program.paragraphs, key=lambda p: p.start_line)
    for before, after in zip(sorted_paras, sorted_paras[1:]):
        if before.end_line + 1 <= after.start_line - 1:
            uncovered.extend(chunks_for(before.end_line + 1, after.start_line - 1))

    max_chunk_end = max(c.end_line for c in program_chunks)
    proc_div = next((d for d in program.divisions if d.name == "PROCEDURE"), None)
    tail_limit = max(program.end_line, proc_div.end_line if proc_div else 0)
    if tail_limit > max_chunk_end:
        uncovered.extend(chunks_for(max_chunk_end + 1, tail_limit))
    return uncovered


_PROCEDURE_COPYBOOK_VERBS = {
    "CALL",
    "PERFORM",
    "MOVE",
    "GO",
    "GOTO",
    "COMPUTE",
    "ADD",
    "SUBTRACT",
    "MULTIPLY",
    "DIVIDE",
    "DISPLAY",
    "ACCEPT",
    "STOP",
    "GOBACK",
    "EXIT",
    "IF",
    "EVALUATE",
    "INITIALIZE",
    "STRING",
    "UNSTRING",
    "INSPECT",
    "SEARCH",
    "READ",
    "WRITE",
    "REWRITE",
    "OPEN",
    "CLOSE",
    "DELETE",
    "START",
    "ALTER",
    "CONTINUE",
    "NEXT",
    "SET",
}


def _has_word_sequence(tokens: list[lexer_mod.Token], first: str, second: str) -> bool:
    for prev, tok in zip(tokens, tokens[1:]):
        if (
            prev.kind == "WORD"
            and tok.kind == "WORD"
            and prev.value.upper() == first
            and tok.value.upper() == second
        ):
            return True
    return False


def _is_procedure_copybook(
    text: str, tokens: list[lexer_mod.Token], embedded_blocks: list[embedded_mod.EmbeddedBlock]
) -> bool:
    # Kommentare (``*Procedure Division Copybook ...``) zählen nicht: geprüft
    # wird auf den Token-Strom, der Kommentarzeilen nicht enthält.
    if _has_word_sequence(tokens, "PROCEDURE", "DIVISION"):
        return True
    if _has_word_sequence(tokens, "DATA", "DIVISION") or _has_word_sequence(
        tokens, "WORKING-STORAGE", "SECTION"
    ):
        return False

    first_tok = None
    for t in tokens:
        if t.kind in ("NUMBER", "WORD"):
            first_tok = t
            break

    if first_tok is not None:
        if first_tok.kind == "NUMBER":
            val = first_tok.value
            if val.isdigit() and (1 <= int(val) <= 49 or int(val) in (66, 77, 88)):
                return False
        if first_tok.kind == "WORD" and first_tok.value.upper() in ("FD", "SD", "RD"):
            return False

    for t in tokens:
        if t.kind == "WORD" and t.value.upper() in _PROCEDURE_COPYBOOK_VERBS:
            return True

    for blk in embedded_blocks:
        if blk.dialect.upper() == "CICS":
            return True
        if blk.dialect.upper() == "SQL":
            upper_content = blk.content.upper()
            if any(kw in upper_content for kw in ("SELECT", "INSERT", "UPDATE", "DELETE")):
                return True

    return False


def parse_copybook(
    text: str,
    path: str,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    copybook_index: CopybookIndex | None = None,
    profile: BuildProfile | None = None,
) -> ParseResult:
    """F-022/E-2: eine Copybook-Datei als eigenständige Entity mit eigenen
    data_item-Kindern parsen - eigene Zeilennummern, NIE in den Programmtext
    expandiert (CLAUDE.md „Zeilennummern sind heilig"). Analog zu
    parse_program(), aber ohne IDENTIFICATION/PROCEDURE DIVISION: ein
    Copybook ist laut COBOL-Grammatik reine Datenbeschreibung, meist ohne
    jeden DIVISION-Header. data_division.parse() braucht dennoch ein
    CobolProgram mit einer DATA-Division, um deren Zeilenbereich zu kennen -
    hier synthetisch über die gesamte Datei aufgespannt.

    O-364: Unterstützt auch ausführbare (Procedure-) Copybooks, die Paragraphen,
    CALL/PERFORM/MOVE-Anweisungen oder EXEC SQL/CICS-Blöcke enthalten.

    name (= Entity-Typ "copybook") ist der Dateiname ohne Endung, uppercased
    - das ist der Bezeichner, über den COPY-Statements ihn referenzieren
    (copybook.py löst genauso auf, siehe CopybookIndex)."""
    errors: list[str] = []

    source_format, profile_diagnostics = _determine_source_format(text, profile)
    logical_lines = source_format_mod.split_logical_lines(
        text,
        source_format,
        profile.source_columns if profile is not None else None,
        profile.debug_mode if profile is not None else False,
    )
    logical_lines = conditional_mod.apply(
        logical_lines, profile.defines if profile is not None else {}
    )
    logical_lines = replace_mod.apply(logical_lines)  # O-136, siehe parse_program()
    masked_lines, embedded_blocks = embedded_mod.mask(logical_lines)
    tokens = lexer_mod.tokenize(masked_lines)
    lexer_diagnostics = lexer_mod.diagnostics(
        tokens, profile.literal_delimiter if profile is not None else "both"
    )

    name = _copybook_name(path)
    source_lines = text.splitlines()

    if not tokens:
        errors.append("Keine Tokens gefunden - leere oder nicht lesbare Copybook-Datei.")
        return ParseResult(
            program_name=name,
            path=path,
            source_format=source_format,
            variant_key=variant_key(profile),
            errors=errors,
            diagnostics=profile_diagnostics + lexer_diagnostics,
        )

    start_line = tokens[0].phys_line
    end_line = tokens[-1].phys_line
    is_procedure = _is_procedure_copybook(text, tokens, embedded_blocks)

    if is_procedure:
        synthetic = CobolProgram(
            name=name,
            start_line=start_line,
            end_line=end_line,
            divisions=[Division("PROCEDURE", start_line, end_line)],
        )
        if _has_word_sequence(tokens, "PROCEDURE", "DIVISION"):
            header = "IDENTIFICATION DIVISION. PROGRAM-ID. ANTLR-COPYBOOK-WRAPPER."
        else:
            header = (
                "IDENTIFICATION DIVISION. PROGRAM-ID. ANTLR-COPYBOOK-WRAPPER. PROCEDURE DIVISION."
            )
        tree, source_text, diags = antlr_bridge.build_tree(masked_lines, header, True)
        visitor = divisions_mod._StructureVisitor(source_text)
        visitor.visit(tree)
        if visitor.programs:
            synthetic.paragraphs = visitor.programs[0].paragraphs
            synthetic.sections = visitor.programs[0].sections

        proc_edges, proc_errors = procedure_mod.scan(synthetic, tokens, masked_lines)
        errors.extend(proc_errors)
        sql_blocks, sql_edges, sql_errors = sql_mod.scan(synthetic, embedded_blocks, items=[])
        errors.extend(sql_errors)
        exec_blocks, exec_edges, exec_errors = exec_mod.scan(synthetic, embedded_blocks)
        errors.extend(exec_errors)
        xref_edges, xref_errors = xref_mod.scan(synthetic, tokens, items=[])
        errors.extend(xref_errors)
        copy_edges, copy_errors = copybook_mod.scan(
            synthetic,
            tokens,
            copybook_index,
            search_order=profile.copy_search_order if profile is not None else (),
        )
        errors.extend(copy_errors)

        all_edges = [*copy_edges, *proc_edges, *sql_edges, *exec_edges, *xref_edges]

        entities = [
            Entity(
                type="copybook",
                name=name,
                start_line=start_line,
                end_line=end_line,
                qualified_name=name,
                parent_qualified_name=None,
            )
        ]
        used_qnames = {name}
        for sec in synthetic.sections:
            qname = f"{name}.{sec.name}"
            used_qnames.add(qname)
            entities.append(
                Entity(
                    type="section",
                    name=sec.name,
                    start_line=sec.start_line,
                    end_line=sec.end_line,
                    parent_name=name,
                    qualified_name=qname,
                    parent_qualified_name=name,
                )
            )
        for p in synthetic.paragraphs:
            parent_qname = f"{name}.{p.section}" if p.section else name
            qname = f"{parent_qname}.{p.name}"
            used_qnames.add(qname)
            entities.append(
                Entity(
                    type="paragraph",
                    name=p.name,
                    start_line=p.start_line,
                    end_line=p.end_line,
                    parent_name=p.section or name,
                    qualified_name=qname,
                    parent_qualified_name=parent_qname,
                )
            )
        for sb in sql_blocks:
            entities.append(
                Entity(
                    type="sql_block",
                    name=sb.name,
                    start_line=sb.start_line,
                    end_line=sb.end_line,
                    parent_name=name,
                    qualified_name=f"{name}.{sb.name}",
                    parent_qualified_name=name,
                    meta={"statement_type": sb.statement_type, "tables": sb.tables},
                )
            )
            entities.extend(_declared_table_entities(name, sb))
        for eb in exec_blocks:
            entities.append(
                Entity(
                    type="exec_block",
                    name=eb.name,
                    start_line=eb.start_line,
                    end_line=eb.end_line,
                    parent_name=name,
                    qualified_name=f"{name}.{eb.name}",
                    parent_qualified_name=name,
                    meta={"dialect": eb.dialect, "operation": eb.operation},
                )
            )
        diagnostics_list = diags
    else:
        synthetic = CobolProgram(
            name=name,
            start_line=start_line,
            end_line=end_line,
            divisions=[Division("DATA", start_line, end_line)],
        )

        items, file_descriptors, dd_errors, dd_diagnostics = data_division_mod.parse(
            synthetic, masked_lines
        )
        errors.extend(dd_errors)
        copy_edges, copy_errors = copybook_mod.scan(
            synthetic,
            tokens,
            copybook_index,
            search_order=profile.copy_search_order if profile is not None else (),
        )
        errors.extend(copy_errors)
        sql_blocks, sql_edges, sql_errors = sql_mod.scan(synthetic, embedded_blocks, items=items)
        errors.extend(sql_errors)
        exec_blocks, exec_edges, exec_errors = exec_mod.scan(synthetic, embedded_blocks)
        errors.extend(exec_errors)

        all_edges = [*copy_edges, *sql_edges, *exec_edges]

        entities = [
            Entity(
                type="copybook",
                name=name,
                start_line=start_line,
                end_line=end_line,
                qualified_name=name,
                parent_qualified_name=None,
            )
        ]
        used_qnames = {name}
        entities.extend(
            _build_field_entities(name, items, file_descriptors, used_qnames=used_qnames)
        )
        for sb in sql_blocks:
            entities.append(
                Entity(
                    type="sql_block",
                    name=sb.name,
                    start_line=sb.start_line,
                    end_line=sb.end_line,
                    parent_name=name,
                    qualified_name=f"{name}.{sb.name}",
                    parent_qualified_name=name,
                    meta={"statement_type": sb.statement_type, "tables": sb.tables},
                )
            )
            entities.extend(_declared_table_entities(name, sb))
        for eb in exec_blocks:
            entities.append(
                Entity(
                    type="exec_block",
                    name=eb.name,
                    start_line=eb.start_line,
                    end_line=eb.end_line,
                    parent_name=name,
                    qualified_name=f"{name}.{eb.name}",
                    parent_qualified_name=name,
                    meta={"dialect": eb.dialect, "operation": eb.operation},
                )
            )
        diagnostics_list = dd_diagnostics

    chunks = [
        Chunk(
            content=content,
            start_line=s,
            end_line=e,
            meta={"copybook": name, "format": source_format},
        )
        for content, s, e in _pack_whole_file(source_lines, chunk_size)
    ]

    result = ParseResult(
        program_name=name,
        path=path,
        source_format=source_format,
        variant_key=variant_key(profile),
        entities=entities,
        edges=all_edges,
        chunks=chunks,
        errors=errors,
        diagnostics=profile_diagnostics
        + lexer_diagnostics
        + antlr_bridge.consolidate_diagnostics(diagnostics_list),
    )
    _attach_source_evidence(result, profile, logical_lines)
    return result


def _attach_source_evidence(
    result: ParseResult, profile: BuildProfile | None, logical_lines: list
) -> None:
    """Macht Herkunft/Variante auf Entity, Kante und Chat-Chunk identisch sichtbar."""
    for entity in result.entities:
        entity.meta = {
            **entity.meta,
            "evidence": source_evidence(
                path=result.path,
                start_line=entity.start_line,
                end_line=entity.end_line,
                profile=profile,
            ),
        }
    for edge in result.edges:
        condition = next(
            (
                line.condition
                for line in logical_lines
                if line.phys_start_line <= edge.src_start_line <= line.phys_end_line
            ),
            None,
        )
        edge.meta = {
            **edge.meta,
            "evidence": source_evidence(
                path=result.path,
                start_line=edge.src_start_line,
                end_line=edge.src_end_line,
                profile=profile,
            ),
        }
        edge.meta["evidence"]["condition"] = condition
        if condition:
            edge.meta["condition"] = condition
    for chunk in result.chunks:
        chunk.meta = {
            **chunk.meta,
            "evidence": source_evidence(
                path=result.path,
                start_line=chunk.start_line,
                end_line=chunk.end_line,
                profile=profile,
            ),
        }


def _copybook_name(path: str) -> str:
    stem = os.path.basename(path).partition(".")[0]
    return canonical_identifier(stem)
