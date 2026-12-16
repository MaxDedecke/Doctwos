"""BS2000 ohne Kundenbestand: openUTM-KDCS-Aufrufe, KDCDEF-Generierung und SDF-/ISP-Prozeduren (E-28).

Die Fixtures unter ``fixtures/bs2000`` sind selbst verfasst; Handbuchbeispiele bleiben wegen des Urheberrechts draußen.
"""

from pathlib import Path
from types import SimpleNamespace

import pytest

from cobol.parse import parse_program
from core.dataset_assignment import derive_assignments
from core.external_targets import classify_external
from core.language_detection import detect_language
from core.registry import STRUCTURE_PARSERS
from codena_models.language_profile import name_target_types, profile_of
from jcl.parse import parse_jcl_file
from utm.kdcdef import parse_kdcdef_file

FIXTURES = Path(__file__).parent / "fixtures" / "bs2000"


def _fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def ktoanz():
    return parse_program(_fixture("KTOANZ.cob"), "bs2000/KTOANZ.cob")


def _blocks(result):
    return {e.start_line: e for e in result.entities if e.type == "exec_block"}


def test_kdcs_operation_modifier_and_resources_come_from_the_parameter_area(ktoanz):
    blocks = _blocks(ktoanz)
    assert {
        line: (b.meta["operation"], b.meta.get("utm_modifier")) for line, b in blocks.items()
    } == {
        21: ("INIT", None),
        25: ("MGET", None),
        29: ("PTDA", None),
        33: ("SPUT", "GB"),
        38: ("FPUT", "NE"),
        44: ("MPUT", "NE"),
        49: ("PEND", "PR"),
        57: ("OTHER", None),
    }
    assert all(b.meta["dialect"] == "UTM" for b in blocks.values())
    resources = {
        (e.name, e.meta["resource_kind"], e.meta["dynamic"])
        for e in ktoanz.entities
        if e.type == "exec_resource"
    }
    assert resources == {
        ("*KTOFMT", "FORMAT", False),
        ("KTOTLS", "TLS", False),
        ("KTOGSSB", "GSSB", False),
        ("W-DRUCKER", "DESTINATION", True),
        ("KTOAEN", "TAC", False),
    }


def test_kdcs_message_area_direction_follows_the_operation(ktoanz):
    areas = {
        (e.src_start_line, e.type, e.dst_name)
        for e in ktoanz.edges
        if e.meta.get("dialect") == "UTM" and e.type in {"READS", "WRITES"}
    }
    assert (25, "WRITES", "NB") in areas  # MGET füllt den Bereich
    assert (44, "READS", "NB") in areas  # MPUT sendet ihn
    assert (38, "READS", "NB-TEXT") in areas  # FPUT an den Drucker


def test_follow_up_tac_becomes_a_by_name_edge_to_the_generated_tac(ktoanz):
    starts = [
        (e.src_start_line, e.dst_name, e.resolution) for e in ktoanz.edges if e.type == "STARTS_TAC"
    ]
    assert starts == [(49, "KTOAEN", "unresolved")]
    assert name_target_types("STARTS_TAC", "cobol") == frozenset({"utm_tac"})


def test_kdcs_call_through_a_shared_paragraph_names_candidates_instead_of_guessing(ktoanz):
    block = _blocks(ktoanz)[57]
    assert block.meta["operation_basis"] == "not_in_paragraph"
    assert "PEND" in block.meta["operation_candidates"]
    call = next(e for e in ktoanz.edges if e.type == "CALL" and e.src_start_line == 57)
    assert call.meta["invocation_kind"] == "utm_kdcs"
    assert call.meta["utm_operation"] is None


def test_openutm_entry_and_copy_elements_are_system_targets():
    assert classify_external("CALL", "KDCS", "cobol") == {
        "category": "openutm",
        "kind": "system_routine",
    }
    assert classify_external("COPY", "KCPAC", None) == {
        "category": "openutm",
        "kind": "system_copybook",
    }
    assert classify_external("COPY", "KCKUNDE", None) is None
    assert classify_external("CALL", "KDCADM", "kdcdef")["category"] == "openutm"
    assert classify_external("CALL", "KTOANZ", "kdcdef") is None
    assert classify_external("EXECUTES", "LMS", "jcl")["category"] == "bs2000_utility"


