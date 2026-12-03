"""O-124: Compilerbedingungen im festen Format, ``>>DEFINE``, ``>>ELIF`` und ``>>EVALUATE``.

Ergänzt test_cobol_compat_matrix.py (freies Format, Fixture 17): Im festen Format stehen die Direktiven ab Spalte 8
(GnuCOBOL auch ab Spalte 7) und durften früher die umgebenden Aufrufe nicht verschlucken.
"""

import pytest

from cobol import conditional
from cobol.model import LogicalLine
from cobol.parse import parse_program

BASE = """       IDENTIFICATION DIVISION.
       PROGRAM-ID. CONDTEST.
       DATA DIVISION.
       WORKING-STORAGE SECTION.
       01 FLAG PIC X.
       PROCEDURE DIVISION.
       MAIN-PARA.
{body}
           GOBACK.
"""


def _calls(*body: str) -> dict[str, str | None]:
    result = parse_program(BASE.format(body="\n".join(body)), "condtest.cbl")
    assert result.errors == []
    return {
        edge.dst_name: (edge.meta or {}).get("condition")
        for edge in result.edges
        if edge.type == "CALL"
    }


def test_fixed_format_directive_in_area_a_selects_branch_and_keeps_lines():
    source = BASE.format(
        body='       >>IF 1 = 1\n           CALL "ACTIVE".\n       >>ELSE\n           CALL "INACTIVE".\n       >>END-IF'
    )
    result = parse_program(source, "condtest.cbl")
    call = next(edge for edge in result.edges if edge.type == "CALL")
    assert call.dst_name == "ACTIVE" and call.meta.get("condition") is None
    assert call.src_start_line == 9  # Zeilennummer der Originaldatei


def test_directive_in_indicator_column_is_recognized():
    assert _calls(
        "      >>IF 1 = 0", '           CALL "NO".', "      >>END-IF", '           CALL "YES".'
    ) == {"YES": None}


def test_define_in_source_with_elif_and_else():
    body = (
        "       >>DEFINE ENV AS 2",
        "       >>IF ENV = 2",
        '           CALL "TWO".',
        "       >>ELIF ENV = 3",
        '           CALL "THREE".',
        "       >>ELSE",
        '           CALL "OTHER".',
        "       >>END-IF",
    )
    assert _calls(*body) == {"TWO": None}


def test_is_defined_not_and_define_off():
    body = (
        "       >>DEFINE DBG",
        "       >>IF DBG IS DEFINED AND NOT TRACE IS DEFINED",
        '           CALL "DEBUG".',
        "       >>END-IF",
        "       >>DEFINE DBG OFF",
        "       >>IF DBG IS NOT DEFINED",
        '           CALL "QUIET".',
        "       >>END-IF",
    )
    assert _calls(*body) == {"DEBUG": None, "QUIET": None}


def test_evaluate_when_and_other():
    body = (
        "       >>DEFINE ENV AS 2",
        "       >>EVALUATE ENV",
        "       >>WHEN 1",
        '           CALL "ONE".',
        "       >>WHEN 2 THRU 4",
        '           CALL "RANGE".',
        "       >>WHEN OTHER",
        '           CALL "OTHER".',
        "       >>END-EVALUATE",
    )
    assert _calls(*body) == {"RANGE": None}


def test_unknown_conditions_keep_all_branches_with_their_condition():
    body = (
        "       >>IF FEATURE = 1",
        '           CALL "MAYBE".',
        "       >>ELIF 1 = 1",
        '           CALL "FALLBACK".',
        "       >>ELSE",
        '           CALL "NEVER".',
        "       >>END-IF",
    )
    assert _calls(*body) == {"MAYBE": "FEATURE = 1", "FALLBACK": "NOT (FEATURE = 1)"}


def test_nested_unknown_inside_true_branch():
    body = (
        "       >>IF 1 = 1",
        "       >>IF X > 1",
        '           CALL "INNER".',
        "       >>END-IF",
        "       >>END-IF",
    )
    assert _calls(*body) == {"INNER": "X > 1"}


@pytest.mark.parametrize(
    "expr, defines, expected",
    [
        ("ENV = 2", {"ENV": "2"}, True),
        ("ENV > 1 AND ENV < 3", {"ENV": "2"}, True),
        ("ENV IS GREATER THAN OR EQUAL TO 3", {"ENV": "2"}, False),
        ("ENV IS NOT EQUAL TO 2", {"ENV": "2"}, False),
        ("NAME = 'PROD'", {"NAME": "'PROD'"}, True),
        ("ENV + 1 = 3", {"ENV": "2"}, True),
        ("DEFINED(ENV) OR X = 1", {"ENV": "2"}, True),
        ("X = 1 AND ENV = 3", {"ENV": "2"}, False),
        ("X = 1 OR ENV = 3", {"ENV": "2"}, None),
        ("FLAG", {"FLAG": ""}, True),
        ("FLAG = B'1'", {"FLAG": "B'1'"}, True),
        ("ENV = ", {"ENV": "2"}, None),
    ],
)
def test_expression_evaluation(expr, defines, expected):
    lines = [
        LogicalLine(1, 1, [], "fixed", is_comment=True, directive=f">>IF {expr}"),
        LogicalLine(2, 2, [], "fixed"),
    ]
    result = conditional.apply(lines, defines)[1]
    if expected is True:
        assert not result.is_comment and result.condition is None
    elif expected is False:
        assert result.is_comment
    else:
        assert not result.is_comment and result.condition == expr.strip()
