import os

from cobol import data_division, divisions, embedded, sql, source_format

FIXTURES = os.path.join(os.path.dirname(__file__), "cobol_corpus", "fixtures")


def _scan(text: str, fmt: str = "fixed"):
    lines = source_format.split_logical_lines(text, fmt)
    masked, blocks = embedded.mask(lines)
    programs, _, _ = divisions.scan(masked)
    program = programs[0]
    items, _, _, _ = data_division.parse(program, masked)
    sql_blocks, edges, sql_errors = sql.scan(program, blocks, items)
    return program, sql_blocks, edges, sql_errors


def _scan_from_fixture(name: str, fmt: str = "fixed"):
    with open(os.path.join(FIXTURES, name)) as f:
        text = f.read()
    return _scan(text, fmt)


def test_declare_cursor_captures_name_table_and_host_variable():
    _, blocks, edges, errors = _scan_from_fixture("07_exec_sql.cbl")
    assert errors == []

    declare = blocks[0]
    assert declare.name == "SQL-BLOCK@10"
    assert declare.statement_type == "DECLARE_CURSOR"
    assert declare.cursor_name == "EMP-CURSOR"
    assert declare.tables == ["EMPLOYEE"]
    assert declare.host_variables == ["WS-DEPT-ID"]


def test_open_and_close_are_classified_with_cursor_name_and_no_host_variables():
    _, blocks, _, _ = _scan_from_fixture("07_exec_sql.cbl")

    open_block = blocks[1]
    assert open_block.statement_type == "OPEN"
    assert open_block.cursor_name == "EMP-CURSOR"
    assert open_block.host_variables == []

    close_block = blocks[3]
    assert close_block.statement_type == "CLOSE"
    assert close_block.cursor_name == "EMP-CURSOR"


def test_fetch_extracts_both_host_variables_in_order():
    _, blocks, _, _ = _scan_from_fixture("07_exec_sql.cbl")

    fetch = blocks[2]
    assert fetch.statement_type == "FETCH"
    assert fetch.cursor_name == "EMP-CURSOR"
    assert fetch.host_variables == ["WS-EMP-ID", "WS-EMP-NAME"]
    assert fetch.tables == []


def test_host_variables_resolve_against_unique_matching_data_items():
    _, _, edges, _ = _scan_from_fixture("07_exec_sql.cbl")

    host_edges = [edge for edge in edges if edge.dst_name.startswith("WS-")]
    assert len(host_edges) == 3
    assert [edge.type for edge in host_edges] == ["READS", "WRITES", "WRITES"]
    assert all(edge.resolution == "resolved" for edge in host_edges)
    assert all(edge.scope == "EXECSQL" for edge in host_edges)

    declare_edge = host_edges[0]
    assert declare_edge.src_name == "SQL-BLOCK@10"
    assert declare_edge.dst_name == "WS-DEPT-ID"
    assert declare_edge.src_start_line == 10
    assert declare_edge.src_end_line == 15

    fetch_edges = host_edges[1:]
    assert [e.dst_name for e in fetch_edges] == ["WS-EMP-ID", "WS-EMP-NAME"]
    assert all(e.src_name == "SQL-BLOCK@19" for e in fetch_edges)


def test_host_variable_without_matching_data_item_is_unresolved():
    text = (
        "       IDENTIFICATION DIVISION.\n"
        "       PROGRAM-ID. NOMATCH.\n"
        "       PROCEDURE DIVISION.\n"
        "       MAIN-PARA.\n"
        "           EXEC SQL\n"
        "               SELECT EMP-NAME INTO :WS-UNKNOWN FROM EMPLOYEE\n"
        "           END-EXEC.\n"
        "           STOP RUN.\n"
    )
    _, blocks, edges, errors = _scan(text)
    assert errors == []
    assert blocks[0].statement_type == "SELECT"
    assert blocks[0].host_variables == ["WS-UNKNOWN"]
    edge = next(edge for edge in edges if edge.dst_name == "WS-UNKNOWN")
    assert edge.resolution == "unresolved"
    assert edge.type == "WRITES"


def test_ambiguous_data_item_name_stays_unresolved_no_guessing():
    text = (
        "       IDENTIFICATION DIVISION.\n"
        "       PROGRAM-ID. AMBIGSQL.\n"
        "       DATA DIVISION.\n"
        "       WORKING-STORAGE SECTION.\n"
        "       01  GROUP-A.\n"
        "           05  WS-CODE     PIC X(2).\n"
        "       01  GROUP-B.\n"
        "           05  WS-CODE     PIC X(4).\n"
        "       PROCEDURE DIVISION.\n"
        "       MAIN-PARA.\n"
        "           EXEC SQL\n"
        "               SELECT DEPT-NAME INTO :WS-CODE FROM DEPARTMENT\n"
        "           END-EXEC.\n"
        "           STOP RUN.\n"
    )
    _, _, edges, errors = _scan(text)
    assert errors == []
    edge = next(edge for edge in edges if edge.dst_name == "WS-CODE")
    assert edge.resolution == "unresolved"
    assert edge.type == "WRITES"


