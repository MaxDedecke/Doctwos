"""Datenbankherkunft im Beweispaket (Auftrag 11.12.2026, O-043): COBOL und Java gegen dasselbe Schema."""

from codena_models.database import CodeEdge, CodeEntity
from services.db_schema import column_lineage, prefer_schema, table_usage, unit_tables
from tests.test_mcp_server import (  # noqa: F401  (Fixture, wird per Name eingesetzt)
    _context,
    _use_test_session,
    mcp_project_context,
)
import mcp_server


def _entity(project_id, kind, name, qname, path, start, end=None, parent=None, meta=None):
    return CodeEntity(
        project_id=project_id,
        type=kind,
        name=name,
        qualified_name=qname,
        file_path=path,
        start_line=start,
        end_line=end or start,
        parent_id=parent.id if parent is not None else None,
        meta_json=meta,
    )


def _schema(db, project_id):
    """PROD.CUSTOMER aus DDL (Repository „schema“) und dieselbe Tabelle aus einem DCLGEN-Member."""
    script = _entity(
        project_id, "sql_script", "customer.sql", "db/customer.sql", "db/customer.sql", 1, 9
    )
    db.add(script)
    db.flush()
    table = _entity(
        project_id,
        "db_table",
        "CUSTOMER",
        "db/customer.sql::table:PROD.CUSTOMER",
        "db/customer.sql",
        2,
        6,
        script,
        {
            "language": "sql",
            "origin": "ddl",
            "object_type": "table",
            "schema": "PROD",
            "sql_name": "PROD.CUSTOMER",
            "table": "CUSTOMER",
            "primary_key": ["CUST_ID"],
        },
    )
    db.add(table)
    db.flush()
    columns = {}
    for line, (name, data_type) in enumerate(
        (("CUST_ID", "INTEGER"), ("BALANCE", "DECIMAL(9, 2)"), ("STATUS", "CHAR(1)")), start=3
    ):
        columns[name] = _entity(
            project_id,
            "db_column",
            name,
            f"db/customer.sql::table:PROD.CUSTOMER.{name}",
            "db/customer.sql",
            line,
            parent=table,
            meta={
                "language": "sql",
                "table": "CUSTOMER",
                "schema": "PROD",
                "data_type": data_type,
                "nullable": name != "CUST_ID",
                "position": line - 2,
                "origin": "ddl",
            },
        )
    orders = _entity(
        project_id,
        "db_table",
        "ORDERS",
        "db/customer.sql::table:PROD.ORDERS",
        "db/customer.sql",
        7,
        9,
        script,
        {"origin": "ddl", "schema": "PROD", "sql_name": "PROD.ORDERS", "table": "ORDERS"},
    )
    dclgen = _entity(
        project_id,
        "db_table",
        "CUSTOMER",
        "DCLCUST.DB-TABLE@PROD.CUSTOMER",
        "copy/DCLCUST.cpy",
        2,
        6,
        meta={
            "origin": "dclgen",
            "schema": "PROD",
            "sql_name": "PROD.CUSTOMER",
            "table": "CUSTOMER",
        },
    )
    db.add_all([*columns.values(), orders, dclgen])
    db.flush()
    db.add(
        _entity(
            project_id,
            "db_column",
            "AMOUNT",
            "db/customer.sql::table:PROD.ORDERS.AMOUNT",
            "db/customer.sql",
            8,
            parent=orders,
            meta={"table": "ORDERS", "schema": "PROD", "origin": "ddl"},
        )
    )
    db.flush()
    return table, columns, dclgen


