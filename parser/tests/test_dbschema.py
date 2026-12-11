"""Datenbankschema (Auftrag 11.12.2026, O-043): DDL, DCLGEN, Spaltenzugriffe in COBOL und SQL, JPA in Java."""

from cobol.parse import parse_copybook, parse_program
from dbschema.ddl import parse_ddl
from dbschema.dml import analyze, fetch_columns
from dbschema.tokens import tokenize
from java.parse import parse_java_file
from resources.sqlscript import parse_sql_file

DB2LOOK = """-- db2look -d PRODDB -e
--#SET TERMINATOR @
SET CURRENT SCHEMA = "PROD    "@
CREATE TABLE "PROD    "."CUSTOMER" (
  "CUST_ID" INTEGER NOT NULL ,
  "NAME" VARCHAR(40) NOT NULL WITH DEFAULT ,
  "BALANCE" DECIMAL(9,2) ,
  "UPDATED" TIMESTAMP WITH TIME ZONE NOT NULL WITH DEFAULT CURRENT TIMESTAMP )
  IN "DBX"."TSCUST"@
ALTER TABLE "PROD    "."CUSTOMER" ADD PRIMARY KEY ("CUST_ID")@
CREATE TABLE ORDERS (ORDER_ID INT PRIMARY KEY,
  CUST_ID INTEGER NOT NULL,
  AMOUNT DEC(11,2),
  CONSTRAINT FK1 FOREIGN KEY (CUST_ID) REFERENCES PROD.CUSTOMER (CUST_ID))@
COMMENT ON COLUMN PROD.CUSTOMER.BALANCE IS 'Kontostand in EUR'@
LABEL ON TABLE CUSTOMER IS 'Kunden'@
COMMENT ON ORDERS (AMOUNT IS 'Betrag')@
CREATE VIEW V_CUST AS SELECT C.CUST_ID, C.NAME AS KNAME FROM CUSTOMER C@
CREATE ALIAS KUNDE FOR PROD.CUSTOMER@
CREATE UNIQUE INDEX IX1 ON CUSTOMER (NAME)@
CREATE SEQUENCE SEQ1 START WITH 1@
"""


def test_db2look_export_yields_tables_columns_keys_and_comments_with_lines():
    result = parse_ddl(DB2LOOK)
    tables = {table.qualified: table for table in result.tables}
    customer = tables["PROD.CUSTOMER"]
    assert (customer.start_line, customer.end_line) == (4, 9)
    assert customer.tablespace == "DBX.TSCUST"
    assert customer.primary_key == ["CUST_ID"] and customer.label == "Kunden"
    columns = {column.name: column for column in customer.columns}
    assert columns["CUST_ID"].start_line == 5 and columns["CUST_ID"].primary_key
    assert columns["NAME"].data_type == "VARCHAR(40)" and not columns["NAME"].nullable
    assert columns["BALANCE"].data_type == "DECIMAL(9, 2)"
    assert columns["BALANCE"].comment == "Kontostand in EUR"
    assert columns["UPDATED"].data_type == "TIMESTAMP WITH TIME ZONE"
    assert columns["UPDATED"].default == "CURRENT TIMESTAMP"
    orders = tables["PROD.ORDERS"]  # SET CURRENT SCHEMA gilt für unqualifizierte Namen
    assert orders.foreign_keys[0]["table"] == "PROD.CUSTOMER"
    assert orders.column("CUST_ID").references == "PROD.CUSTOMER(CUST_ID)"
    assert orders.column("AMOUNT").comment == "Betrag"
    assert tables["PROD.V_CUST"].kind == "view"
    assert [c.name for c in tables["PROD.V_CUST"].columns] == ["CUST_ID", "KNAME"]
    assert tables["PROD.V_CUST"].sources == ["PROD.CUSTOMER"]
    assert tables["PROD.KUNDE"].target == "PROD.CUSTOMER"
    assert result.indexes[0].unique and result.indexes[0].columns == ["NAME"]
    assert [other.kind for other in result.others] == ["sequence"]


def _uses(sql: str, kind: str):
    return [
        (
            use.table.name if use.table else tuple(ref.name for ref in use.candidates),
            use.column,
            use.access,
            use.role,
            use.host_variables,
        )
        for use in analyze(tokenize(sql), kind).uses
    ]


