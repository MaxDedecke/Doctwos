"""BS2000-Prozeduren und ENTER-Jobs (SDF, SDF-P, ältere ISP-Kommandos) als Job-Steuerung.

BS2000 kennt keine JCL, aber dieselben Fakten: Ein Job oder eine Prozedur startet Programme, ruft Prozeduren auf
und kettet Dateien an Linknamen. Diese Fakten landen in denselben Bausteinen wie MVS-JCL (``jcl_job``,
``jcl_proc``, ``jcl_step``, ``jcl_dataset``; ``meta.dialect = "bs2000"``), damit Ablauf-View, Beweispaket und die
Zuordnung ``SELECT … ASSIGN TO linkname`` → Datei (``core/dataset_assignment.py``) ohne eigenen Code greifen.

Gelesen werden nur Kommandozeilen (``/``); Zeilen ohne ``/`` sind Eingabedaten eines Programms. Kommandos und
Operanden dürfen wie in SDF abgekürzt sein (``/START-EXE``, ``LIB=``, ``ELEM=``). Ein Dateilink gilt für die Task bis
``/REMOVE-FILE-LINK``; jeder Programmstart bekommt deshalb alle bis dahin gesetzten Links als DD-Gegenstück.
Ablaufsteuerung (``/IF``, ``/SKIP-COMMANDS``) und Variablen (``&(NAME)``) werden nicht ausgewertet; ein Ziel aus
einer Variablen bleibt ``dynamic``.
"""

from __future__ import annotations

import re
from pathlib import PurePosixPath

from code_parser import CodeParser
from core.model import Chunk, Entity, ParseResult, ParsedEdge

DIALECT = "bs2000"

_PROGRAM_STARTS = (
    "START-EXECUTABLE-PROGRAM",
    "START-PROGRAM",
    "LOAD-EXECUTABLE-PROGRAM",
    "LOAD-PROGRAM",
)
_PROCEDURE_CALLS = {
    "CALL-PROCEDURE": "jcl_proc",
    "INCLUDE-PROCEDURE": "jcl_proc",
    "ENTER-PROCEDURE": "jcl_proc",
    "ENTER-JOB": "jcl_job",
    "DO": "jcl_proc",
}
_FILE_COMMANDS = (
    "CREATE-FILE",
    "DELETE-FILE",
    "COPY-FILE",
    "MODIFY-FILE-ATTRIBUTES",
    "IMPORT-FILE",
    "EXPORT-FILE",
)
_COMMANDS = (
    *_PROGRAM_STARTS,
    *[name for name in _PROCEDURE_CALLS if name != "DO"],
    "ADD-FILE-LINK",
    "SET-FILE-LINK",
    "REMOVE-FILE-LINK",
    "ASSIGN-SYSDTA",
    "ASSIGN-SYSLST",
    "ASSIGN-SYSOUT",
    *_FILE_COMMANDS,
    "SET-PROCEDURE-OPTIONS",
    "BEGIN-PROCEDURE",
    "END-PROCEDURE",
    "EXIT-PROCEDURE",
    "SET-LOGON-PARAMETERS",
    "LOGON",
    "LOGOFF",
    "EXIT-JOB",
    "REMARK",
    "SKIP-COMMANDS",
)
# ISP-Kommandos (vor SDF): nur in voller Schreibweise.
_ISP_COMMANDS = frozenset({"EXEC", "FILE", "DO", "SYSFILE", "PROC", "ENDP", "STEP", "REL"})
# Erster Positionsoperand je Kommando.
_POSITIONAL = {
    "START-EXECUTABLE-PROGRAM": ("FROM-FILE",),
    "START-PROGRAM": ("FROM-FILE",),
    "LOAD-EXECUTABLE-PROGRAM": ("FROM-FILE",),
    "LOAD-PROGRAM": ("FROM-FILE",),
    "CALL-PROCEDURE": ("FROM-FILE",),
    "INCLUDE-PROCEDURE": ("FROM-FILE",),
    "ENTER-PROCEDURE": ("FROM-FILE",),
    "ENTER-JOB": ("FROM-FILE",),
    "ADD-FILE-LINK": ("LINK-NAME", "FILE-NAME"),
    "SET-FILE-LINK": ("LINK-NAME", "FILE-NAME"),
    "REMOVE-FILE-LINK": ("LINK-NAME",),
    "ASSIGN-SYSDTA": ("TO",),
    "ASSIGN-SYSLST": ("TO",),
    "ASSIGN-SYSOUT": ("TO",),
    "CREATE-FILE": ("FILE-NAME",),
    "DELETE-FILE": ("FILE-NAME",),
    "MODIFY-FILE-ATTRIBUTES": ("FILE-NAME",),
    "COPY-FILE": ("FROM-FILE", "TO-FILE"),
    "IMPORT-FILE": ("FILE-NAME",),
    "EXPORT-FILE": ("FILE-NAME",),
    "EXEC": ("FROM-FILE",),
    "DO": ("FROM-FILE",),
    "FILE": ("FILE-NAME",),
}
_KEYWORDS = (
    "FROM-FILE",
    "TO-FILE",
    "LINK-NAME",
    "FILE-NAME",
    "TO",
    "LIBRARY",
    "ELEMENT-OR-SYMBOL",
    "ELEMENT",
    "TYPE",
    "OPEN",
    "LINK",
    "OPEN-MODE",
)
_SYSTEM_FILES = frozenset(
    {"*DUMMY", "*PRIMARY", "*SYSCMD", "*NONE", "*SYSLST", "*SYSOUT", "*STD", "*DEFAULT"}
)
_INPUT_OPEN = frozenset({"INPUT", "REVERSE", "INPUT-REVERSE"})
_OUTPUT_OPEN = frozenset({"OUTPUT", "EXTEND", "OUTIN"})