def _cobol(db, project_id):
    program = _entity(project_id, "program", "CUSTUPD", "CUSTUPD", "src/CUSTUPD.cbl", 1, 40)
    db.add(program)
    db.flush()
    paragraph = _entity(
        project_id,
        "paragraph",
        "2000-BOOK",
        "CUSTUPD.2000-BOOK",
        "src/CUSTUPD.cbl",
        20,
        30,
        program,
    )
    update = _entity(
        project_id,
        "sql_block",
        "SQL-BLOCK@22",
        "CUSTUPD.SQL-BLOCK@22",
        "src/CUSTUPD.cbl",
        22,
        25,
        program,
    )
    select = _entity(
        project_id,
        "sql_block",
        "SQL-BLOCK@26",
        "CUSTUPD.SQL-BLOCK@26",
        "src/CUSTUPD.cbl",
        26,
        29,
        program,
    )
    ref = _entity(
        project_id,
        "sql_table",
        "CUSTOMER",
        "CUSTUPD.SQL-TABLE@CUSTOMER",
        "src/CUSTUPD.cbl",
        22,
        25,
        program,
    )
    field = _entity(
        project_id, "data_item", "WS-BAL", "CUSTUPD.WS-BAL", "src/CUSTUPD.cbl", 8, 8, program
    )
    db.add_all([paragraph, update, select, ref, field])
    db.flush()

    def column_edge(kind, block, dst, line, meta):
        return CodeEdge(
            project_id=project_id,
            src_entity_id=block.id,
            dst_name=dst,
            type=kind,
            resolution="unresolved",
            src_start_line=line,
            src_end_line=line,
            meta_json={"language": "sql", "host_language": "cobol", "program": "CUSTUPD", **meta},
        )

    db.add_all(
        [
            CodeEdge(
                project_id=project_id,
                src_entity_id=paragraph.id,
                dst_entity_id=update.id,
                dst_name=update.name,
                type="CONTAINS",
                resolution="resolved",
                src_start_line=22,
                src_end_line=25,
            ),
            CodeEdge(
                project_id=project_id,
                src_entity_id=update.id,
                dst_entity_id=ref.id,
                dst_name="CUSTOMER",
                type="WRITES",
                resolution="resolved",
                src_start_line=22,
                src_end_line=25,
            ),
            column_edge(
                "WRITES_COLUMN",
                update,
                "CUSTOMER.BALANCE",
                23,
                {
                    "table": "CUSTOMER",
                    "column": "BALANCE",
                    "operation": "UPDATE",
                    "operand_role": "set",
                    "host_variables": ["WS-BAL"],
                },
            ),
            column_edge(
                "READS_COLUMN",
                update,
                "CUSTOMER.CUST_ID",
                24,
                {
                    "table": "CUSTOMER",
                    "column": "CUST_ID",
                    "operation": "UPDATE",
                    "operand_role": "where",
                },
            ),
            # SELECT STATUS … FROM CUSTOMER, ORDERS: nur CUSTOMER hat STATUS, also gehört die Spalte dorthin.
            column_edge(
                "READS_COLUMN",
                select,
                "STATUS",
                27,
                {
                    "column": "STATUS",
                    "operation": "SELECT",
                    "operand_role": "select",
                    "candidates": ["CUSTOMER", "ORDERS"],
                    "host_variables": ["WS-STAT"],
                },
            ),
        ]
    )
    db.flush()
    return program, field


def _java(db, project_id):
    cls = _entity(
        project_id,
        "class",
        "Customer",
        "demo.Customer",
        "src/main/java/demo/Customer.java",
        6,
        20,
        meta={"language": "java"},
    )
    db.add(cls)
    db.flush()
    balance = _entity(
        project_id,
        "field",
        "accountBalance",
        "demo.Customer#accountBalance",
        "src/main/java/demo/Customer.java",
        11,
        parent=cls,
        meta={"language": "java"},
    )
    db.add(balance)
    db.flush()
    db.add_all(
        [
            CodeEdge(
                project_id=project_id,
                src_entity_id=cls.id,
                dst_name="PROD.CUSTOMER",
                type="MAPS_TO_TABLE",
                resolution="unresolved",
                src_start_line=6,
                src_end_line=6,
                meta_json={
                    "language": "sql",
                    "host_language": "java",
                    "table": "CUSTOMER",
                    "schema": "PROD",
                    "naming": "explicit",
                },
            ),
            CodeEdge(
                project_id=project_id,
                src_entity_id=balance.id,
                dst_name="CUSTOMER.ACCOUNTBALANCE",
                type="MAPS_TO_COLUMN",
                resolution="unresolved",
                src_start_line=11,
                src_end_line=11,
                meta_json={
                    "language": "sql",
                    "host_language": "java",
                    "table": "CUSTOMER",
                    "column": "ACCOUNTBALANCE",
                    "alternatives": ["ACCOUNT_BALANCE"],
                    "naming": "default",
                },
            ),
            CodeEdge(
                project_id=project_id,
                src_entity_id=balance.id,
                dst_name="CUSTOMER.BALANCE",
                type="MAPS_TO_COLUMN",
                resolution="unresolved",
                src_start_line=10,
                src_end_line=10,
                meta_json={
                    "language": "sql",
                    "host_language": "java",
                    "table": "CUSTOMER",
                    "column": "BALANCE",
                    "naming": "explicit",
                },
            ),
        ]
    )
    db.flush()
    return cls