def test_column_access_names_role_and_host_variable():
    assert _uses(
        "SELECT NAME, BALANCE INTO :WS-NAME, :WS-BAL :WS-IND FROM PROD.CUSTOMER WHERE CUST_ID = :WS-ID",
        "SELECT",
    ) == [
        ("CUSTOMER", "NAME", "read", "select", ["WS-NAME"]),
        ("CUSTOMER", "BALANCE", "read", "select", ["WS-BAL"]),
        ("CUSTOMER", "CUST_ID", "read", "where", []),
    ]
    assert _uses(
        "UPDATE CUSTOMER SET BALANCE = BALANCE + :AMT, UPDATED = CURRENT TIMESTAMP WHERE CUST_ID = :ID",
        "UPDATE",
    ) == [
        ("CUSTOMER", "BALANCE", "write", "set", ["AMT"]),
        ("CUSTOMER", "BALANCE", "read", "set", []),
        ("CUSTOMER", "UPDATED", "write", "set", []),
        ("CUSTOMER", "CUST_ID", "read", "where", []),
    ]
    assert _uses(
        "INSERT INTO ORDERS (ORDER_ID, AMOUNT) VALUES (:O-ID, :AMT)", "INSERT"
    ) == [
        ("ORDERS", "ORDER_ID", "write", "insert", ["O-ID"]),
        ("ORDERS", "AMOUNT", "write", "insert", ["AMT"]),
    ]


def test_unqualified_column_of_several_tables_stays_open_with_candidates():
    uses = _uses(
        "SELECT AMOUNT INTO :A FROM CUSTOMER C, ORDERS O WHERE O.CUST_ID = C.CUST_ID", "SELECT"
    )
    assert uses[0] == (("CUSTOMER", "ORDERS"), "AMOUNT", "read", "select", ["A"])
    assert ("ORDERS", "CUST_ID", "read", "where", []) in uses
    assert ("CUSTOMER", "CUST_ID", "read", "where", []) in uses


def test_fetch_maps_cursor_columns_to_host_variables_by_position():
    cursor = analyze(
        tokenize("DECLARE C1 CURSOR FOR SELECT C.CUST_ID, COALESCE(C.NAME, ' ') FROM CUSTOMER C"),
        "DECLARE_CURSOR",
    )
    fetched = fetch_columns(tokenize("FETCH C1 INTO :A, :B"), cursor.select_items)
    assert [(u.column, u.host_variables) for u in fetched] == [("CUST_ID", ["A"]), ("NAME", ["B"])]


PROGRAM = """       IDENTIFICATION DIVISION.
       PROGRAM-ID. CUSTUPD.
       DATA DIVISION.
       WORKING-STORAGE SECTION.
       01 WS-ID      PIC S9(9) COMP.
       01 WS-BAL     PIC S9(7)V99 COMP-3.
       01 WS-NAME    PIC X(40).
           EXEC SQL DECLARE C1 CURSOR FOR
              SELECT CUST_ID, NAME FROM CUSTOMER
      * Kommentar im Block
              WHERE BALANCE > 0
           END-EXEC.
       PROCEDURE DIVISION.
       MAIN-PARA.
           EXEC SQL
             UPDATE CUSTOMER
                SET BALANCE = :WS-BAL
              WHERE CUST_ID = :WS-ID
           END-EXEC.
           EXEC SQL FETCH C1 INTO :WS-ID, :WS-NAME END-EXEC.
           GOBACK.
"""


def test_cobol_sql_blocks_report_column_access_at_the_physical_line():
    result = parse_program(PROGRAM, "src/CUSTUPD.cbl")
    edges = {
        (edge.type, edge.src_name, edge.dst_name): edge
        for edge in result.edges
        if edge.type in {"READS_COLUMN", "WRITES_COLUMN"}
    }
    write = edges[("WRITES_COLUMN", "CUSTUPD.SQL-BLOCK@15", "CUSTOMER.BALANCE")]
    assert write.src_start_line == 17  # SET-Zeile, nicht die Zeile von EXEC SQL oder UPDATE
    assert write.meta["operation"] == "UPDATE" and write.meta["operand_role"] == "set"
    assert write.meta["host_variables"] == ["WS-BAL"]
    assert edges[("READS_COLUMN", "CUSTUPD.SQL-BLOCK@15", "CUSTOMER.CUST_ID")].src_start_line == 18
    # Die Kommentarzeile im Block verschiebt die Zeile der WHERE-Bedingung nicht.
    assert edges[("READS_COLUMN", "CUSTUPD.SQL-BLOCK@8", "CUSTOMER.BALANCE")].src_start_line == 11
    assert edges[("READS_COLUMN", "CUSTUPD.SQL-BLOCK@8", "CUSTOMER.NAME")].src_start_line == 9
    fetch = edges[("READS_COLUMN", "CUSTUPD.SQL-BLOCK@20", "CUSTOMER.NAME")]
    assert fetch.meta["operand_role"] == "fetch" and fetch.meta["host_variables"] == ["WS-NAME"]


