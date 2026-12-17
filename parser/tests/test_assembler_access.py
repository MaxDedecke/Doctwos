"""Assembler Stufe 3: Datenzugriffe (READS/WRITES/USES) über USING, DROP und Dummy-Abschnitte (access.py)."""

from __future__ import annotations

from assembler.parse import parse_assembler_file


def _source(*lines: str) -> str:
    return "\n".join(lines) + "\n"


def _accesses(result, kind=None):
    return [
        (
            e.src_start_line,
            e.type,
            e.dst_name,
            e.meta.get("operand_role"),
            e.meta.get("target_qualified_name"),
        )
        for e in result.edges
        if e.type in ("READS", "WRITES", "USES") and (kind is None or e.type == kind)
    ]


BUCHEN = _source(
    "KUNDE    DSECT",
    "KDNR     DS    CL8",
    "KDSALDO  DS    PL6",
    "KONTO    DSECT",
    "KDNR     DS    CL8",
    "KOSTAND  DS    PL6",
    "BUCHEN   CSECT",
    "         USING BUCHEN,R12",
    "         L     R5,0(R1)",
    "         USING KUNDE,R5",
    "         ZAP   KDSALDO,NEUSALDO",
    "         CLC   KDNR,SUCHNR",
    "         AP    KDSALDO,BETRAG",
    "         DROP  R5",
    "         USING KONTO,R5",
    "         MVC   KDNR,SUCHNR",
    "KTO      USING KUNDE,R6",
    "         MVC   KTO.KDNR,SUCHNR",
    "         LA    R1,PARMLIST",
    "         XC    ZAEHLER,ZAEHLER",
    "         ST    R0,8(,R13)",
    "         BR    R14",
    "NEUSALDO DS    PL6",
    "SUCHNR   DS    CL8",
    "BETRAG   DS    PL6",
    "ZAEHLER  DS    F",
    "PARMLIST DS    3A",
    "R0       EQU   0",
    "R1       EQU   1",
    "R5       EQU   5",
    "R6       EQU   6",
    "R12      EQU   12",
    "R13      EQU   13",
    "R14      EQU   14",
    "         END",
)


def test_using_selects_the_dsect_and_instruction_table_gives_direction():
    result = parse_assembler_file(BUCHEN, "asm/BUCHEN.asm")
    edges = _accesses(result)
    kunde, konto = "asm/BUCHEN.asm::KUNDE", "asm/BUCHEN.asm::KONTO"
    local = "asm/BUCHEN.asm::BUCHEN"
    assert (11, "WRITES", "KDSALDO", "target", f"{kunde}.KDSALDO") in edges
    assert (11, "READS", "NEUSALDO", "source", f"{local}.NEUSALDO") in edges
    # KDNR steht in zwei Dummy-Abschnitten: das aktive USING entscheidet.
    assert (12, "READS", "KDNR", "condition", f"{kunde}.KDNR") in edges
    # AP liest und schreibt den ersten Operanden.
    assert (13, "READS", "KDSALDO", "target", f"{kunde}.KDSALDO") in edges
    assert (13, "WRITES", "KDSALDO", "target", f"{kunde}.KDSALDO") in edges
    # Nach DROP R5 und USING KONTO,R5 ist KDNR das Feld von KONTO.
    assert (16, "WRITES", "KDNR", "target", f"{konto}.KDNR") in edges
    # Beschriftetes USING qualifiziert das Feld.
    assert (18, "WRITES", "KDNR", "target", f"{kunde}.KDNR") in edges
    assert (19, "USES", "PARMLIST", "address", f"{local}.PARMLIST") in edges
    assert (20, "WRITES", "ZAEHLER", "target", f"{local}.ZAEHLER") in edges


def test_operands_of_one_statement_share_the_statement_line():
    result = parse_assembler_file(BUCHEN, "asm/BUCHEN.asm")
    mvc = [e for e in result.edges if e.src_start_line == 16 and e.type in ("READS", "WRITES")]
    assert {e.meta["statement_line"] for e in mvc} == {16}
    assert {e.meta["operation"] for e in mvc} == {"MVC"}
    assert all(e.src_name == "asm/BUCHEN.asm::BUCHEN.BUCHEN" for e in mvc)


def test_explicit_addresses_are_counted_not_guessed():
    result = parse_assembler_file(BUCHEN, "asm/BUCHEN.asm")
    routine = next(e for e in result.entities if e.type == "asm_routine" and e.name == "BUCHEN")
    assert routine.meta["explicit_addresses"] == {"count": 2, "lines": [9, 21]}
    assert not any(
        e.dst_name in ("R0", "R1", "R13") for e in result.edges if e.type in ("READS", "WRITES")
    )