def test_kdcdef_maps_tacs_and_exits_to_programs_with_defaults():
    result = parse_kdcdef_file(_fixture("KONTO.kdcdef"), "utm/KONTO.kdcdef")
    tacs = {e.name: e.meta for e in result.entities if e.type == "utm_tac"}
    assert {name: meta["program"] for name, meta in tacs.items()} == {
        "KDCSHUT": "KDCADM",
        "KTOANZ": "KTOANZ",  # Fortsetzungszeile mit Komma
        "KTOAEN": "KTOAEN",
        "KTOASY": "KTOAEN",
    }
    assert tacs["KDCSHUT"]["admin"] == "Y"
    assert tacs["KTOANZ"]["admin"] == "N" and tacs["KTOANZ"]["type"] == "D"
    assert tacs["KTOASY"]["type"] == "A"
    assert tacs["KTOAEN"]["compiler"] == "ILCS"
    exits = {(e.meta["usage"], e.meta["program"]) for e in result.entities if e.type == "utm_exit"}
    assert exits == {("START", "KTOSTA"), ("SHUT", "KTOSTA")}
    ltac = next(e for e in result.entities if e.type == "utm_ltac")
    assert (ltac.name, ltac.meta["lpap"], ltac.meta["rtac"]) == ("KTOFERN", "ZENTRALE", "KTOINF")
    calls = {(e.src_name.rsplit("::", 1)[1], e.dst_name) for e in result.edges if e.type == "CALL"}
    assert ("tac:KTOASY", "KTOAEN") in calls and ("exit:START:KTOSTA", "KTOSTA") in calls
    assert result.entities[0].meta["appliname"] == "KONTO"
    assert "GEHEIM" not in repr([e.meta for e in result.entities])
    assert profile_of("utm_tac").name == "kdcdef"


def test_sdf_procedure_steps_links_and_procedure_calls():
    result = parse_jcl_file(_fixture("P.KTOTAG"), "proc/P.KTOTAG")
    container = next(e for e in result.entities if e.type == "jcl_proc")
    assert container.name == "P.KTOTAG" and container.meta["dialect"] == "bs2000"
    executes = [
        (e.src_name.rsplit(":", 1)[1], e.dst_name, e.meta["execution_kind"], e.resolution)
        for e in result.edges
        if e.type == "EXECUTES"
    ]
    assert executes == [
        ("LAUF1", "KTOTAG", "program", "unresolved"),  # abgekürzt, Label, Fortsetzung mit "-"
        ("STEP-2", "KTOSTAT", "program", "unresolved"),
        ("STEP-3", "LMS", "utility", "unresolved"),  # //-Zeilen sind LMS-Anweisungen, keine JCL
        ("STEP-4", "P.KTOARCH", "procedure", "unresolved"),
        ("STEP-5", "&(PROGNAME)", "program", "dynamic"),
    ]
    links = {
        (e.src_name.rsplit(":", 1)[1], e.meta["ddname"], e.dst_name)
        for e in result.edges
        if e.meta.get("ddname")
    }
    assert ("LAUF1", "KTOEIN", "$KONTO.KTO.BEWEGUNG") in links
    assert ("LAUF1", "KTOAUS", "KTO.SALDEN.NEU") in links
    # /REMOVE-FILE-LINK gilt ab dort; SYSDTA ist ab /ASSIGN-SYSDTA gesetzt.
    assert not any(step == "STEP-2" and link == "KTOEIN" for step, link, _ in links)
    assert ("STEP-2", "SYSDTA", "KTO.STEUER") in links
    copy = {(e.type, e.dst_name) for e in result.edges if e.meta.get("dd_scope") == "job"}
    assert copy == {("READS", "KTO.SALDEN.NEU"), ("WRITES", "KTO.SALDEN.ALT")}


def test_isp_enter_job_with_file_and_exec():
    result = parse_jcl_file(_fixture("E.KTOISP"), "jobs/E.KTOISP")
    assert next(e for e in result.entities if e.type == "jcl_job").name == "E.KTOISP"
    executes = [
        (e.dst_name, e.meta["target_entity_type"]) for e in result.edges if e.type == "EXECUTES"
    ]
    assert executes == [("KTOTAG", "program"), ("P.KTOARCH", "jcl_proc")]
    step = next(e for e in result.entities if e.type == "jcl_step")
    assert step.meta["library"] == "KTO.PHASEN"
    reads = {(e.type, e.meta["ddname"]) for e in result.edges if e.meta.get("ddname")}
    assert reads == {("READS", "KTOEIN"), ("USES_DATASET", "KTOAUS")}


def test_mvs_jcl_is_unchanged_by_the_bs2000_branch():
    jcl = "//NIGHT JOB 'X'\n//STEP1 EXEC PGM=ABC\n//IN DD DSN=A.B,DISP=SHR\n"
    result = parse_jcl_file(jcl, "jcl/NIGHT.jcl")
    assert all("dialect" not in e.meta for e in result.entities)
    assert [e.dst_name for e in result.edges if e.type == "EXECUTES"] == ["ABC"]


