"""openUTM-KDCS-Aufrufe (BS2000, Unix, Windows) als Operationen eines TP-Monitors.

Ein openUTM-Teilprogramm ruft ``CALL "KDCS" USING KCPAC [bereich]``. Welche Operation das ist, steht nicht im
Aufruf, sondern davor im Parameterbereich: ``MOVE MGET TO KCOP`` (Name aus KCOPC oder Literal), ``MOVE "PR" TO
KCOM`` für die Modifikation, ``KCRN`` für Folge-TAC, Ziel, TLS- oder Speichername und ``KCMF`` für das Format.

Gelesen werden nur ``MOVE``-Anweisungen im selben Paragraphen vor dem Aufruf. Wird der Aufruf über einen
gemeinsamen Paragraphen ausgeführt (``PERFORM KDCS-AUFRUF``), bleibt die Operation ``OTHER`` und das Ergebnis
nennt die Operationen, die das Programm überhaupt setzt, als Kandidaten. Das ist bewusst keine Datenflussanalyse.

Ergebnis sind dieselben Bausteine wie bei ``EXEC CICS`` (``ExecBlock`` mit Dialekt ``UTM``): Operation,
Ressourcen, Datenbereiche. Ein Folge-TAC (``PEND PR/PA/SP/FC/KP/RE``) wird zusätzlich als ``STARTS_TAC``-Kante
geführt; der globale Resolver verbindet sie mit dem TAC aus der KDCDEF-Generierung (``parser/utm/kdcdef.py``).
Feld- und Operationsnamen: openUTM-Handbuch „Anwendungen programmieren mit KDCS“, Kapitel KDCS-Aufrufe.
"""

from __future__ import annotations

from dataclasses import dataclass

from .lexer import Token
from .model import CobolProgram, ExecBlock, ExecResource, ParsedEdge
from .names import canonical_identifier

DIALECT = "UTM"
KDCS_ENTRY = "KDCS"

# KCOPC: symbolische Namen der Operationen; SIGN heißt dort SGN.
OPERATIONS = frozenset(
    {
        "APRO",
        "CTRL",
        "DADM",
        "DGET",
        "DPUT",
        "FGET",
        "FPUT",
        "GTDA",
        "INFO",
        "INIT",
        "LPUT",
        "MCOM",
        "MGET",
        "MPUT",
        "PADM",
        "PEND",
        "PGWT",
        "PTDA",
        "QCRE",
        "QREL",
        "RSET",
        "SGET",
        "SIGN",
        "SPUT",
        "SREL",
        "UNLK",
    }
)
_OPERATION_ALIASES = {"SGN": "SIGN"}

# Mitgelieferte COBOL-Copy-Elemente (SYSLIB.UTM.<version>.COB bzw. copy-cobol85).
SYSTEM_COPY_ELEMENTS = frozenset(
    {
        "KCAPROC",
        "KCATC",
        "KCCFC",
        "KCDADC",
        "KCDFC",
        "KCINFC",
        "KCINIC",
        "KCINPC",
        "KCKBC",
        "KCMSGC",
        "KCOPC",
        "KCPAC",
        "KCPADC",
        "KCSGSTC",
    }
)

_TRACKED_FIELDS = frozenset({"KCOP", "KCOM", "KCRN", "KCMF"})
_FIGURATIVE_BLANK = frozenset(
    {"SPACE", "SPACES", "ZERO", "ZEROS", "ZEROES", "LOW-VALUE", "LOW-VALUES"}
)
_STOP_WORDS = frozenset(
    {
        "ACCEPT",
        "ADD",
        "CALL",
        "CLOSE",
        "COMPUTE",
        "CONTINUE",
        "DELETE",
        "DISPLAY",
        "ELSE",
        "END-IF",
        "END-EVALUATE",
        "END-PERFORM",
        "EVALUATE",
        "EXIT",
        "GO",
        "GOBACK",
        "IF",
        "INITIALIZE",
        "MOVE",
        "OPEN",
        "PERFORM",
        "READ",
        "REWRITE",
        "SET",
        "STOP",
        "STRING",
        "THEN",
        "WHEN",
        "WRITE",
    }
)
_USING_SKIP = frozenset({"BY", "REFERENCE", "CONTENT", "VALUE", "ADDRESS", "OF"})

# PEND-Varianten, bei denen KCRN den Folge-TAC nennt.
_PEND_WITH_FOLLOW_UP = frozenset({"PR", "PA", "PS", "SP", "FC", "KP", "RE"})
# Speicherbereich nach Modifikation von SGET/SPUT/SREL.
_STORAGE_KIND = {"GB": "GSSB", "US": "ULS", "LB": "LSSB"}
# Richtung des Datenbereichs (zweiter USING-Operand): openUTM liest ihn oder schreibt hinein.
_AREA_READ = frozenset({"MPUT", "FPUT", "DPUT", "PTDA", "SPUT", "LPUT", "MCOM", "PADM", "DADM"})
_AREA_WRITTEN = frozenset({"MGET", "FGET", "DGET", "GTDA", "SGET", "INFO", "INIT"})


