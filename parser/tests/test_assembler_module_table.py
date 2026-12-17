"""Weitergabe über die Modultabelle (IBM Open/Close/EOV/DADSM): ``XCTLTABL`` nennt die Folgemodule, ``IECRES LOAD``
gibt an eines davon weiter, direkt über die Marke oder über ein zuvor mit ``LA`` geladenes Register. Gemessen an
MVS 3.8j DADSM (Scratch: IGG0290E → IGG0290A → IGG0299A → IGG0290B → IGG0290C → IGG0290D)."""

from __future__ import annotations

from assembler.parse import parse_assembler_file


def _line(text: str, continued: bool = False) -> str:
    assert len(text) <= 71, text
    return (text.ljust(71) + "X" if continued else text) + "\n"


def _transfers(result):
    return [
        (e.src_name.rsplit(".", 1)[-1], e.dst_name, e.meta["invocation_kind"], e.src_start_line)
        for e in result.edges
        if e.type == "CALL" and e.meta.get("module_table")
    ]


def _module(name: str, body: list[str], table: list[str]) -> str:
    lines = [f"{name} CSECT"] + body + table + ["R2       EQU   2", "R7       EQU   7"]
    return "".join(_line(text) if isinstance(text, str) else _line(*text) for text in lines)


def test_register_loaded_from_the_table_is_the_transfer_and_ends_the_routine():
    source = _module(
        "IGG0290A",
        [
            "         CLC   0(4,R7),0(R2)",
            "         BH    NOPURGE",
            "EXITMOD  EQU   *",
            "         LA    R2,LOAD3                 MODULE ID OF IGG0299A",
            "         B     XCTLEXIT",
            "NOPURGE  LA    R2,LOAD4",
            "XCTLEXIT EQU   *",
            "         IECRES LOAD,EXTPR=(R7),MODNM=(R2),BRANCH=DIRECT",
            "NEXT     DS    0H",
        ],
        [
            ("         XCTLTABL ID=(LOAD3,IGG0299A,LOAD4,IGG0290D,", True),
            "               LOAD5,SECLOADA),SVC=029,LENGTH=,BRT=YES",
        ],
    )

    result = parse_assembler_file(source, "asm/IGG0290A.asm")

    assert _transfers(result) == [
        ("EXITMOD", "IGG0299A", "xctl", 5),
        ("NOPURGE", "IGG0290D", "xctl", 7),
    ]
    edge = next(e for e in result.edges if e.meta.get("module_table") == "LOAD3")
    assert edge.resolution == "unresolved" and edge.meta["table_line"] == 11
    xctlexit = next(e for e in result.entities if e.name == "XCTLEXIT")
    assert "falls_through" not in xctlexit.meta  # die Weitergabe kehrt nicht zurück


def test_short_ids_take_prefix_from_the_csect_and_the_svc_number():
    source = _module(
        "IGG0325B",
        [
            "         LA    R7,ALLOCA3",
            "         IECRES LOAD,EXTPR=(R2),MODID=(R7),BRANCH=DIRECT",
            "ERREXIT  LA    R7,ALLOCD2",
            "         IECRES LOAD,EXTPR=(R2),MODID=(R7),BRANCH=DIRECT",
        ],
        ["TTRTABLE XCTLTABL ID=(ALLOCA3,5E,ALLOCD2,5H),SVC=032,BRT=YES"],
    )

    targets = [target for _r, target, _k, _l in _transfers(parse_assembler_file(source, "x.asm"))]

    assert targets == ["IGG0325E", "IGG0325H"]


def test_igc_modules_name_ifg_or_igg_by_svc_and_the_marker_switches_to_igg():
    eov = _module(
        "IGC0005E",
        [
            "         IECRES LOAD,EXTPR=(R2),MODID=FIRST,BRANCH=DIRECT",
            "OTHER    IECRES LOAD,EXTPR=(R2),MODID=SECOND,BRANCH=DIRECT",
        ],
        ["         XCTLTABL ID=(FIRST,3B,X,FFFF,SECOND,3E),SVC=055,BRT=YES"],
    )
    scratch = _module(
        "IGC00029",
        ["         IECRES LOAD,EXTPR=(R2),MODID=FIRST,BRANCH=DIRECT"],
        ["         XCTLTABL ID=(FIRST,0E),SVC=029,BRT=YES"],
    )

    assert [t for _r, t, _k, _l in _transfers(parse_assembler_file(eov, "e.asm"))] == [
        "IFG0553B",
        "IGG0553E",
    ]
    assert [t for _r, t, _k, _l in _transfers(parse_assembler_file(scratch, "s.asm"))] == [
        "IGG0290E"
    ]


def test_load_and_return_is_a_call_and_a_module_loading_itself_is_left_out():
    source = _module(
        "IGC00030",
        [
            "         IECRES LOAD,MODNM=LOAD1,EXTPR=(R2),BRANCH=NO",
            "         IECRES LOAD,MODNM=LOAD0,EXTPR=(R2),BRANCH=NO",
            "         LTR   R2,R2",
            "         IECRES LOAD,EXTPR=(R2),MODNM=LOAD2,BRANCH=DIRECT",
        ],
        [
            ("         XCTLTABL ID=(LOAD0,IGC00030,LOAD1,IGG0300F,", True),
            "               LOAD2,IGG03002),BRT=YES",
        ],
    )

    result = parse_assembler_file(source, "asm/IGC00030.asm")

    assert [(t, k) for _r, t, k, _l in _transfers(result)] == [
        ("IGG0300F", "link"),
        ("IGG03002", "xctl"),
    ]


def test_without_a_known_prefix_short_ids_are_not_guessed_and_other_labels_stay_plain():
    source = _module(
        "MYPROG",
        [
            "         LA    R2,LOAD1",
            "         LA    R7,BUFFER",
            "         IECRES LOAD,EXTPR=(R7),MODID=(R2),BRANCH=DIRECT",
            "BUFFER   DS    CL8",
        ],
        ["         XCTLTABL ID=(LOAD1,5E,LOAD2,MYNEXTPG),SVC=032,BRT=YES"],
    )

    assert _transfers(parse_assembler_file(source, "x.asm")) == []
