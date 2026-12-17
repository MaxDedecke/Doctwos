"""Assembler über Sprachgrenzen: COBOL-CALL und JCL-EXEC treffen Assembler-Abschnitte, COPY und Makroaufrufe
Member derselben Quelle, Systemmakros werden als extern gekennzeichnet."""

from __future__ import annotations

import pytest
from sqlalchemy import text

from assembler.parse import parse_assembler_file
from codena_models.database import CodeEdge, CodeEntity, KnowledgeSource
from db import SessionLocal
from jcl.parse import parse_jcl_file
from structure_persist import persist_parse_result
from tasks.edge_resolver import _mark_external_targets, _resolve_jcl_edges, _resolve_name_edges
from update_assembler_goldens import FIXTURE_ROOT


@pytest.fixture
def db_session():
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


def test_cobol_jcl_copy_and_macro_edges_resolve_to_assembler_members(db_session):
    team_id = db_session.execute(
        text("INSERT INTO teams (name, created_at) VALUES ('asm-team', now()) RETURNING id")
    ).scalar_one()
    project_id = db_session.execute(
        text(
            "INSERT INTO projects (name, team_id, created_at) "
            "VALUES ('asm-proj', :t, now()) RETURNING id"
        ),
        {"t": team_id},
    ).scalar_one()
    source = KnowledgeSource(name="asm", type="git", project_id=project_id, team_id=team_id)
    db_session.add(source)
    db_session.flush()
    try:

        def persist(path, result):
            persist_parse_result(
                db_session,
                project_id=project_id,
                source_id=source.id,
                file_path=path,
                content_hash=path,
                result=result,
            )

        for relative in (
            "carddemo/asm/COBDATFT.asm",
            "carddemo/asm/MVSWAIT.asm",
            "carddemo/maclib/ASMWAIT.mac",
            "carddemo/maclib/COCDATFT.mac",
        ):
            content = (FIXTURE_ROOT / relative).read_text(encoding="utf-8")
            persist(relative, parse_assembler_file(content, relative))
        jcl = "//WAITJOB  JOB\n//STEP1    EXEC PGM=MVSWAIT\n"
        persist("jcl/WAIT.jcl", parse_jcl_file(jcl, "jcl/WAIT.jcl"))
        program = CodeEntity(
            project_id=project_id,
            source_id=source.id,
            file_path="cbl/CBACT01C.cbl",
            name="CBACT01C",
            type="program",
            qualified_name="CBACT01C",
            start_line=1,
            end_line=300,
        )
        db_session.add(program)
        db_session.flush()
        call = CodeEdge(
            project_id=project_id,
            source_id=source.id,
            src_entity_id=program.id,
            dst_name="COBDATFT",
            type="CALL",
            resolution="unresolved",
            src_start_line=231,
        )
        db_session.add(call)
        db_session.flush()

        _resolve_name_edges(db_session, source.id)
        _resolve_jcl_edges(db_session, source.id)
        _mark_external_targets(db_session, source.id)

        def target(edge):
            row = db_session.get(CodeEntity, edge.dst_entity_id) if edge.dst_entity_id else None
            return (row.type, row.name, row.file_path) if row else None

        def edge_of(kind, name):
            return (
                db_session.query(CodeEdge)
                .filter_by(source_id=source.id, type=kind, dst_name=name)
                .one()
            )

        assert target(call) == ("asm_section", "COBDATFT", "carddemo/asm/COBDATFT.asm")
        assert target(edge_of("EXECUTES", "MVSWAIT")) == (
            "asm_section",
            "MVSWAIT",
            "carddemo/asm/MVSWAIT.asm",
        )
        assert target(edge_of("COPY", "COCDATFT")) == (
            "asm_source",
            "COCDATFT",
            "carddemo/maclib/COCDATFT.mac",
        )
        assert target(edge_of("USES_MACRO", "ASMWAIT")) == (
            "asm_macro",
            "ASMWAIT",
            "carddemo/maclib/ASMWAIT.mac",
        )
        stimer = edge_of("USES_MACRO", "STIMER")
        assert stimer.resolution == "unresolved"
        assert stimer.meta_json["external"] == {"category": "zos", "kind": "system_macro"}
        gotos = (
            db_session.query(CodeEdge)
            .filter_by(source_id=source.id, type="GOTO", dst_name="EXITL")
            .all()
        )
        assert len(gotos) == 2 and {target(g)[:2] for g in gotos} == {("asm_routine", "EXITL")}

        # Stufe 3: Felder des COPY-Members COCDATFT, adressiert über USING COREC,R2.
        writes = db_session.query(CodeEdge).filter_by(source_id=source.id, type="WRITES").all()
        by_field = {(e.dst_name, target(e)) for e in writes}
        assert ("COOUTDT", ("asm_field", "COOUTDT", "carddemo/maclib/COCDATFT.mac")) in by_field
        assert ("COERMSG", ("asm_field", "COERMSG", "carddemo/maclib/COCDATFT.mac")) in by_field
        assert ("SAVE", ("asm_field", "SAVE", "carddemo/asm/COBDATFT.asm")) in by_field
        reads = db_session.query(CodeEdge).filter_by(source_id=source.id, type="READS").all()
        assert all(e.resolution == "resolved" for e in reads + writes)
    finally:
        db_session.rollback()