_SDF_COMMAND = re.compile(
    r"(?im)^/\s*(?:\.[A-Z0-9$#@-]+\s+)?(?:"
    r"START-EXE|START-PROG|STA-EXE|STA-PROG|LOAD-EXE|ADD-FILE-L|SET-FILE-L|CALL-PROC|INCLUDE-PROC|ENTER-JOB|"
    r"ENTER-PROC|ASSIGN-SYS|SET-PROC|BEGIN-PROC|SET-LOGON|LOGON|LOGOFF|EXIT-JOB|REMARK|REMOVE-FILE-L|"
    r"CREATE-FILE|DELETE-FILE|COPY-FILE|SKIP-COMMANDS|EXEC\b|FILE\b|SYSFILE\b|DO\b|STEP\b)"
)


# MVS-JCL-Anweisung; ``//``-Zeilen in BS2000 sind dagegen Anweisungen an ein gestartetes Programm (``//END``).
MVS_JCL_STATEMENT = re.compile(r"(?im)^//[A-Z0-9$#@.]*\s+(?:JOB|EXEC|DD|PROC)(?:\s|,|$)")


def looks_like_bs2000_procedure(text: str) -> bool:
    """Mindestens drei Kommandos, die Hälfte der Zeilen beginnt mit ``/`` und keine MVS-JCL-Anweisung."""
    head = text[:8192]
    lines = [line for line in head.splitlines() if line.strip()]
    if not lines or MVS_JCL_STATEMENT.search(head):
        return False
    commands = sum(1 for line in lines if line.startswith("/"))
    return commands * 2 >= len(lines) and len(_SDF_COMMAND.findall(head)) >= 3


def _commands(source: str):
    """Logische Kommandos mit Label und physischer Start-/Endzeile. Fortsetzung: ``-`` am Zeilenende."""
    current: dict | None = None
    for line_number, raw in enumerate(source.splitlines(), 1):
        if not raw.startswith("/") or raw.startswith("//"):
            if current is not None:
                yield current
                current = None
            continue
        text = _strip_comments(raw[1:]).rstrip()
        if current is None:
            label = None
            stripped = text.lstrip()
            if stripped.startswith("."):
                label, _, stripped = stripped[1:].partition(" ")
            current = {
                "label": label or None,
                "text": "",
                "line": line_number,
                "end_line": line_number,
            }
            text = stripped
        current["end_line"] = line_number
        continues = text.endswith("-") and not text.endswith("--")
        current["text"] += text[:-1] if continues else text
        if not continues:
            yield current
            current = None
    if current is not None:
        yield current


def _strip_comments(text: str) -> str:
    """SDF-Kommentare stehen zwischen ``"`` – außerhalb von ``'…'``-Literalen."""
    result = []
    quote = comment = False
    for char in text:
        if char == "'" and not comment:
            quote = not quote
        elif char == '"' and not quote:
            comment = not comment
            continue
        if not comment:
            result.append(char)
    return "".join(result)


def _canonical(word: str, candidates) -> str | None:
    """SDF-Abkürzung: jeder Teil zwischen Bindestrichen ist ein Präfix des vollen Teils, Rest darf fehlen."""
    word = word.upper()
    if word in candidates:
        return word
    parts = word.split("-")
    for candidate in candidates:
        full = candidate.split("-")
        if len(parts) <= len(full) and all(
            full[i].startswith(part) for i, part in enumerate(parts)
        ):
            return candidate
    return None


