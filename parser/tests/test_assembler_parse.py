"""Assembler (HLASM): Zeilenleser, Struktur, Kontrollfluss und Golden-Dateien des kleinen Korpus."""

from __future__ import annotations

import json

import pytest

from assembler.dialects import HLASM
from assembler.parse import parse_assembler_file
from assembler.statements import read_statements, split_operands
from core.external_targets import classify_external
from core.language_detection import detect_language, sniff_assembler
from core.registry import STRUCTURE_PARSERS
from update_assembler_goldens import fixtures, golden_path, parse, snapshot


def _line(text: str, continued: bool = False) -> str:
    assert len(text) <= 71, text
    return (text.ljust(71) + "X" if continued else text) + "\n"


def test_fixture_results_match_goldens():
    found = fixtures()
    assert found, "Assembler-Korpus ist leer"
    for fixture in found:
        target = golden_path(fixture)
        assert target.exists(), (
            f"Golden fehlt für {fixture.name}; tests/update_assembler_goldens.py"
        )
        expected = json.loads(target.read_text(encoding="utf-8"))
        assert snapshot(parse(fixture)) == expected, f"Assembler-Ausgabe geändert: {fixture.name}"


def test_continuation_keeps_physical_lines_literals_and_ignores_sequence_columns():
    source = (
        "* Kommentar\n"
        + _line(
            "NAME     WTO   'ERSTER TEIL DES TEXTES BIS ZUR SPALTE EINUNDSIEBZIG", continued=True
        )
        + _line("               UND WEITER',ROUTCDE=11")
        + "         MVC   A(L'B),B          BEMERKUNG".ljust(72)
        + "00010000\n"
        + _line("         CALL  SUB,(A,B,", continued=True)
        + _line("               C)              alternative Fortsetzung")
    )
    first, second, third = read_statements(source)
    assert (first.label, first.operation, first.start_line, first.end_line) == ("NAME", "WTO", 2, 3)
    # Das Literal läuft bis Spalte 71 (Operanden ab Spalte 16) und geht in Spalte 16 der Folgezeile weiter.
    assert first.operands == (
        "'ERSTER TEIL DES TEXTES BIS ZUR SPALTE EINUNDSIEBZIG".ljust(71 - 15)
        + "UND WEITER',ROUTCDE=11"
    )
    assert (second.operation, second.operands) == ("MVC", "A(L'B),B")
    assert (third.operands, third.start_line, third.end_line) == ("SUB,(A,B,C)", 5, 6)
    assert split_operands("A(L'B),B,=C'X,Y',(1,2)") == ["A(L'B)", "B", "=C'X,Y'", "(1,2)"]


def test_code_labels_are_routines_data_labels_are_fields_and_entries_are_callable():
    result = parse_assembler_file(
        "PROG     CSECT\n"
        "         ENTRY ALT\n"
        "         BAL   R14,SUB\n"
        "         BR    R14\n"
        "SUB      EQU   *\n"
        "         LA    R1,1\n"
        "         BR    R14\n"
        "ALT      DS    0H\n"
        "         B     SUB\n"
        "FELD     DS    CL8\n"
        "R1       EQU   1\n"
        "R14      EQU   14\n"
        "         END\n",
        "src/PROG.asm",
    )
    kinds = {(e.type, e.name) for e in result.entities}
    assert {("asm_section", "PROG"), ("asm_routine", "PROG"), ("asm_routine", "SUB")} <= kinds
    assert ("asm_entry", "ALT") in kinds and ("asm_field", "FELD") in kinds
    assert ("asm_field", "R14") not in kinds  # Registergleichsetzung, kein Feld
    sub = next(e for e in result.entities if e.name == "SUB")
    assert sub.meta["subroutine"] is True and sub.meta["exits"][0]["statement"] == "BR R14"
    perform = next(e for e in result.edges if e.type == "PERFORM")
    assert (perform.dst_name, perform.resolution) == ("SUB", "resolved")
    assert perform.meta["target_qualified_name"] == "src/PROG.asm::PROG.SUB"