@dataclass(frozen=True)
class _Value:
    text: str | None  # None: Leerzeichen/Null
    dynamic: bool
    line: int


def scan(
    program: CobolProgram, tokens: list[Token], own_range: tuple[int, int] | None = None
) -> tuple[list[ExecBlock], list[ParsedEdge], dict[int, dict]]:
    """Blöcke, Kanten und je Aufrufzeile die Angaben für die ``CALL "KDCS"``-Kante."""
    procedure = next((d for d in program.divisions if d.name == "PROCEDURE"), None)
    if procedure is None:
        return [], [], {}
    low, high = procedure.start_line, procedure.end_line
    if own_range is not None:
        low, high = max(low, own_range[0]), min(high, own_range[1])
    proc_tokens = [t for t in tokens if low <= t.phys_line <= high]

    calls: list[tuple[Token, list[str], dict[str, _Value]]] = []
    operations_set: set[str] = set()
    state: dict[str, _Value] = {}
    paragraph = None
    for index, token in enumerate(proc_tokens):
        current = _paragraph_of(program, token.phys_line)
        if current != paragraph:
            paragraph, state = current, {}
        if token.kind != "WORD":
            continue
        word = canonical_identifier(token.value)
        if word == "MOVE":
            value, targets = _move(proc_tokens, index)
            for target in targets:
                state[target] = value
                if target == "KCOP" and value is not None:
                    operation = _operation(value)
                    if operation:
                        operations_set.add(operation)
        elif word == "CALL" and index + 1 < len(proc_tokens):
            callee = proc_tokens[index + 1]
            if callee.kind == "LITERAL" and _literal(callee.value).upper() == KDCS_ENTRY:
                calls.append((token, _using(proc_tokens, index + 2), dict(state)))

    blocks: list[ExecBlock] = []
    edges: list[ParsedEdge] = []
    call_meta: dict[int, dict] = {}
    for token, operands, values in calls:
        block, block_edges, meta = _call(program, token, operands, values, operations_set)
        blocks.append(block)
        edges.extend(block_edges)
        call_meta[token.phys_line] = meta
    return blocks, edges, call_meta


def _call(program, token, operands, values, operations_set):
    line = token.phys_line
    op_value = values.get("KCOP")
    operation = _operation(op_value) if op_value is not None else None
    modifier_value = values.get("KCOM")
    modifier = (
        modifier_value.text.upper()
        if modifier_value is not None and modifier_value.text and not modifier_value.dynamic
        else None
    )
    name = f"KDCS-CALL@{line}"
    resources = _resources(operation, modifier, values)
    block = ExecBlock(
        name=name,
        dialect=DIALECT,
        operation=operation or "OTHER",
        start_line=line,
        end_line=line,
        resources=resources,
    )
    meta = {
        "invocation_kind": "utm_kdcs",
        "utm_operation": operation,
        "utm_modifier": modifier,
        "operation_basis": "move_in_paragraph" if operation else "not_in_paragraph",
    }
    if operation is None and operations_set:
        meta["operation_candidates"] = sorted(operations_set)
    block.meta = {k: v for k, v in meta.items() if v is not None and k != "invocation_kind"}

    block_qname = f"{program.name}.{name}"
    common = {"program": program.name, "dialect": DIALECT, "language": "cobol"}
    op_name = block.operation
    edges = [
        ParsedEdge(
            type="EXECUTES",
            src_name=block_qname,
            dst_name=op_name,
            resolution="resolved",
            src_start_line=line,
            src_end_line=line,
            scope=program.name,
            meta={**common, "target_qualified_name": f"{block_qname}.{op_name}@{line}"},
        )
    ]
    for resource in resources:
        edges.append(
            ParsedEdge(
                type="USES",
                src_name=block_qname,
                dst_name=resource.name,
                resolution="dynamic" if resource.dynamic else "resolved",
                src_start_line=line,
                src_end_line=line,
                scope=program.name,
                meta={
                    **common,
                    "operation": op_name,
                    "resource_kind": resource.kind,
                    "dynamic": resource.dynamic,
                    "target_qualified_name": (
                        f"{program.name}.EXEC-RESOURCE@{DIALECT}:{resource.kind}:{resource.name}"
                    ),
                },
            )
        )
        if resource.kind == "TAC":
            # Folge-TAC: welches Teilprogramm als Nächstes läuft, sagt erst die KDCDEF-Generierung.
            edges.append(
                ParsedEdge(
                    type="STARTS_TAC",
                    src_name=block_qname,
                    dst_name=resource.name,
                    resolution="dynamic" if resource.dynamic else "unresolved",
                    src_start_line=line,
                    src_end_line=line,
                    meta={**common, "operation": op_name, "modifier": modifier},
                )
            )
    # Der erste Operand ist der Parameterbereich (KCPAC), der zweite der Nachrichten- oder Datenbereich.
    if operation and len(operands) > 1:
        edge_type = (
            "READS" if operation in _AREA_READ else "WRITES" if operation in _AREA_WRITTEN else None
        )
        if edge_type:
            edges.append(
                ParsedEdge(
                    type=edge_type,
                    src_name=block_qname,
                    dst_name=operands[1],
                    resolution="unresolved",
                    src_start_line=line,
                    src_end_line=line,
                    scope=program.name,
                    meta={
                        **common,
                        "operation": operation,
                        "parameter": "USING-2",
                        "operand_role": "input_buffer" if edge_type == "READS" else "output_buffer",
                    },
                )
            )
    return block, edges, meta