def _split(text: str) -> list[str]:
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


def _operands(text: str, command: str) -> dict[str, str]:
    values: dict[str, str] = {}
    positional = list(_POSITIONAL.get(command, ()))
    for part in _split(text):
        key, sep, value = part.partition("=")
        if sep and re.fullmatch(r"[A-Za-z][A-Za-z0-9-]*", key.strip()):
            name = _canonical(key.strip(), _KEYWORDS) or key.strip().upper()
            values[name] = value.strip()
        elif positional:
            values.setdefault(positional.pop(0), part)
    return values


def _unwrap(value: str) -> tuple[str | None, dict[str, str], list[str]]:
    """``*LIB-ELEM(LIB=X,ELEM=Y)`` → (``*LIB-ELEM``, Schlüsselwerte, Positionswerte)."""
    match = re.fullmatch(r"\s*(\*[A-Z-]+)\s*\((.*)\)\s*", value, re.I | re.S)
    if not match:
        return None, {}, []
    keywords: dict[str, str] = {}
    positional: list[str] = []
    for part in _split(match.group(2)):
        key, sep, inner = part.partition("=")
        if sep:
            keywords[_canonical(key.strip(), _KEYWORDS) or key.strip().upper()] = inner.strip()
        else:
            positional.append(part)
    return match.group(1).upper(), keywords, positional


def _element(value: str | None) -> tuple[str | None, str | None, str]:
    """Programm- oder Prozedurname, Bibliothek und Herkunft (``library_element`` oder ``file``)."""
    if not value:
        return None, None, "none"
    value = value.strip()
    if value.startswith("(") and value.endswith(")"):  # ISP: /EXEC (ELEMENT,BIBLIOTHEK)
        inner = _split(value[1:-1])
        return (
            (_bare(inner[0]) if inner else None),
            (inner[1] if len(inner) > 1 else None),
            "library_element",
        )
    wrapper, keywords, positional = _unwrap(value)
    if wrapper is not None:
        library = keywords.get("LIBRARY") or (positional[0] if positional else None)
        element = (
            keywords.get("ELEMENT-OR-SYMBOL")
            or keywords.get("ELEMENT")
            or (positional[1] if len(positional) > 1 else None)
        )
        return (_bare(element) if element else None), library, "library_element"
    return _file_basename(value), None, "file"


def _bare(element: str) -> str:
    """Elementname ohne Versionsangabe ``NAME(VERSION=…)`` und ohne Apostrophe; Variablen bleiben ganz."""
    element = element.strip().strip("'")
    if element.startswith("&"):
        return element.upper()
    return element.split("(", 1)[0].strip().upper()


def _file_basename(name: str) -> str:
    """Dateiname ohne Katalog (``:CAT:``) und Benutzerkennung (``$USER.``)."""
    name = name.strip().strip("'")
    name = re.sub(r"^:[A-Z0-9]+:", "", name, flags=re.I)
    if name.startswith("$"):
        name = name.split(".", 1)[1] if "." in name else name[1:]
    return name.upper()


def _dynamic(value: str | None) -> bool:
    return bool(value) and "&" in value


def container_name(path: str) -> str:
    """Prozedurname aus dem Dateinamen: bekannte Endungen weg, sonst der volle Name (``P.NACHTLAUF``)."""
    name = PurePosixPath(path).name
    stem, dot, extension = name.rpartition(".")
    if dot and extension.lower() in {"sdf", "sdfp", "proc", "prc", "jcl", "enter", "txt", "cmd"}:
        name = stem
    return name.upper()