DCLGEN = """      * DCLGEN TABLE(PROD.CUSTOMER)
           EXEC SQL DECLARE PROD.CUSTOMER TABLE
           ( CUST_ID                        INTEGER NOT NULL,
             NAME                           VARCHAR(40) NOT NULL,
             BALANCE                        DECIMAL(9, 2)
           ) END-EXEC.
       01  DCLCUSTOMER.
           10 CUST-ID              PIC S9(9) USAGE COMP.
           10 BALANCE              PIC S9(7)V9(2) USAGE COMP-3.
"""


def test_dclgen_member_declares_table_and_columns():
    result = parse_copybook(DCLGEN, "copy/DCLCUST.cpy")
    entities = {e.qualified_name: e for e in result.entities}
    table = entities["DCLCUST.DB-TABLE@PROD.CUSTOMER"]
    assert table.type == "db_table" and table.meta["origin"] == "dclgen"
    assert table.meta["schema"] == "PROD" and table.meta["column_count"] == 3
    balance = entities["DCLCUST.DB-TABLE@PROD.CUSTOMER.BALANCE"]
    assert (balance.type, balance.start_line, balance.meta["data_type"]) == (
        "db_column",
        5,
        "DECIMAL(9, 2)",
    )
    assert entities["DCLCUST.SQL-BLOCK@2"].meta["statement_type"] == "DECLARE_TABLE"


def test_sql_script_holds_schema_and_column_writes_of_its_statements():
    source = (
        "SET CURRENT SCHEMA = PROD;\n"
        "CREATE TABLE CUSTOMER (\n  CUST_ID INTEGER NOT NULL,\n  BALANCE DECIMAL(9,2));\n"
        "UPDATE CUSTOMER SET BALANCE = 0\n WHERE CUST_ID = 4711;\n"
    )
    result = parse_sql_file(source, "db/schema.sql")
    entities = {e.qualified_name: e for e in result.entities}
    assert entities["db/schema.sql::table:PROD.CUSTOMER"].type == "db_table"
    assert entities["db/schema.sql::table:PROD.CUSTOMER.BALANCE"].start_line == 4
    writes = [e for e in result.edges if e.type == "WRITES_COLUMN"]
    assert [(e.dst_name, e.src_start_line) for e in writes] == [("CUSTOMER.BALANCE", 5)]


JPA = """package demo;

import jakarta.persistence.*;

@Entity
@Table(name = "CUSTOMER", schema = "PROD")
public class Customer {
    @Id
    @Column(name = "CUST_ID")
    private Long id;
    private java.math.BigDecimal accountBalance;
    @Transient
    private String display;
    private static final long serialVersionUID = 1L;
    @OneToMany(mappedBy = "customer")
    private java.util.List<Order> orders;
}
"""


def test_jpa_entity_maps_class_to_table_and_fields_to_columns():
    result = parse_java_file(JPA, "src/main/java/demo/Customer.java")
    table = next(e for e in result.edges if e.type == "MAPS_TO_TABLE")
    assert table.dst_name == "PROD.CUSTOMER" and table.meta["naming"] == "explicit"
    columns = {e.src_name.rsplit("#", 1)[-1]: e for e in result.edges if e.type == "MAPS_TO_COLUMN"}
    assert set(columns) == {"id", "accountBalance"}
    assert columns["id"].dst_name == "CUSTOMER.CUST_ID"
    balance = columns["accountBalance"]
    assert balance.meta["naming"] == "default"
    assert balance.meta["alternatives"] == ["ACCOUNT_BALANCE"]


def test_jpa_table_name_from_a_string_constant_of_the_same_class():
    source = """package demo;
import jakarta.persistence.*;
@Entity
@Table(name = JPAUser.TABLE)
public class JPAUser {
    public static final String TABLE = "SyncopeUser";
    @Column(nullable = true)
    private String token;
}
"""
    result = parse_java_file(source, "src/main/java/demo/JPAUser.java")
    table = next(e for e in result.edges if e.type == "MAPS_TO_TABLE")
    assert table.dst_name == "SYNCOPEUSER" and table.meta["naming"] == "explicit"
    column = next(e for e in result.edges if e.type == "MAPS_TO_COLUMN")
    assert column.dst_name == "SYNCOPEUSER.TOKEN" and column.meta["naming"] == "default"