def _resources(operation: str | None, modifier: str | None, values: dict[str, _Value]):
    resources: list[ExecResource] = []

    def add(kind: str, value: _Value | None) -> None:
        if value is None or not value.text:
            return
        resources.append(ExecResource(kind=kind, name=value.text, dynamic=value.dynamic))

    if operation in {"MGET", "MPUT", "FPUT", "DPUT", "FGET"}:
        add("FORMAT", values.get("KCMF"))
    kcrn = values.get("KCRN")
    if operation == "PEND" and modifier in _PEND_WITH_FOLLOW_UP:
        add("TAC", kcrn)
    elif operation in {"FPUT", "DPUT", "MCOM"}:
        add("DESTINATION", kcrn)  # LTERM, asynchroner TAC, Queue oder Vorgangs-ID
    elif operation == "APRO":
        add("LTAC", kcrn)
    elif operation in {"GTDA", "PTDA"}:
        add("TLS", kcrn)
    elif operation in {"SGET", "SPUT", "SREL"} and modifier in _STORAGE_KIND:
        add(_STORAGE_KIND[modifier], kcrn)
    elif operation in {"DGET", "QCRE", "QREL"}:
        add("QUEUE", kcrn)
    return resources


def _move(tokens: list[Token], index: int) -> tuple[_Value | None, list[str]]:
    """``MOVE quelle TO ziel...``: nur einfache Quellen (Literal, Name, figurative Konstante)."""
    if index + 2 >= len(tokens):
        return None, []
    source, to = tokens[index + 1], tokens[index + 2]
    if to.kind != "WORD" or canonical_identifier(to.value) != "TO":
        return None, []
    if source.kind == "LITERAL":
        text = _literal(source.value).strip()
        value = _Value(text or None, False, source.phys_line)
    elif source.kind == "WORD":
        word = canonical_identifier(source.value)
        if word in _FIGURATIVE_BLANK:
            value = _Value(None, False, source.phys_line)
        else:
            value = _Value(source.value.upper(), True, source.phys_line)
    elif source.kind == "NUMBER":
        value = _Value(source.value, False, source.phys_line)
    else:
        return None, []
    targets: list[str] = []
    for token in tokens[index + 3 :]:
        if token.kind != "WORD":
            break
        word = canonical_identifier(token.value)
        if word in _STOP_WORDS:
            break
        if word in _TRACKED_FIELDS:
            targets.append(word)
    return value, targets


def _operation(value: _Value) -> str | None:
    """Operation aus einem KCOPC-Namen (``MOVE MGET TO KCOP``) oder einem Literal (``MOVE "MGET" TO KCOP``)."""
    if not value.text:
        return None
    name = _OPERATION_ALIASES.get(value.text.upper(), value.text.upper())
    return name if name in OPERATIONS else None


def _using(tokens: list[Token], index: int) -> list[str]:
    if index >= len(tokens) or canonical_identifier(tokens[index].value) != "USING":
        return []
    operands: list[str] = []
    for token in tokens[index + 1 :]:
        if token.kind != "WORD":
            break
        word = canonical_identifier(token.value)
        if word in _USING_SKIP:
            continue
        if word in _STOP_WORDS or word.startswith("END-") or word in {"RETURNING", "ON", "NOT"}:
            break
        operands.append(token.value.upper())
    return operands


def _literal(value: str) -> str:
    if value[:1] in ("'", '"') and value[-1:] == value[:1]:
        return value[1:-1]
    return value


def _paragraph_of(program: CobolProgram, line: int) -> str | None:
    for paragraph in program.paragraphs:
        if paragraph.start_line <= line <= paragraph.end_line:
            return paragraph.name
    return None