def parse_bs2000_procedure(source: str, path: str) -> ParseResult:
    normalized = PurePosixPath(path.replace("\\", "/")).as_posix()
    filename = PurePosixPath(normalized).name
    common = {"language": "jcl", "dialect": DIALECT}
    file_root = Entity(
        type="jcl_file",
        name=filename,
        start_line=1,
        end_line=max(1, len(source.splitlines())),
        qualified_name=normalized,
        meta={**common, "is_file_root": True},
    )
    commands = list(_commands(source))
    is_job = any(
        _canonical(cmd["text"].split(" ", 1)[0].split(",", 1)[0], ("LOGON", "SET-LOGON-PARAMETERS"))
        for cmd in commands
        if cmd["text"].strip()
    )
    container_type = "jcl_job" if is_job else "jcl_proc"
    name = container_name(normalized)
    container = Entity(
        type=container_type,
        name=name,
        start_line=commands[0]["line"] if commands else 1,
        end_line=commands[-1]["end_line"] if commands else 1,
        parent_name=filename,
        parent_qualified_name=normalized,
        qualified_name=f"{normalized}::{'job' if is_job else 'proc'}:{name}",
        meta={**common, "implicit": True},
    )
    entities = [file_root, container]
    edges: list[ParsedEdge] = []
    datasets: dict[str, Entity] = {}
    links: dict[str, tuple[str, dict]] = {}
    step_names: dict[str, int] = {}
    step_order = 0

    def dataset_entity(file_name: str, line: int, end_line: int) -> Entity:
        key = file_name.upper()
        entity = datasets.get(key)
        if entity is None:
            entity = Entity(
                type="jcl_dataset",
                name=file_name,
                start_line=line,
                end_line=end_line,
                parent_name=filename,
                parent_qualified_name=normalized,
                qualified_name=f"{normalized}::dataset:{key}",
                meta={
                    **common,
                    "dataset_name": file_name,
                    "file_basename": _file_basename(file_name),
                    "dynamic": _dynamic(file_name),
                },
            )
            datasets[key] = entity
            entities.append(entity)
        return entity

    def file_edge(
        owner: Entity,
        file_name: str,
        link: str | None,
        open_mode: str | None,
        line,
        end_line,
        scope,
    ):
        dataset = dataset_entity(file_name, line, end_line)
        mode = (open_mode or "").upper() or None
        if mode in _INPUT_OPEN:
            edge_type, basis = "READS", f"OPEN={mode} declares input"
        elif mode in _OUTPUT_OPEN:
            edge_type, basis = "WRITES", f"OPEN={mode} declares output"
        else:
            edge_type, basis = "USES_DATASET", "the file link does not declare the open mode"
        dynamic = _dynamic(file_name)
        edges.append(
            ParsedEdge(
                type=edge_type,
                src_name=owner.qualified_name or owner.name,
                dst_name=file_name,
                resolution="dynamic" if dynamic else "resolved",
                src_start_line=line,
                src_end_line=end_line,
                meta={
                    **common,
                    "ddname": link,
                    "dd_scope": scope,
                    "disposition": mode,
                    "access_certainty": "certain" if edge_type == "USES_DATASET" else "possible",
                    "access_basis": basis,
                    "target_qualified_name": None if dynamic else dataset.qualified_name,
                    "target_entity_type": "jcl_dataset",
                },
            )
        )

    def make_step(label: str | None, line: int, end_line: int, meta: dict) -> Entity:
        nonlocal step_order
        step_order += 1
        base = label or f"STEP-{step_order}"
        step_names[base.upper()] = step_names.get(base.upper(), 0) + 1
        unique = base if step_names[base.upper()] == 1 else f"{base}#{step_names[base.upper()]}"
        step = Entity(
            type="jcl_step",
            name=unique,
            start_line=line,
            end_line=end_line,
            parent_name=container.name,
            parent_qualified_name=container.qualified_name,
            qualified_name=f"{container.qualified_name}::step:{unique}",
            meta={**common, "step_order": step_order, **meta},
        )
        entities.append(step)
        edges.append(
            ParsedEdge(
                type="CONTAINS",
                src_name=container.qualified_name,
                dst_name=step.name,
                resolution="resolved",
                src_start_line=line,
                src_end_line=end_line,
                meta={
                    **common,
                    "relationship_kind": "job_step",
                    "target_qualified_name": step.qualified_name,
                    "target_entity_type": "jcl_step",
                },
            )
        )
        return step

    def executes(
        step: Entity, target: str, kind: str, target_type: str, dynamic: bool, line, end_line
    ):
        edges.append(
            ParsedEdge(
                type="EXECUTES",
                src_name=step.qualified_name,
                dst_name=target,
                resolution="dynamic" if dynamic else "unresolved",
                src_start_line=line,
                src_end_line=end_line,
                meta={
                    **common,
                    "execution_kind": kind,
                    "target_entity_type": target_type,
                    "target_program_name": target.upper()
                    if kind != "procedure" and not dynamic
                    else None,
                    "target_proc_name": target.upper()
                    if kind == "procedure" and not dynamic
                    else None,
                    "dynamic_target": dynamic,
                },
            )
        )

    for command in commands:
        text = command["text"].strip()
        if not text:
            continue
        word, _, rest = text.partition(" ")
        word, comma, tail = word.partition(",")  # ISP: /FILE NAME,LINK=X ohne Leerzeichen davor
        rest = (tail + " " + rest).strip() if comma else rest.strip()
        upper = word.upper()
        name_of = upper if upper in _ISP_COMMANDS else _canonical(upper, _COMMANDS)
        line, end_line = command["line"], command["end_line"]

        if name_of is None and upper.split("-", 1)[0] in {"START", "STA", "STAR"} and "-" in upper:
            # Dienstprogramm oder Compiler: /START-LMS, /START-SORT, /START-COBOL2000-COMPILER.
            utility = upper.split("-", 1)[1]
            step = make_step(command["label"], line, end_line, {"command": upper, "utility": True})
            executes(step, utility, "utility", "program", False, line, end_line)
            for link, (file_name, link_meta) in links.items():
                file_edge(
                    step,
                    file_name,
                    link,
                    link_meta.get("open"),
                    link_meta["line"],
                    link_meta["end_line"],
                    "task",
                )
            continue
        if name_of is None:
            continue
        values = _operands(rest, name_of)

        if name_of in _PROGRAM_STARTS or name_of == "EXEC":
            source_value = values.get("FROM-FILE")
            target, library, origin = _element(source_value)
            if not target:
                continue
            step = make_step(
                command["label"],
                line,
                end_line,
                {"command": name_of, "library": library, "load_origin": origin},
            )
            executes(step, target, "program", "program", _dynamic(source_value), line, end_line)
            for link, (file_name, link_meta) in links.items():
                file_edge(
                    step,
                    file_name,
                    link,
                    link_meta.get("open"),
                    link_meta["line"],
                    link_meta["end_line"],
                    "task",
                )
        elif name_of in _PROCEDURE_CALLS:
            source_value = values.get("FROM-FILE")
            target, library, origin = _element(source_value)
            if not target:
                continue
            step = make_step(
                command["label"],
                line,
                end_line,
                {"command": name_of, "library": library, "load_origin": origin},
            )
            executes(
                step,
                target,
                "procedure",
                _PROCEDURE_CALLS[name_of],
                _dynamic(source_value),
                line,
                end_line,
            )
        elif name_of in {"ADD-FILE-LINK", "SET-FILE-LINK"} or name_of == "FILE":
            link = values.get("LINK-NAME") or values.get("LINK")
            file_name = values.get("FILE-NAME")
            if not link or not file_name or file_name.upper() in _SYSTEM_FILES:
                continue
            if name_of == "FILE" and file_name.startswith("("):
                continue
            links[link.strip("'").upper()] = (
                file_name.strip("'"),
                {
                    "open": values.get("OPEN") or values.get("OPEN-MODE"),
                    "line": line,
                    "end_line": end_line,
                },
            )
        elif name_of == "REMOVE-FILE-LINK":
            link = (values.get("LINK-NAME") or "").strip("'").upper()
            if link in {"*ALL", "*ALL-LINKS"}:
                links.clear()
            else:
                links.pop(link, None)
        elif name_of in {"ASSIGN-SYSDTA", "ASSIGN-SYSLST", "ASSIGN-SYSOUT"}:
            target = values.get("TO") or ""
            if (
                not target
                or target.upper().split("(", 1)[0] in _SYSTEM_FILES
                or target.startswith("*")
            ):
                continue
            system_file = name_of.split("-", 1)[1]
            links[system_file] = (
                target.strip("'"),
                {
                    "open": "INPUT" if system_file == "SYSDTA" else "OUTPUT",
                    "line": line,
                    "end_line": end_line,
                },
            )
        elif name_of in _FILE_COMMANDS:
            for key, mode in (("FILE-NAME", None), ("FROM-FILE", "INPUT"), ("TO-FILE", "OUTPUT")):
                file_name = values.get(key)
                if not file_name or file_name.startswith("*") or file_name.startswith("("):
                    continue
                if name_of in {"CREATE-FILE"}:
                    mode = "OUTPUT"
                file_edge(container, file_name.strip("'"), None, mode, line, end_line, "job")

    chunks = [
        Chunk(
            content=item["content"],
            start_line=item["start_line"],
            end_line=item["end_line"],
            meta={**common, "symbol_type": "source", **item.get("meta", {})},
        )
        for item in CodeParser("jcl").chunk_file(source)
    ]
    return ParseResult(
        program_name=name,
        path=path,
        source_format="free",
        entities=entities,
        edges=edges,
        chunks=chunks,
    )