def test_column_lineage_names_cobol_writer_with_paragraph_and_host_variable(
    db_session,
    mcp_project_context,  # noqa: F811
):
    user, _outsider, project_id, _foreign = mcp_project_context
    _table, columns, _dclgen = _schema(db_session, project_id)
    _cobol(db_session, project_id)
    _java(db_session, project_id)
    db_session.commit()

    balance = column_lineage(db_session, user, columns["BALANCE"])
    assert balance["column"] == "PROD.CUSTOMER.BALANCE"
    assert balance["defined_at"] == "db/customer.sql:4" and balance["data_type"] == "DECIMAL(9, 2)"
    assert balance["writes"] == [
        {
            "unit": "CUSTUPD",
            "access": "write",
            "via": "sql",
            "cite": "src/CUSTUPD.cbl:23",
            "column": "BALANCE",
            "operation": "UPDATE",
            "role": "set",
            "routine": "2000-BOOK",
            "host_variables": ["WS-BAL"],
        }
    ]
    assert [item["unit"] for item in balance["mapped_by"]] == ["Customer.accountBalance"]

    status = column_lineage(db_session, user, columns["STATUS"])
    # Zwei Tabellen in der Anweisung, aber nur CUSTOMER hat STATUS: die Zuordnung ist sicher.
    assert status["reads"][0]["cite"] == "src/CUSTUPD.cbl:27"
    assert "certainty" not in status["reads"][0]


def test_table_usage_merges_ddl_and_dclgen_and_lists_programs_and_jpa(
    db_session,
    mcp_project_context,  # noqa: F811
):
    user, _outsider, project_id, _foreign = mcp_project_context
    table, _columns, dclgen = _schema(db_session, project_id)
    _cobol(db_session, project_id)
    _java(db_session, project_id)
    db_session.commit()

    for entity in (table, dclgen):
        usage = table_usage(db_session, user, entity)
        assert usage["table"] == "PROD.CUSTOMER"
        assert usage["defined_at"] == "db/customer.sql:2" and usage["origin"] == "ddl"
        assert [c["name"] for c in usage["columns"]] == ["CUST_ID", "BALANCE", "STATUS"]
    users = {(item["unit"], item["access"]): item for item in usage["used_by"]}
    assert users[("CUSTUPD", "write")]["columns"] == ["BALANCE"]
    assert users[("Customer", "map")]["via"] == "jpa"
    assert prefer_schema([dclgen, table], asked=True) == [table]


def test_unit_tables_for_a_program_and_a_jpa_class(db_session, mcp_project_context):  # noqa: F811
    user, _outsider, project_id, _foreign = mcp_project_context
    _schema(db_session, project_id)
    program, _field = _cobol(db_session, project_id)
    cls = _java(db_session, project_id)
    db_session.commit()

    cobol = unit_tables(db_session, user, program)
    customer = cobol["tables"][0]
    assert customer["table"] == "PROD.CUSTOMER" and customer["defined_at"] == "db/customer.sql:2"
    assert customer["writes"] == [
        {"column": "BALANCE", "cite": "src/CUSTUPD.cbl:23", "host_variables": ["WS-BAL"]}
    ]
    assert cobol["unresolved_columns"][0]["column"] == "STATUS"

    java = unit_tables(db_session, user, cls)
    mapped = {item["column"]: item for item in java["tables"][0]["mapped"]}
    assert mapped["BALANCE"]["cite"] == "src/main/java/demo/Customer.java:10"


def test_answer_context_answers_who_writes_a_column_in_one_call(
    db_session,
    mcp_project_context,  # noqa: F811
    monkeypatch,
):
    _use_test_session(monkeypatch, db_session)
    user, _outsider, project_id, _foreign = mcp_project_context
    _schema(db_session, project_id)
    _cobol(db_session, project_id)
    _java(db_session, project_id)
    db_session.commit()

    result = mcp_server.answer_context(
        _context(user.id),
        project_id=project_id,
        question="Wer schreibt in die Spalte BALANCE der Tabelle CUSTOMER?",
    )
    blocks = [entry.get("database") for entry in result["evidence"] if entry.get("database")]
    column = next(block for block in blocks if "column" in block)
    assert column["column"] == "PROD.CUSTOMER.BALANCE"
    assert column["writes"][0]["cite"] == "src/CUSTUPD.cbl:23"
    assert column["mapped_by"][0]["cite"].startswith("src/main/java/demo/Customer.java:")


def test_answer_context_shows_which_columns_fill_a_cobol_field(
    db_session,
    mcp_project_context,  # noqa: F811
    monkeypatch,
):
    _use_test_session(monkeypatch, db_session)
    user, _outsider, project_id, _foreign = mcp_project_context
    _schema(db_session, project_id)
    _cobol(db_session, project_id)
    db_session.commit()

    result = mcp_server.answer_context(
        _context(user.id),
        project_id=project_id,
        symbols=["WS-BAL"],
        question="In welche Tabellenspalte schreibt CUSTUPD das Feld WS-BAL?",
    )
    entry = next(e for e in result["evidence"] if e.get("database"))
    assert entry["database"]["stored_in_columns"][0]["column"] == "CUSTOMER.BALANCE"
