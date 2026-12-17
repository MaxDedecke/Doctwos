"""Language-neutral roles of entity and edge types (CLAUDE.md, "MCP-Ziel: Antworten in O(1) Schritten").

The evidence blocks of the MCP server (includes, control flow, data origin) never name ``COPY``, ``PERFORM``,
``data_item`` or ``IMPORTS``: they ask this profile which entity types are containers, routines or data, and which
edge types include other units or transfer control. A new language is one entry here plus a parser that follows the
parser contract (``docs/ENTSCHEIDUNGEN.md`` E-15); the server needs no new code for it.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Literal

Role = Literal["container", "routine", "data"]


@dataclass(frozen=True)
class LanguageProfile:
    name: str
    containers: frozenset[str]  # units that hold routines: program, class, job
    routines: frozenset[str]  # units of execution: paragraph, method, step
    data: frozenset[str]  # units that hold values: data item, field, dataset
    control_edges: frozenset[str]  # transfer of control between routines
    include_edges: frozenset[str]  # a unit includes, imports or extends another one
    realization_edges: frozenset[str] = frozenset()  # a unit implements or specializes another one
    # Units another program reaches by name across files and languages: COBOL ``CALL``, CICS ``LINK``/``XCTL``
    # and JCL ``EXEC PGM=`` resolve to any of these types, whichever language defines them.
    callables: frozenset[str] = frozenset()
    # Edge types this language resolves by name across files, with the entity types they may hit.  ``CALL``
    # is absent on purpose: its targets are ``CALLABLE_TYPES`` of every language.
    name_targets: tuple[tuple[str, frozenset[str]], ...] = ()
    # Where a run of a unit starts (call-flow trace, process view).  ``entry_units`` are the containers that stand
    # for an executable unit (default: the callable containers); the run starts at one of their ``entry_routines``
    # (default: all routines), which are also what a bare name usually means.  ``ordered`` languages run their
    # routines in text order from the first one, which is the entry; otherwise it is the direct member
    # ``main_routine`` accepts (name, path, meta), the only member, or the caller chooses.
    entry_units: frozenset[str] = frozenset()
    entry_routines: frozenset[str] = frozenset()
    ordered: bool = True
    main_routine: Callable[[str, str, dict[str, Any]], bool] | None = None
    # Data that only lives inside a routine (parameters, local variables): a bare name rarely means it.
    local_data: frozenset[str] = frozenset()

    @property
    def unit_types(self) -> frozenset[str]:
        return self.entry_units or (self.callables & self.containers)

    @property
    def entry_routine_types(self) -> frozenset[str]:
        return self.entry_routines or self.routines


def _java_main(name: str, path: str, meta: dict[str, Any]) -> bool:
    """``public static void main(String[])``: where a Java program starts."""
    return (
        path.endswith(".java")
        and name == "main"
        and {"public", "static"}.issubset(meta.get("modifiers") or [])
        and meta.get("return_type") == "void"
        and meta.get("parameter_types")
        in (["String[]"], ["java.lang.String[]"], ["String..."], ["java.lang.String..."])
    )


COBOL = LanguageProfile(
    name="cobol",
    containers=frozenset({"program", "cobol_program"}),
    routines=frozenset({"paragraph", "section"}),
    data=frozenset({"data_item", "file_fd", "sql_table"}),
    # ``STARTS_TAC``: openUTM-Folge-TAC (``PEND PR``); das Teilprogramm dahinter nennt die KDCDEF-Generierung.
    control_edges=frozenset({"PERFORM", "CALL", "GOTO", "STARTS_TAC"}),
    include_edges=frozenset({"COPY", "INCLUDES"}),
    callables=frozenset({"program"}),
    name_targets=(("COPY", frozenset({"copybook"})), ("STARTS_TAC", frozenset({"utm_tac"}))),
    # The PROCEDURE DIVISION starts at its first paragraph; sections only group paragraphs.
    entry_units=frozenset({"program", "cobol_program"}),
    entry_routines=frozenset({"paragraph"}),
)
JAVA = LanguageProfile(
    name="java",
    containers=frozenset(
        {"class", "interface", "enum", "record", "annotation_type", "anonymous_class"}
    ),
    routines=frozenset({"method", "constructor", "lambda", "initializer", "endpoint"}),
    data=frozenset({"field", "local_variable", "parameter", "record_component"}),
    control_edges=frozenset({"CALLS", "EXPOSES", "DISPATCHES_TO"}),
    include_edges=frozenset({"IMPORTS", "IMPORTS_MODULE", "EXTENDS", "IMPLEMENTS", "INJECTS"}),
    realization_edges=frozenset({"EXTENDS", "IMPLEMENTS"}),
    entry_units=frozenset({"class", "interface", "enum", "record"}),
    entry_routines=frozenset({"method"}),
    ordered=False,
    main_routine=_java_main,
    local_data=frozenset({"local_variable", "parameter", "record_component"}),
)
JCL = LanguageProfile(
    name="jcl",
    containers=frozenset({"jcl_job", "jcl_proc"}),
    routines=frozenset({"jcl_step"}),
    data=frozenset({"jcl_dataset", "jcl_file"}),
    control_edges=frozenset({"EXECUTES"}),
    include_edges=frozenset(),
)
# openUTM-Generierung (KDCDEF): ein Transaktionscode oder Exit startet ein Teilprogramm (``CALL`` auf das
# Programm); ein LTAC nennt den TAC einer Partneranwendung.
KDCDEF = LanguageProfile(
    name="kdcdef",
    containers=frozenset({"kdcdef_file"}),
    routines=frozenset({"utm_tac", "utm_exit", "utm_ltac"}),
    data=frozenset(),
    control_edges=frozenset({"CALL"}),
    include_edges=frozenset(),
)
BMS = LanguageProfile(
    name="bms",
    containers=frozenset({"bms_mapset", "bms_map"}),
    routines=frozenset(),
    data=frozenset({"bms_field"}),
    control_edges=frozenset(),
    include_edges=frozenset(),
)

# Assembler as one language with dialects (HLASM first; ``meta.dialect``).  Edge names keep their role across
# languages: ``CALL`` leaves the program, ``PERFORM`` is an internal call that returns (``BAL``/``BAS``), ``GOTO``
# is a branch.  A source file is an ``asm_source``; ``COPY`` and macro calls resolve to members by name.
ASSEMBLER = LanguageProfile(
    name="assembler",
    containers=frozenset({"asm_source", "asm_section", "asm_dsect", "asm_macro"}),
    routines=frozenset({"asm_entry", "asm_routine"}),
    data=frozenset({"asm_field"}),
    control_edges=frozenset({"PERFORM", "CALL", "GOTO", "STARTS_TAC"}),
    include_edges=frozenset({"COPY", "USES_MACRO"}),
    callables=frozenset({"asm_section", "asm_entry"}),
    name_targets=(
        ("COPY", frozenset({"asm_source"})),
        ("USES_MACRO", frozenset({"asm_macro"})),
        ("STARTS_TAC", frozenset({"utm_tac"})),  # openUTM-Folge-TAC (BS2000 ``ZCALL KDCS``)
    ),
)

# Database schema from DDL and DCLGEN (Auftrag 11.12.2026): tables and columns are data, a script holds statements.
# Programs reach a table by name across repositories; the server matches name and schema when reading
# (``backend/services/db_schema.py``), so column accesses stay name edges (``READS_COLUMN``/``WRITES_COLUMN``).
SQL = LanguageProfile(
    name="sql",
    containers=frozenset({"sql_script"}),
    routines=frozenset({"sql_statement"}),
    data=frozenset({"db_table", "db_column"}),
    control_edges=frozenset(),
    include_edges=frozenset(),
)

# Job scheduler exports (Control-M, IBM Workload Scheduler, Automic): a flow holds jobs.  Dependencies point back
# to the predecessor (``SCHEDULED_AFTER``) or meet at a named condition (``WAITS_FOR``/``SETS_CONDITION``); a job
# submits a JCL member or script (``SUBMITS``).  The server matches these names when reading
# (``backend/services/job_schedule.py``), like table and column names.
SCHEDULER = LanguageProfile(
    name="scheduler",
    containers=frozenset({"sched_export", "sched_flow"}),
    routines=frozenset({"sched_job"}),
    data=frozenset(),
    control_edges=frozenset(),
    include_edges=frozenset(),
)
SCHEDULE_EDGES = frozenset({"SCHEDULED_AFTER", "WAITS_FOR", "SETS_CONDITION", "SUBMITS", "STARTS"})

# Column access of a statement and the mapping of program objects to tables and columns.
COLUMN_ACCESS_EDGES = frozenset({"READS_COLUMN", "WRITES_COLUMN"})
SCHEMA_MAPPING_EDGES = frozenset({"MAPS_TO_TABLE", "MAPS_TO_COLUMN", "REFERS_TO_TABLE"})

# Use of values and types (reads, writes, dataset use, type use); the "data" kind of the drop view.
DATA_EDGES = frozenset(
    {
        "READS",
        "WRITES",
        "USES",
        "USES_DATASET",
        "ASSIGNED_DATASET",
        "USES_TYPE",
        "INSTANTIATES",
        "USES_MAP",
        *COLUMN_ACCESS_EDGES,
    }
)

# A unit only names another one (import statements); the weakest sign of a dependency between files.
NAMING_EDGES = frozenset({"IMPORTS", "IMPORTS_MODULE"})

PROFILES: tuple[LanguageProfile, ...] = (COBOL, JAVA, JCL, KDCDEF, BMS, ASSEMBLER, SQL, SCHEDULER)

CONTROL_EDGES = frozenset().union(*(profile.control_edges for profile in PROFILES))
INCLUDE_EDGES = frozenset().union(*(profile.include_edges for profile in PROFILES))
REALIZATION_EDGES = frozenset().union(*(profile.realization_edges for profile in PROFILES))
ROUTINE_TYPES = frozenset().union(*(profile.routines for profile in PROFILES))
CONTAINER_TYPES = frozenset().union(*(profile.containers for profile in PROFILES))
DATA_TYPES = frozenset().union(*(profile.data for profile in PROFILES))
CALLABLE_TYPES = frozenset().union(*(profile.callables for profile in PROFILES))
UNIT_TYPES = frozenset().union(*(profile.unit_types for profile in PROFILES))
# Units and routines of the languages that have executable units (COBOL, Java, Assembler): what a call names.
UNIT_ROUTINE_TYPES = UNIT_TYPES.union(
    *(profile.routines | profile.callables for profile in PROFILES if profile.unit_types)
)
LOCAL_DATA_TYPES = frozenset().union(*(profile.local_data for profile in PROFILES))
NAME_EDGE_TYPES = frozenset({"CALL"}).union(
    *({kind for kind, _ in profile.name_targets} for profile in PROFILES)
)
NAME_TARGET_TYPES = CALLABLE_TYPES.union(
    *(types for profile in PROFILES for _, types in profile.name_targets)
)
_BY_NAME = {profile.name: profile for profile in PROFILES}


def profile_named(language: str | None) -> LanguageProfile | None:
    return _BY_NAME.get((language or "").lower())


def name_target_types(edge_type: str, language: str | None) -> frozenset[str]:
    """Entity types a by-name edge of this language may resolve to; edges without language are COBOL's."""
    if edge_type == "CALL":
        return CALLABLE_TYPES
    profile = profile_named(language) or (COBOL if language in (None, "copybook") else None)
    if profile is None:
        return frozenset()
    return next((types for kind, types in profile.name_targets if kind == edge_type), frozenset())


def profile_of(entity_type: str | None) -> LanguageProfile | None:
    for profile in PROFILES:
        if entity_type in profile.containers | profile.routines | profile.data:
            return profile
    return None


def role_of(entity_type: str | None) -> Role | None:
    profile = profile_of(entity_type)
    if profile is None:
        return None
    if entity_type in profile.containers:
        return "container"
    if entity_type in profile.routines:
        return "routine"
    return "data"


def symbol_rank(entity_type: str | None) -> int | None:
    """How likely a bare name means an entity of this type, for languages with executable units: 0 a callable unit
    or an entry routine (program, paragraph, method, Assembler section), 1 another unit or routine, 2 data;
    ``None`` for local data and types outside these languages (no preference)."""
    profile = profile_of(entity_type)
    if profile is None or not profile.unit_types or entity_type in profile.local_data:
        return None
    if entity_type in CALLABLE_TYPES or entity_type in profile.entry_routine_types:
        return 0
    return 2 if entity_type in profile.data else 1