@pytest.mark.parametrize(
    "name,expected",
    [
        ("KONTO.kdcdef", "kdcdef"),
        ("P.KTOTAG", "jcl"),
        ("E.KTOISP", "jcl"),
    ],
)
def test_bs2000_members_are_recognised_by_content(name, expected):
    text = _fixture(name)
    # Bibliothekselemente kommen oft ohne Endung oder als .txt aus dem LMS-Export.
    assert detect_language(name.replace(".kdcdef", ""), None, text) == expected
    assert detect_language(f"export/{name.split('.')[-1]}.txt", None, text) == expected
    assert expected in STRUCTURE_PARSERS


def test_prose_with_a_slash_command_stays_text():
    text = "Hinweis:\nMit /START-EXE startet man ein Programm.\nSiehe Handbuch.\n"
    assert detect_language("notiz.txt", None, text) == "text"


def test_file_link_name_assigns_the_dataset_to_the_cobol_file():
    """``SELECT … ASSIGN TO "KTOEIN"`` + ``/ADD-FILE-LINK LINK-NAME=KTOEIN`` → abgeleitete Datei-Zuordnung."""
    proc = parse_jcl_file(_fixture("P.KTOTAG"), "proc/P.KTOTAG")
    ids = {}

    def row(entity, parent_id=None):
        ids[entity.qualified_name] = len(ids) + 1
        return SimpleNamespace(
            id=ids[entity.qualified_name],
            type=entity.type,
            name=entity.name,
            parent_id=parent_id,
            meta_json=entity.meta,
            project_id=1,
            source_id=1,
            variant_key="default",
            start_line=entity.start_line,
            end_line=entity.end_line,
            qualified_name=entity.qualified_name,
            file_path="proc/P.KTOTAG",
        )

    rows = [row(e) for e in proc.entities]
    program = SimpleNamespace(
        id=100, type="program", name="KTOTAG", parent_id=None, meta_json={}, qualified_name="KTOTAG"
    )
    fd = SimpleNamespace(
        id=101,
        type="file_fd",
        name="BEWEGUNG",
        parent_id=100,
        meta_json={"assign": "KTOEIN"},
        project_id=1,
        source_id=1,
        variant_key="default",
        start_line=5,
        end_line=5,
        qualified_name="KTOTAG.BEWEGUNG",
    )
    edges = []
    for edge in proc.edges:
        src = ids.get(edge.src_name)
        if edge.type == "EXECUTES" and edge.dst_name == "KTOTAG":
            edges.append(
                SimpleNamespace(
                    src_entity_id=src,
                    dst_entity_id=100,
                    type="EXECUTES",
                    resolution="resolved",
                    meta_json=edge.meta,
                    src_start_line=edge.src_start_line,
                )
            )
        elif edge.meta.get("ddname"):
            edges.append(
                SimpleNamespace(
                    src_entity_id=src,
                    dst_entity_id=ids[edge.meta["target_qualified_name"]],
                    type=edge.type,
                    resolution="resolved",
                    meta_json=edge.meta,
                    src_start_line=edge.src_start_line,
                )
            )
    records = derive_assignments([*rows, program, fd], edges)
    assert [(r["src_entity_id"], r["dst_name"], r["meta"]["ddname"]) for r in records] == [
        (101, "$KONTO.KTO.BEWEGUNG", "KTOEIN")
    ]


def test_git_sync_reads_members_whose_name_looks_like_an_extension(tmp_path):
    """``P.KTOTAG`` hat für Git die Endung ``.KTOTAG``; erkannt wird es nur am Inhalt."""
    from connectors.git import _classify_paths, _resolve_extension_config

    for name in ("P.KTOTAG", "KONTO.kdcdef", "E.KTOISP"):
        (tmp_path / name).write_text(_fixture(name), encoding="utf-8")
    (tmp_path / "liesmich.md").write_text(
        "/START-EXE\n/ADD-FILE-LINK\n/CALL-PROC\n", encoding="utf-8"
    )
    languages = _classify_paths(
        str(tmp_path),
        ["P.KTOTAG", "KONTO.kdcdef", "E.KTOISP", "liesmich.md"],
        _resolve_extension_config({}),
        [],
    )
    assert languages == {
        "P.KTOTAG": "jcl",
        "KONTO.kdcdef": "kdcdef",
        "E.KTOISP": "jcl",
        "liesmich.md": "text",
    }