def test_dsect_fields_carry_length_and_offset():
    result = parse_assembler_file(
        "REC      DSECT\n"
        "KEY      DS    CL3\n"
        "         DS    CL1\n"
        "AMOUNT   DS    F\n"
        "PACKED   DS    PL5\n"
        "TABLE    DS    10H\n",
        "maclib/REC.mac",
    )
    fields = {e.name: e.meta for e in result.entities if e.type == "asm_field"}
    assert (fields["KEY"]["offset"], fields["KEY"]["length"]) == (0, 3)
    assert (fields["AMOUNT"]["offset"], fields["AMOUNT"]["length"]) == (4, 4)
    assert (fields["PACKED"]["offset"], fields["PACKED"]["length"]) == (8, 5)
    assert (fields["TABLE"]["offset"], fields["TABLE"]["length"]) == (14, 20)


def test_register_branch_is_dynamic_and_unknown_call_register_stays_dynamic():
    result = parse_assembler_file(
        "PROG     CSECT\n"
        "         L     R15,ADDR\n"
        "         BALR  R14,R15\n"
        "         BALR  R12,0\n"
        "         BR    R3\n"
        "ADDR     DC    A(0)\n"
        "R3       EQU   3\n"
        "R12      EQU   12\n"
        "R14      EQU   14\n"
        "R15      EQU   15\n",
        "PROG.asm",
    )
    calls = [(e.type, e.dst_name, e.resolution) for e in result.edges if e.type in ("CALL", "GOTO")]
    assert calls == [("CALL", "R15", "dynamic"), ("GOTO", "R3", "dynamic")]
    assert [(e.type, e.dst_name) for e in result.edges if e.type == "READS"] == [("READS", "ADDR")]


def test_macro_definition_is_never_expanded_and_its_calls_point_to_it():
    result = parse_assembler_file(
        "         MACRO\n"
        "&N       MYMAC &A\n"
        "&N       LA    1,&A\n"
        "         GETMAIN R,LV=100\n"
        "         MEND\n"
        "PROG     CSECT\n"
        "         MYMAC 5\n"
        "         MYMAC 6\n"
        "         BR    14\n",
        "PROG.asm",
    )
    macro = next(e for e in result.entities if e.type == "asm_macro")
    assert (macro.name, macro.start_line, macro.end_line) == ("MYMAC", 1, 5)
    uses = [e for e in result.edges if e.type == "USES_MACRO"]
    assert [(e.src_name.rsplit("::", 1)[-1], e.dst_name, e.resolution) for e in uses] == [
        ("PROG.PROG", "MYMAC", "resolved"),
        ("macro.MYMAC", "GETMAIN", "unresolved"),
    ]
    assert uses[0].meta["count"] == 2 and uses[0].meta["lines"] == [7, 8]


@pytest.mark.parametrize(
    "edge_type,name,category",
    [
        ("USES_MACRO", "GETMAIN", "zos"),
        ("USES_MACRO", "DFHEIENT", "cics"),
        ("USES_MACRO", "ACB", "vsam"),
    ],
)
def test_system_macros_are_external(edge_type, name, category):
    assert classify_external(edge_type, name, "assembler", dialect="hlasm") == {
        "category": category,
        "kind": "system_macro",
    }
    assert classify_external("USES_MACRO", "OWNMAC", "assembler") is None
    assert classify_external("CALL", "CEE3ABD", "assembler")["category"] == "language_environment"


def test_registry_detection_and_dialect_table():
    assert STRUCTURE_PARSERS["assembler"].root_entity_types == ("asm_source",)
    assert detect_language("src/asm/PROG.asm") == "assembler"
    assert detect_language("maclib/MYMAC.mac") == "assembler"
    member = "PROG     CSECT\n         STM   14,12,12(13)\n         LA    12,0\n         BR    14\n         DS    F\n"
    assert sniff_assembler(member) == "assembler"
    assert detect_language("ASM/PROG", content=member) == "assembler"
    assert sniff_assembler("       IDENTIFICATION DIVISION.\n       PROGRAM-ID. X.\n") is None
    assert HLASM.is_instruction("CIJNE") and HLASM.is_instruction("LOCRE")
    assert not HLASM.is_instruction("MYMAC")