def test_ambiguous_field_without_using_stays_open():
    source = _source(
        "A        DSECT",
        "FELD     DS    CL4",
        "B        DSECT",
        "FELD     DS    CL4",
        "PROG     CSECT",
        "         MVC   FELD,=CL4'X'",
        "         BR    14",
        "         END",
    )
    result = parse_assembler_file(source, "PROG.asm")
    edge = next(e for e in result.edges if e.type == "WRITES")
    assert edge.resolution == "unresolved" and edge.meta["ambiguous"] is True
    assert "target_qualified_name" not in edge.meta


def test_field_from_copy_member_carries_members_and_using_target():
    source = _source(
        "PROG     CSECT",
        "         USING REC,R2",
        "         MVC   OUTFLD,INFLD",
        "         BR    14",
        "         COPY  RECLAY",
        "R2       EQU   2",
        "         END",
    )
    result = parse_assembler_file(source, "PROG.asm")
    write = next(e for e in result.edges if e.type == "WRITES")
    assert write.dst_name == "OUTFLD" and write.resolution == "unresolved"
    assert write.meta["copy_members"] == ["RECLAY"]
    assert write.meta["using_targets"] == ["REC"]


def test_macro_definitions_and_literals_produce_no_access():
    source = _source(
        "         MACRO",
        "&L       SETZE &F",
        "         MVC   &F,=C' '",
        "         MEND",
        "PROG     CSECT",
        "         CLC   =C'A',FELD",
        "         BR    14",
        "FELD     DS    C",
        "         END",
    )
    result = parse_assembler_file(source, "PROG.asm")
    assert _accesses(result) == [(6, "READS", "FELD", "condition", "PROG.asm::PROG.FELD")]


def test_bs2000_dialect_reads_the_same_instructions():
    source = _source(
        "TEIL     ZSTRT",
        "         USING KBREC,R4",
        "         MVC   KBNAME,EINGABE",
        "         ZCALL KDCS,KCPAA",
        "         TERM",
        "EINGABE  DS    CL8",
        "KBREC    DSECT",
        "KBNAME   DS    CL8",
        "R4       EQU   4",
        "         END",
    )
    result = parse_assembler_file(source, "TEIL.asm")
    assert result.edges[0].meta["dialect"] == "bs2000"
    assert (3, "WRITES", "KBNAME", "target", "TEIL.asm::KBREC.KBNAME") in _accesses(result)
    assert (3, "READS", "EINGABE", "source", "TEIL.asm::TEIL.EINGABE") in _accesses(result)


def test_record_layout_in_a_macro_definition_becomes_fields_without_expansion():
    source = _source(
        "         MACRO",
        "         IECSDSL1 &PARA",
        "         AIF   ('&PARA' EQ '').END",
        "IECSDSL1 EQU   *",
        "DS1DSNAM DS    CL44",
        "&L.FMT   DS    CL1",
        "DS1FMTID DS    CL1",
        ".END     MEND",
        "         MACRO",
        "         IECWORK",
        "WORKAREA DSECT",
        "WKSWITCH DS    X",
        "WKCOUNT  DS    F",
        "         MEND",
    )
    result = parse_assembler_file(source, "maclib/IECSDSL1.mac")
    fields = {e.qualified_name: e for e in result.entities if e.type == "asm_field"}
    assert set(fields) == {
        "maclib/IECSDSL1.mac::macro.IECSDSL1.IECSDSL1",
        "maclib/IECSDSL1.mac::macro.IECSDSL1.DS1DSNAM",
        "maclib/IECSDSL1.mac::macro.IECSDSL1.DS1FMTID",
        "maclib/IECSDSL1.mac::WORKAREA.WKSWITCH",
        "maclib/IECSDSL1.mac::WORKAREA.WKCOUNT",
    }
    assert fields["maclib/IECSDSL1.mac::macro.IECSDSL1.DS1DSNAM"].start_line == 5
    dsect = next(e for e in result.entities if e.type == "asm_dsect")
    assert (dsect.name, dsect.meta["macro"]) == ("WORKAREA", "IECWORK")
    assert fields["maclib/IECSDSL1.mac::WORKAREA.WKCOUNT"].meta["offset"] == 4


def test_access_to_a_macro_field_names_the_macros_of_the_file():
    source = _source(
        "PROG     CSECT",
        "         USING DSCB,R6",
        "         MVC   DS1DSNAM,NAME",
        "         BR    14",
        "DSCB     DSECT",
        "         IECSDSL1 (1)",
        "PROG2    CSECT",
        "NAME     DS    CL44",
        "R6       EQU   6",
        "         END",
    )
    result = parse_assembler_file(source, "PROG.asm")
    write = next(e for e in result.edges if e.type == "WRITES")
    assert write.dst_name == "DS1DSNAM" and write.resolution == "unresolved"
    assert write.meta["macro_members"] == ["IECSDSL1"]