def test_field_from_a_macro_layout_resolves_through_nested_macro_calls(db_session):
    """Stufe 3: PROG ruft IECDSECS, das IECSDSL1 holt; DS1DSNAM steht in der Definition von IECSDSL1."""
    team_id = db_session.execute(
        text("INSERT INTO teams (name, created_at) VALUES ('asm-team2', now()) RETURNING id")
    ).scalar_one()
    project_id = db_session.execute(
        text(
            "INSERT INTO projects (name, team_id, created_at) "
            "VALUES ('asm-proj2', :t, now()) RETURNING id"
        ),
        {"t": team_id},
    ).scalar_one()
    source = KnowledgeSource(name="asm2", type="git", project_id=project_id, team_id=team_id)
    db_session.add(source)
    db_session.flush()
    try:
        files = {
            "asm/PROG.asm": (
                "PROG     CSECT\n"
                "         USING DSCB,6\n"
                "         MVC   DS1DSNAM,NAME\n"
                "         CLI   OTHER,0\n"
                "         BR    14\n"
                "DSCB     DSECT\n"
                "         IECDSECS DSCB\n"
                "PROG2    CSECT\n"
                "NAME     DS    CL44\n"
                "         END\n"
            ),
            "maclib/IECDSECS.mac": "         MACRO\n         IECDSECS &A\n         IECSDSL1 (1)\n         MEND\n",
            "maclib/IECSDSL1.mac": (
                "         MACRO\n         IECSDSL1 &P\nDS1DSNAM DS    CL44\n         MEND\n"
            ),
            "maclib/UNUSED.mac": "         MACRO\n         UNUSED\nOTHER    DS    X\n         MEND\n",
        }
        for path, content in files.items():
            persist_parse_result(
                db_session,
                project_id=project_id,
                source_id=source.id,
                file_path=path,
                content_hash=path,
                result=parse_assembler_file(content, path),
            )
        _resolve_name_edges(db_session, source.id)
        edges = {
            e.dst_name: e
            for e in db_session.query(CodeEdge).filter(
                CodeEdge.source_id == source.id, CodeEdge.type.in_(("READS", "WRITES"))
            )
        }
        target = db_session.get(CodeEntity, edges["DS1DSNAM"].dst_entity_id)
        assert (target.type, target.file_path) == ("asm_field", "maclib/IECSDSL1.mac")
        # OTHER steht nur in einem Makro, das PROG nie aufruft: offen statt geraten.
        assert edges["OTHER"].resolution == "unresolved" and edges["OTHER"].dst_entity_id is None
    finally:
        db_session.rollback()