def test_insert_into_extracts_table_not_host_variable():
    text = (
        "       IDENTIFICATION DIVISION.\n"
        "       PROGRAM-ID. INSERTER.\n"
        "       WORKING-STORAGE SECTION.\n"
        "       01  WS-EMP-ID           PIC 9(6).\n"
        "       01  WS-EMP-NAME         PIC X(30).\n"
        "       PROCEDURE DIVISION.\n"
        "       MAIN-PARA.\n"
        "           EXEC SQL\n"
        "               INSERT INTO EMPLOYEE (EMP-ID, EMP-NAME)\n"
        "               VALUES (:WS-EMP-ID, :WS-EMP-NAME)\n"
        "           END-EXEC.\n"
        "           STOP RUN.\n"
    )
    _, blocks, _, errors = _scan(text)
    assert errors == []
    assert blocks[0].statement_type == "INSERT"
    assert blocks[0].tables == ["EMPLOYEE"]
    assert blocks[0].host_variables == ["WS-EMP-ID", "WS-EMP-NAME"]


def test_non_sql_dialect_block_is_ignored():
    _, blocks, edges, errors = _scan_from_fixture("08_exec_cics.cbl")
    assert errors == []
    assert blocks == []
    assert edges == []


def test_no_exec_block_produces_no_sql_blocks_without_crashing():
    _, blocks, edges, errors = _scan_from_fixture("01_minimal.cbl")
    assert errors == []
    assert blocks == []
    assert edges == []


def test_sql_include_keeps_the_member_name_on_the_sql_block():
    text = (
        "       IDENTIFICATION DIVISION.\n"
        "       PROGRAM-ID. SQLINC.\n"
        "       DATA DIVISION.\n"
        "       WORKING-STORAGE SECTION.\n"
        "           EXEC SQL INCLUDE SQLCA END-EXEC.\n"
        "       PROCEDURE DIVISION.\n"
        "       MAIN-PARA.\n"
        "           STOP RUN.\n"
    )
    _, blocks, edges, errors = _scan(text)
    assert errors == []
    assert blocks[0].statement_type == "INCLUDE"
    assert blocks[0].include_name == "SQLCA"
    assert edges == []


def test_select_into_and_where_host_variable_direction_and_schema_table():
    text = (
        "       IDENTIFICATION DIVISION.\n"
        "       PROGRAM-ID. O362SQL1.\n"
        "       PROCEDURE DIVISION.\n"
        "       MAIN-PARA.\n"
        "           EXEC SQL\n"
        "               SELECT AMOUNT INTO :RESULT-VALUE\n"
        "               FROM BANK.ACCOUNTS\n"
        "               WHERE ID = :LOOKUP-ID\n"
        "           END-EXEC.\n"
        "           STOP RUN.\n"
    )
    _, blocks, edges, errors = _scan(text)
    assert errors == []
    assert blocks[0].tables == ["BANK.ACCOUNTS"]
    assert blocks[0].host_variables == ["RESULT-VALUE", "LOOKUP-ID"]
    res_edge = next(e for e in edges if e.dst_name == "RESULT-VALUE")
    lookup_edge = next(e for e in edges if e.dst_name == "LOOKUP-ID")
    table_edge = next(e for e in edges if e.dst_name == "BANK.ACCOUNTS")
    assert res_edge.type == "WRITES"
    assert lookup_edge.type == "READS"
    assert table_edge.type == "READS"


def test_sql_string_literal_does_not_create_spurious_table():
    text = (
        "       IDENTIFICATION DIVISION.\n"
        "       PROGRAM-ID. O362SQL2.\n"
        "       PROCEDURE DIVISION.\n"
        "       MAIN-PARA.\n"
        "           EXEC SQL\n"
        "               SELECT NAME FROM ACCOUNTS WHERE NOTE = 'JOIN FAKE-TABLE'\n"
        "           END-EXEC.\n"
        "           STOP RUN.\n"
    )
    _, blocks, edges, errors = _scan(text)
    assert errors == []
    assert blocks[0].tables == ["ACCOUNTS"]
    table_edges = [e for e in edges if not e.type.endswith("_COLUMN")]
    assert [e.dst_name for e in table_edges] == ["ACCOUNTS"]
    assert table_edges[0].type == "READS"
    # Die Zeichenkette nennt keine Spalte: gelesen werden nur NAME und NOTE.
    assert sorted(e.dst_name for e in edges if e.type == "READS_COLUMN") == [
        "ACCOUNTS.NAME",
        "ACCOUNTS.NOTE",
    ]


def test_insert_select_separates_target_and_source_table_access():
    text = (
        "       IDENTIFICATION DIVISION.\n"
        "       PROGRAM-ID. O362SQL3.\n"
        "       PROCEDURE DIVISION.\n"
        "       MAIN-PARA.\n"
        "           EXEC SQL\n"
        "               INSERT INTO TARGET-TABLE SELECT VALUE FROM SOURCE-TABLE\n"
        "           END-EXEC.\n"
        "           STOP RUN.\n"
    )
    _, blocks, edges, errors = _scan(text)
    assert errors == []
    assert blocks[0].tables == ["TARGET-TABLE", "SOURCE-TABLE"]
    target_edge = next(e for e in edges if e.dst_name == "TARGET-TABLE")
    source_edge = next(e for e in edges if e.dst_name == "SOURCE-TABLE")
    assert target_edge.type == "WRITES"
    assert source_edge.type == "READS"
