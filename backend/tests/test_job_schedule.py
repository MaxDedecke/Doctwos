"""Zeitplan im Beweispaket (Auftrag 11.12.2026): wann läuft ein Job, wonach, was bleibt beim Abbruch stehen.

COBOL: Programm → JCL-Schritt (EXECUTES) → JCL-Member → Control-M-Job (SUBMITS), Abhängigkeit über Bedingungen
über Exportgrenzen hinweg. Java: Klasse → Skript (STARTS_JAVA) → IWS-Jobdefinition → Job im Jobstream.
"""

from codena_models.database import CodeEdge, CodeEntity
from services.job_schedule import jobs_for, job_schedule, prefer_schedule
from tests.test_mcp_server import (  # noqa: F401  (Fixture, wird per Name eingesetzt)
    _context,
    _use_test_session,
    mcp_project_context,
)
import mcp_server


def _entity(project_id, kind, name, qname, path, start, end=None, parent=None, meta=None):
    entity = CodeEntity(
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
    return entity


def _edge(project_id, kind, src, dst_name, line, meta=None, dst=None):
    return CodeEdge(
        project_id=project_id,
        src_entity_id=src.id,
        dst_entity_id=dst.id if dst is not None else None,
        dst_name=dst_name,
        type=kind,
        resolution="resolved" if dst is not None else "unresolved",
        src_start_line=line,
        src_end_line=line,
        meta_json={"language": "scheduler", **(meta or {})},
    )


def _job(project_id, flow, name, path, line, end, **meta):
    return _entity(
        project_id,
        "sched_job",
        name,
        f"{path}::job:{name}",
        path,
        line,
        end,
        flow,
        {
            "language": "scheduler",
            "scheduler": meta.pop("scheduler", "controlm"),
            "job": name,
            "flow": flow.name,
            "refs": [name.upper(), f"{flow.name.upper()}.{name.upper()}"],
            **meta,
        },
    )


def _flow(project_id, name, path, line, end, schedule=None, scheduler="controlm"):
    return _entity(
        project_id,
        "sched_flow",
        name,
        f"{path}::flow:{name}",
        path,
        line,
        end,
        meta={
            "language": "scheduler",
            "scheduler": scheduler,
            "flow": name,
            "schedule": schedule or {},
        },
    )


def _cobol_chain(db, project_id):
    """PAYCALC läuft in JCL PAY010, die Control-M-Job PAY010 startet; PAY010 wartet auf ACCT900 (anderer Export),
    PAY020 auf PAY010, und der IWS-Job BILLRUN folgt PAY020."""
    program = _entity(project_id, "program", "PAYCALC", "PAYCALC", "src/PAYCALC.cbl", 1, 90)
    jcl_file = _entity(
        project_id, "jcl_file", "PAY010.jcl", "jcl/PAY010.jcl", "jcl/PAY010.jcl", 1, 12
    )
    payroll = _flow(
        project_id, "PAYROLL", "sched/payroll.xml", 4, 30, {"rule_calendars": ["WORKDAYS"]}
    )
    accounts = _flow(project_id, "ACCOUNTS", "sched/accounts.xml", 3, 12)
    billing = _flow(project_id, "BILLING", "iws/billing.txt", 2, 10, scheduler="iws")
    db.add_all([program, jcl_file, payroll, accounts, billing])
    db.flush()
    jcl_job = _entity(
        project_id,
        "jcl_job",
        "PAY010",
        "jcl/PAY010.jcl::job:PAY010",
        "jcl/PAY010.jcl",
        1,
        12,
        jcl_file,
    )
    db.add(jcl_job)
    db.flush()
    step = _entity(
        project_id,
        "jcl_step",
        "STEP1",
        "jcl/PAY010.jcl::job:PAY010::step:STEP1",
        "jcl/PAY010.jcl",
        4,
        6,
        jcl_job,
    )
    pay010 = _job(
        project_id,
        payroll,
        "PAY010",
        "sched/payroll.xml",
        6,
        15,
        member="PAY010",
        library="PROD.JCL",
        schedule={"from_time": "0200", "weekdays": "1,2,3,4,5"},
        waits_for=["ACCT900-ENDED-OK"],
        sets=["PAY010-ENDED-OK"],
        on_failure=[{"code": "NOTOK", "action": "mail", "line": 13}],
    )
    pay020 = _job(project_id, payroll, "PAY020", "sched/payroll.xml", 16, 19, member="PAY020")
    acct900 = _job(project_id, accounts, "ACCT900", "sched/accounts.xml", 5, 9, member="ACCT900")
    billrun = _job(project_id, billing, "BILLRUN", "iws/billing.txt", 5, 6, scheduler="iws")
    db.add_all([step, pay010, pay020, acct900, billrun])
    db.flush()
    db.add_all(
        [
            CodeEdge(
                project_id=project_id,
                src_entity_id=step.id,
                dst_entity_id=program.id,
                dst_name="PAYCALC",
                type="EXECUTES",
                resolution="resolved",
                src_start_line=4,
                src_end_line=4,
                meta_json={
                    "language": "jcl",
                    "execution_kind": "program",
                    "target_program_name": "PAYCALC",
                },
            ),
            _edge(
                project_id,
                "SUBMITS",
                pay010,
                "PAY010",
                6,
                {"member": "PAY010", "target_kind": "jcl"},
            ),
            _edge(
                project_id,
                "SUBMITS",
                pay020,
                "PAY020",
                16,
                {"member": "PAY020", "target_kind": "jcl"},
            ),
            _edge(
                project_id,
                "WAITS_FOR",
                pay010,
                "ACCT900-ENDED-OK",
                9,
                {"condition": "ACCT900-ENDED-OK"},
            ),
            _edge(
                project_id,
                "SETS_CONDITION",
                pay010,
                "PAY010-ENDED-OK",
                10,
                {"condition": "PAY010-ENDED-OK", "sign": "+"},
            ),
            _edge(
                project_id,
                "WAITS_FOR",
                pay020,
                "PAY010-ENDED-OK",
                17,
                {"condition": "PAY010-ENDED-OK"},
            ),
            _edge(
                project_id,
                "SCHEDULED_AFTER",
                pay020,
                "PAY010",
                17,
                {"via": "condition", "condition": "PAY010-ENDED-OK", "predecessor_job": "PAY010"},
                pay010,
            ),
            _edge(
                project_id,
                "SETS_CONDITION",
                acct900,
                "ACCT900-ENDED-OK",
                7,
                {"condition": "ACCT900-ENDED-OK", "sign": "+"},
            ),
            _edge(
                project_id,
                "SCHEDULED_AFTER",
                billrun,
                "PAYROLL.PAY020",
                6,
                {"via": "follows", "predecessor_flow": "PAYROLL", "predecessor_job": "PAY020"},
            ),
            # Offener Verweis: niemand setzt diese Bedingung im Index.
            _edge(project_id, "WAITS_FOR", pay020, "GL-READY", 18, {"condition": "GL-READY"}),
        ]
    )
    db.flush()
    return program, pay010


def test_job_schedule_shows_when_what_runs_predecessors_and_what_stops(
    db_session,
    mcp_project_context,  # noqa: F811
):
    user, _outsider, project_id, _foreign = mcp_project_context
    _program, pay010 = _cobol_chain(db_session, project_id)
    db_session.commit()

    block = job_schedule(db_session, user, pay010)
    assert block["when"] == {
        "from_time": "0200",
        "weekdays": "1,2,3,4,5",
        "flow": {"rule_calendars": ["WORKDAYS"]},
    }
    assert block["defined_at"] == "sched/payroll.xml:6"
    [jcl] = block["runs"]["jcl"]
    assert jcl["cite"] == "jcl/PAY010.jcl:1"
    assert jcl["steps"] == [
        {
            "step": "STEP1",
            "program": "PAYCALC",
            "cite": "jcl/PAY010.jcl:4",
            "defined_at": "src/PAYCALC.cbl:1",
        }
    ]
    assert block["after"] == [
        {
            "job": "ACCT900",
            "cite": "sched/accounts.xml:5",
            "flow": "ACCOUNTS",
            "via": "condition",
            "condition": "ACCT900-ENDED-OK",
        }
    ]
    assert [(item["job"], item["via"]) for item in block["before"]] == [("PAY020", "condition")]
    stops = [(item["job"], item["depth"]) for item in block["if_it_fails"]["stops"]]
    assert stops == [("PAY020", 1), ("BILLRUN", 2)]
    assert block["on_failure"][0]["action"] == "mail"


def test_open_condition_is_named_as_a_gap(db_session, mcp_project_context):  # noqa: F811
    user, _outsider, project_id, _foreign = mcp_project_context
    _cobol_chain(db_session, project_id)
    db_session.commit()
    pay020 = (
        db_session.query(CodeEntity)
        .filter(CodeEntity.project_id == project_id, CodeEntity.name == "PAY020")
        .one()
    )
    block = job_schedule(db_session, user, pay020)
    assert [item["job"] for item in block["after"]] == ["PAY010"]
    assert block["unresolved_after"] == [
        {"ref": "GL-READY", "via": "condition", "cite": "sched/payroll.xml:18"}
    ]
    assert block["runs"] == {
        "member": "PAY020",
        "jcl": "unknown",
        "note": "JCL-Member PAY020 ist nicht im Index",
    }


def test_program_leads_to_its_scheduler_job_through_jcl(db_session, mcp_project_context):  # noqa: F811
    user, _outsider, project_id, _foreign = mcp_project_context
    program, _pay010 = _cobol_chain(db_session, project_id)
    db_session.commit()

    block = jobs_for(db_session, user, program)
    assert block["started_from"] == [
        {"from": "STEP1", "kind": "jcl_step", "cite": "jcl/PAY010.jcl:4"}
    ]
    [scheduled] = block["scheduled_as"]
    assert scheduled["job"] == "PAY010" and scheduled["flow"] == "PAYROLL"


def test_java_class_leads_to_its_iws_job_through_a_script(db_session, mcp_project_context):  # noqa: F811
    user, _outsider, project_id, _foreign = mcp_project_context
    main = _entity(
        project_id,
        "class",
        "ImportMain",
        "com.example.batch.ImportMain",
        "src/main/java/com/example/batch/ImportMain.java",
        5,
        40,
        meta={"language": "java"},
    )
    script = _entity(
        project_id, "shell_script", "run-import.sh", "bin/run-import.sh", "bin/run-import.sh", 1, 9
    )
    stream = _flow(project_id, "NIGHTLY", "iws/nightly.txt", 1, 8, {"at": "0100"}, scheduler="iws")
    defs = _entity(project_id, "sched_export", "jobs.txt", "iws/jobs.txt", "iws/jobs.txt", 1, 6)
    db_session.add_all([main, script, stream, defs])
    db_session.flush()
    in_stream = _job(
        project_id,
        stream,
        "IMPORT",
        "iws/nightly.txt",
        4,
        5,
        scheduler="iws",
        schedule={"at": "0130"},
    )
    definition = _entity(
        project_id,
        "sched_job",
        "IMPORT",
        "iws/jobs.txt::job:IMPORT",
        "iws/jobs.txt",
        1,
        4,
        defs,
        {
            "language": "scheduler",
            "scheduler": "iws",
            "job": "IMPORT",
            "definition": True,
            "script": "/opt/app/bin/run-import.sh",
            "refs": ["IMPORT"],
        },
    )
    db_session.add_all([in_stream, definition])
    db_session.flush()
    db_session.add_all(
        [
            CodeEdge(
                project_id=project_id,
                src_entity_id=script.id,
                dst_entity_id=main.id,
                dst_name="com.example.batch.ImportMain",
                type="STARTS_JAVA",
                resolution="resolved",
                src_start_line=7,
                src_end_line=7,
                meta_json={"language": "shell", "java_class": "com.example.batch.ImportMain"},
            ),
            _edge(
                project_id,
                "SUBMITS",
                definition,
                "RUN-IMPORT.SH",
                1,
                {"script": "/opt/app/bin/run-import.sh", "target_kind": "script"},
            ),
        ]
    )
    db_session.commit()

    block = jobs_for(db_session, user, main)
    assert block["started_from"] == [
        {"from": "run-import.sh", "kind": "shell_script", "cite": "bin/run-import.sh:7"}
    ]
    [scheduled] = block["scheduled_as"]
    assert scheduled["job"] == "IMPORT" and scheduled["flow"] == "NIGHTLY"
    assert scheduled["when"] == {"at": "0130", "flow": {"at": "0100"}}
    assert scheduled["runs"]["script"] == "/opt/app/bin/run-import.sh"
    assert scheduled["runs"]["script_at"] == ["bin/run-import.sh:1"]
    assert prefer_schedule([definition, in_stream], [definition, in_stream], asked=True) == [
        in_stream
    ]


def test_answer_context_answers_when_a_program_runs_in_one_call(
    db_session,
    mcp_project_context,  # noqa: F811
    monkeypatch,
):
    _use_test_session(monkeypatch, db_session)
    user, _outsider, project_id, _foreign = mcp_project_context
    _cobol_chain(db_session, project_id)
    db_session.commit()

    result = mcp_server.answer_context(
        _context(user.id),
        project_id=project_id,
        symbols=["PAYCALC"],
        question="Wann läuft PAYCALC und was bleibt stehen, wenn es abbricht?",
    )
    block = result["evidence"][0]["schedule"]
    job = block["scheduled_as"][0]
    assert job["job"] == "PAY010" and job["when"]["from_time"] == "0200"
    assert [item["job"] for item in job["if_it_fails"]["stops"]] == ["PAY020", "BILLRUN"]


def test_answer_context_prefers_the_scheduler_job_over_the_same_named_jcl(
    db_session,
    mcp_project_context,  # noqa: F811
    monkeypatch,
):
    _use_test_session(monkeypatch, db_session)
    user, _outsider, project_id, _foreign = mcp_project_context
    _cobol_chain(db_session, project_id)
    db_session.commit()

    result = mcp_server.answer_context(
        _context(user.id),
        project_id=project_id,
        symbols=["PAY010"],
        question="Was hängt von PAY010 ab?",
    )
    entry = next(e for e in result["evidence"] if e.get("schedule"))
    assert entry["schedule"]["job"] == "PAY010"
    assert entry["schedule"]["before"][0]["job"] == "PAY020"
