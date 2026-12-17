"""Regression coverage for the agent's directed call-flow tool."""

from codena_models.database import CodeEdge, CodeEntity, KnowledgeSource
from services.call_flow import trace_call_flow
from api.callgraph import _focus
import pytest


def test_trace_call_flow_follows_only_the_requested_direction(db_session, test_project, test_team):
    source = KnowledgeSource(
        name="call-flow-source",
        type="Git",
        url="https://example.test/call-flow.git",
        branch="main",
        project_id=test_project,
        team_id=test_team,
    )
    db_session.add(source)
    db_session.flush()
    endpoint = CodeEntity(
        project_id=test_project,
        source_id=source.id,
        file_path="api.py",
        name="get_order",
        qualified_name="get_order",
        type="function",
        start_line=10,
        end_line=20,
    )
    service = CodeEntity(
        project_id=test_project,
        source_id=source.id,
        file_path="service.py",
        name="load_order",
        qualified_name="load_order",
        type="function",
        start_line=30,
        end_line=40,
    )
    repository = CodeEntity(
        project_id=test_project,
        source_id=source.id,
        file_path="repository.py",
        name="find_order",
        qualified_name="find_order",
        type="function",
        start_line=50,
        end_line=60,
    )
    caller = CodeEntity(
        project_id=test_project,
        source_id=source.id,
        file_path="job.py",
        name="warm_cache",
        qualified_name="warm_cache",
        type="function",
        start_line=1,
        end_line=8,
    )
    db_session.add_all([endpoint, service, repository, caller])
    db_session.flush()
    db_session.add_all(
        [
            CodeEdge(
                project_id=test_project,
                source_id=source.id,
                src_entity_id=endpoint.id,
                dst_entity_id=service.id,
                dst_name="load_order",
                type="CALLS",
                resolution="resolved",
            ),
            CodeEdge(
                project_id=test_project,
                source_id=source.id,
                src_entity_id=service.id,
                dst_entity_id=repository.id,
                dst_name="find_order",
                type="CALLS",
                resolution="resolved",
            ),
            CodeEdge(
                project_id=test_project,
                source_id=source.id,
                src_entity_id=caller.id,
                dst_entity_id=endpoint.id,
                dst_name="get_order",
                type="CALLS",
                resolution="resolved",
            ),
        ]
    )
    db_session.commit()
    try:
        flow = trace_call_flow(
            db_session,
            project_id=test_project,
            entity_id=endpoint.id,
            hops=99,
            direction="outgoing",
        )

        assert flow["hops"] == 5
        assert {node["id"] for node in flow["nodes"]} == {endpoint.id, service.id, repository.id}
        assert {(edge["source"], edge["target"]) for edge in flow["edges"]} == {
            (endpoint.id, service.id),
            (service.id, repository.id),
        }
        assert "flowchart TD" in flow["mermaid"]
        assert "get_order (function)" in flow["mermaid"]
    finally:
        db_session.query(KnowledgeSource).filter(KnowledgeSource.id == source.id).delete()
        db_session.commit()


def test_resource_flow_preserves_types_evidence_and_open_targets(
    db_session, test_project, test_team
):
    source = KnowledgeSource(
        name="resource-flow", type="Git", project_id=test_project, team_id=test_team
    )
    db_session.add(source)
    db_session.flush()
    nodes = [
        CodeEntity(
            project_id=test_project,
            source_id=source.id,
            file_path=path,
            name=name,
            qualified_name=name,
            type=kind,
            start_line=1,
            end_line=5,
        )
        for path, name, kind in [
            ("run.sh", "run", "shell_script"),
            ("Main.java", "main", "method"),
            ("report.xsl", "report", "xslt_stylesheet"),
        ]
    ]
    db_session.add_all(nodes)
    db_session.flush()
    for src, dst, kind, status, reason in [
        (nodes[0], nodes[1], "STARTS_JAVA", "resolved", "exact_resource_target"),
        (nodes[1], nodes[2], "USES_RESOURCE", "resolved", "exact_resource_target"),
        (nodes[1], None, "USES_RESOURCE", "unresolved", "resource_target_not_found"),
    ]:
        db_session.add(
            CodeEdge(
                project_id=test_project,
                source_id=source.id,
                src_entity_id=src.id,
                dst_entity_id=dst.id if dst else None,
                dst_name=dst.name if dst else "missing.jsp",
                type=kind,
                resolution=status,
                src_start_line=3,
                src_end_line=3,
                meta_json={"resolution_reason": reason, "source_file_path": src.file_path},
            )
        )
    db_session.commit()
    try:
        for graph in [
            trace_call_flow(db_session, project_id=test_project, entity_id=nodes[0].id),
            _focus(db_session, nodes[0].id, 3),
        ]:
            edges = graph["edges"]
            assert len(edges) == 3
            assert {edge["type"] for edge in edges} == {"STARTS_JAVA", "USES_RESOURCE"}
            assert all(edge["start_line"] == 3 for edge in edges)
            assert (
                next(edge for edge in edges if edge["target"] is None)["meta"]["resolution_reason"]
                == "resource_target_not_found"
            )
        execution = trace_call_flow(
            db_session, project_id=test_project, entity_id=nodes[0].id, scope="execution"
        )
        # O-349: "dependencies" folgt nur Abhaengigkeitskanten. Vom Shell-Skript fuehrt
        # nur die Ausfuehrungskante STARTS_JAVA weg, die Ressourcen haengen an Main.java.
        dependencies = trace_call_flow(
            db_session, project_id=test_project, entity_id=nodes[1].id, scope="dependencies"
        )
        assert {edge["type"] for edge in execution["edges"]} == {"STARTS_JAVA"}
        assert {edge["type"] for edge in dependencies["edges"]} == {"USES_RESOURCE"}
    finally:
        db_session.query(KnowledgeSource).filter(KnowledgeSource.id == source.id).delete()
        db_session.commit()


def test_execute_edges_are_classified_by_language_metadata(db_session, test_project):
    step = CodeEntity(project_id=test_project, name="STEP1", type="jcl_step", file_path="JOB.jcl")
    jcl_target = CodeEntity(
        project_id=test_project, name="PROGRAM1", type="program", file_path="PROGRAM1.cbl"
    )
    cobol_operation = CodeEntity(
        project_id=test_project, name="EXEC-SQL", type="exec_operation", file_path="PROGRAM1.cbl"
    )
    db_session.add_all([step, jcl_target, cobol_operation])
    db_session.flush()
    edges = [
        CodeEdge(
            project_id=test_project,
            src_entity_id=step.id,
            dst_entity_id=jcl_target.id,
            dst_name="PROGRAM1",
            type="EXECUTES",
            resolution="resolved",
            meta_json={"language": "jcl"},
        ),
        CodeEdge(
            project_id=test_project,
            src_entity_id=step.id,
            dst_entity_id=cobol_operation.id,
            dst_name="EXEC-SQL",
            type="EXECUTES",
            resolution="resolved",
            meta_json={"language": "cobol"},
        ),
    ]
    db_session.add_all(edges)
    db_session.commit()
    try:
        execution = trace_call_flow(
            db_session, project_id=test_project, entity_id=step.id, scope="execution"
        )
        dependencies = trace_call_flow(
            db_session, project_id=test_project, entity_id=step.id, scope="dependencies"
        )
        assert [edge["target"] for edge in execution["edges"]] == [jcl_target.id]
        assert [edge["target"] for edge in dependencies["edges"]] == [cobol_operation.id]
    finally:
        db_session.query(CodeEdge).filter(CodeEdge.id.in_([edge.id for edge in edges])).delete(
            synchronize_session=False
        )
        db_session.query(CodeEntity).filter(
            CodeEntity.project_id == test_project,
            CodeEntity.id.in_([step.id, jcl_target.id, cobol_operation.id]),
        ).delete(synchronize_session=False)
        db_session.commit()


@pytest.mark.parametrize("mode", ["main", "single", "ambiguous", "empty", "incoming"])
def test_java_class_entry_selection(db_session, test_project, test_team, mode):
    source = KnowledgeSource(
        name="java-entry", type="Git", project_id=test_project, team_id=test_team
    )
    db_session.add(source)
    db_session.flush()
    root = CodeEntity(
        project_id=test_project,
        source_id=source.id,
        file_path="QueryTransaction.java",
        name="QueryTransaction",
        qualified_name="QueryTransaction",
        type="class",
        start_line=1,
    )
    db_session.add(root)
    db_session.flush()
    methods = []
    for index, name in enumerate(
        [] if mode == "empty" else ["main"] if mode == "single" else ["main", "execute"]
    ):
        method = CodeEntity(
            project_id=test_project,
            source_id=source.id,
            file_path=root.file_path,
            parent_id=root.id,
            name=name,
            qualified_name=f"QueryTransaction#{name}()",
            type="method",
            start_line=index + 2,
            meta_json={
                "modifiers": ["public", "static"],
                "return_type": "void",
                "parameter_types": ["String[]"],
            }
            if mode == "main" and name == "main"
            else {},
        )
        db_session.add(method)
        methods.append(method)
    db_session.flush()
    if methods:
        db_session.add(
            CodeEdge(
                project_id=test_project,
                source_id=source.id,
                src_entity_id=methods[0].id,
                dst_name="externalService",
                type="CALLS",
                resolution="unresolved",
            )
        )
    db_session.commit()
    try:
        flow = trace_call_flow(
            db_session,
            project_id=test_project,
            entity_id=root.id,
            direction="incoming" if mode == "incoming" else "outgoing",
        )
        assert flow["requested_root"]["id"] == root.id
        if mode in {"main", "single"}:
            assert flow["root"]["id"] == methods[0].id
            assert flow["entry_resolution"] == (
                "unique_java_main" if mode == "main" else "only_method"
            )
            assert flow["edges"][0]["resolution"] == "unresolved"
            assert "main (method)" in flow["mermaid"]
        elif mode == "ambiguous":
            assert flow["status"] == "entry_point_selection_required"
            assert {item["id"] for item in flow["entry_candidates"]} == {
                method.id for method in methods
            }
            assert flow["mermaid"] == ""
        else:
            assert flow["root"]["id"] == root.id
            assert flow["status"] == "no_indexed_calls"
            assert flow["notice"]
            if mode == "incoming":
                assert "direction=outgoing" in flow["notice"]
        assert "error" in trace_call_flow(db_session, project_id=-1, entity_id=root.id)
    finally:
        db_session.query(KnowledgeSource).filter(KnowledgeSource.id == source.id).delete()
        db_session.commit()


def test_include_tests_false_hides_callers_from_test_code(db_session, test_project, test_team):
    """O-377: Aufrufer aus Testcode dürfen Impact-/Caller-Fragen nicht überdecken."""
    source = KnowledgeSource(
        name="call-flow-tests",
        type="Git",
        url="https://example.test/t.git",
        branch="main",
        project_id=test_project,
        team_id=test_team,
    )
    db_session.add(source)
    db_session.flush()

    def entity(path, name):
        item = CodeEntity(
            project_id=test_project,
            source_id=source.id,
            file_path=path,
            name=name,
            qualified_name=name,
            type="method",
            start_line=1,
            end_line=5,
        )
        db_session.add(item)
        db_session.flush()
        return item

    target = entity("core/src/main/java/OrderService.java", "load")
    prod = entity("core/src/main/java/OrderController.java", "get")
    unit = entity("core/src/test/java/OrderServiceTest.java", "shouldLoad")
    named = entity("core/src/main/java/FooIT.java", "run")
    lookalike = entity("core/src/main/java/EditService.java", "edit")
    for caller in (prod, unit, named, lookalike):
        db_session.add(
            CodeEdge(
                project_id=test_project,
                source_id=source.id,
                src_entity_id=caller.id,
                dst_entity_id=target.id,
                dst_name="load",
                type="CALLS",
                resolution="resolved",
            )
        )
    db_session.commit()
    try:
        everything = trace_call_flow(
            db_session,
            project_id=test_project,
            entity_id=target.id,
            hops=1,
            direction="incoming",
        )
        assert {edge["source"] for edge in everything["edges"]} == {
            prod.id,
            unit.id,
            named.id,
            lookalike.id,
        }
        production = trace_call_flow(
            db_session,
            project_id=test_project,
            entity_id=target.id,
            hops=1,
            direction="incoming",
            include_tests=False,
        )
        assert {edge["source"] for edge in production["edges"]} == {prod.id, lookalike.id}
    finally:
        db_session.query(KnowledgeSource).filter(KnowledgeSource.id == source.id).delete()
        db_session.commit()


def test_direction_both_resolves_the_entry_and_keeps_callers_of_the_program(
    db_session, test_project, test_team
):
    """O-349: `both` liefert ausgehende Aufrufe ab dem Einstiegsabsatz und eingehende Aufrufe des Programms."""
    source = KnowledgeSource(
        name="both-entry", type="Git", project_id=test_project, team_id=test_team
    )
    db_session.add(source)
    db_session.flush()

    def entity(name, type_, parent=None):
        item = CodeEntity(
            project_id=test_project,
            source_id=source.id,
            file_path=parent.file_path if parent else f"{name}.cbl",
            name=name,
            qualified_name=name if parent is None else f"{parent.name}.{name}",
            type=type_,
            parent_id=parent.id if parent else None,
            start_line=1,
            end_line=2,
        )
        db_session.add(item)
        db_session.flush()
        return item

    caller_program = entity("CALLER", "program")
    caller_para = entity("MAIN-PARA", "paragraph", caller_program)
    program = entity("TARGET", "program")
    entry = entity("MAIN-PARA", "paragraph", program)
    step = entity("1000-STEP", "paragraph", program)
    for src, dst, kind in ((caller_para, program, "CALL"), (entry, step, "PERFORM")):
        db_session.add(
            CodeEdge(
                project_id=test_project,
                source_id=source.id,
                src_entity_id=src.id,
                dst_entity_id=dst.id,
                dst_name=dst.name,
                type=kind,
                resolution="resolved",
            )
        )
    db_session.commit()
    try:
        both = trace_call_flow(
            db_session, project_id=test_project, entity_id=program.id, direction="both", hops=1
        )
        assert both["entry_resolution"] == "first_cobol_paragraph"
        assert both["root"]["id"] == entry.id and both["requested_root"]["id"] == program.id
        pairs = {(edge["source"], edge["target"]) for edge in both["edges"]}
        assert pairs == {(entry.id, step.id), (caller_para.id, program.id)}
        outgoing = trace_call_flow(
            db_session, project_id=test_project, entity_id=program.id, direction="outgoing", hops=1
        )
        assert {(edge["source"], edge["target"]) for edge in outgoing["edges"]} == {
            (entry.id, step.id)
        }
        incoming = trace_call_flow(
            db_session, project_id=test_project, entity_id=program.id, direction="incoming", hops=1
        )
        assert {(edge["source"], edge["target"]) for edge in incoming["edges"]} == {
            (caller_para.id, program.id)
        }
    finally:
        db_session.query(KnowledgeSource).filter(KnowledgeSource.id == source.id).delete()
        db_session.commit()


def test_the_diagram_shows_each_resolved_pair_once_and_names_what_it_leaves_out():
    from services.call_flow import MERMAID_MAX_EDGES, _to_mermaid

    nodes = [{"id": i, "name": f"m{i}", "type": "method"} for i in range(60)]
    edges = [{"id": 0, "source": 0, "target": 1, "type": "CALLS"}] * 3
    edges += [{"id": i, "source": 0, "target": i, "type": "CALLS"} for i in range(2, 60)]
    edges += [{"id": 99, "source": 0, "target": None, "target_name": "println", "type": "CALLS"}]

    diagram = _to_mermaid(nodes, edges)

    assert diagram.count("-->") == MERMAID_MAX_EDGES
    assert diagram.splitlines().count("  n0 -->|CALLS| n1") == 1
    assert "println" not in diagram
    assert "Nicht dargestellt: 19 weitere Kanten, 1 unaufgelöste Aufrufe" in diagram


def _asm_module(db_session, project, source, name, routines):
    """Assembler-Modul: Quelle, Abschnitt und Routinen (Name, Start, Ende) in ``asm/NAME.asm``."""
    path = f"asm/{name}.asm"
    end = max(stop for _n, _s, stop in routines)
    entities = [
        CodeEntity(
            project_id=project,
            source_id=source.id,
            file_path=path,
            name=name,
            qualified_name=path,
            type="asm_source",
            start_line=1,
            end_line=end,
        ),
        CodeEntity(
            project_id=project,
            source_id=source.id,
            file_path=path,
            name=name,
            qualified_name=f"{path}::{name}",
            type="asm_section",
            start_line=1,
            end_line=end,
        ),
    ] + [
        CodeEntity(
            project_id=project,
            source_id=source.id,
            file_path=path,
            name=routine,
            qualified_name=f"{path}::{name}.{routine}",
            type="asm_routine",
            start_line=start,
            end_line=stop,
        )
        for routine, start, stop in routines
    ]
    db_session.add_all(entities)
    db_session.flush()
    return {entity.qualified_name: entity for entity in entities}


def _edge(db_session, project, source, kind, src, dst, line, **meta):
    db_session.add(
        CodeEdge(
            project_id=project,
            source_id=source.id,
            type=kind,
            src_entity_id=src.id,
            dst_entity_id=dst.id if dst is not None else None,
            dst_name=dst.name if dst is not None else meta.pop("name"),
            resolution="resolved" if dst is not None else "unresolved",
            src_start_line=line,
            src_end_line=line,
            meta_json={"language": "assembler", **meta},
        )
    )


@pytest.mark.parametrize("start", ["asm_source", "asm_section", "asm_routine"])
def test_module_transfers_deep_in_a_module_carry_the_flow_to_the_next_module(
    db_session, test_project, test_team, start
):
    """MVS 3.8j DADSM (17.12.2026): Die Einstiegsroutine läuft ohne Kante in den Code weiter; die Weitergabe an das
    nächste Modul (``IECRES LOAD`` über die Modultabelle) steht tief darin. Der Ablauf führt trotzdem weiter."""
    source = KnowledgeSource(
        name="dadsm",
        type="Git",
        url="file:///dadsm",
        branch="main",
        project_id=test_project,
        team_id=test_team,
    )
    db_session.add(source)
    db_session.flush()
    first = _asm_module(
        db_session,
        test_project,
        source,
        "IGG0290A",
        [("IGG0290A", 1, 9), ("BEGIN", 10, 40), ("EXITMOD", 41, 50), ("NOPURGE", 51, 60)],
    )
    second = _asm_module(
        db_session, test_project, source, "IGG0299A", [("IGG0299A", 1, 5), ("FINISH", 6, 30)]
    )
    third = _asm_module(db_session, test_project, source, "IGG0290B", [("IGG0290B", 1, 30)])
    a = "asm/IGG0290A.asm::IGG0290A"
    _edge(db_session, test_project, source, "GOTO", first[f"{a}.BEGIN"], first[f"{a}.NOPURGE"], 20)
    _edge(
        db_session,
        test_project,
        source,
        "CALL",
        first[f"{a}.EXITMOD"],
        second["asm/IGG0299A.asm::IGG0299A"],
        42,
        invocation_kind="xctl",
        module_table="LOAD3",
    )
    _edge(
        db_session,
        test_project,
        source,
        "CALL",
        first[f"{a}.NOPURGE"],
        None,
        52,
        name="SECLOADA",
        invocation_kind="xctl",
    )
    _edge(
        db_session,
        test_project,
        source,
        "CALL",
        second["asm/IGG0299A.asm::IGG0299A.FINISH"],
        third["asm/IGG0290B.asm::IGG0290B"],
        20,
        invocation_kind="xctl",
    )
    db_session.commit()
    root = {
        "asm_source": first["asm/IGG0290A.asm"],
        "asm_section": first[a],
        "asm_routine": first[f"{a}.IGG0290A"],
    }[start]

    result = trace_call_flow(db_session, project_id=test_project, entity_id=root.id, hops=3)

    pairs = {
        (edge["source"], edge["target"], edge["target_name"])
        for edge in result["edges"]
        if edge["type"] == "CALL"
    }
    assert result["status"] == "ok"
    assert (first[f"{a}.EXITMOD"].id, second["asm/IGG0299A.asm::IGG0299A"].id, "IGG0299A") in pairs
    assert (first[f"{a}.NOPURGE"].id, None, "SECLOADA") in pairs
    # Das nächste Modul gibt seinerseits weiter: der Ablauf geht über Modulgrenzen.
    assert (
        second["asm/IGG0299A.asm::IGG0299A.FINISH"].id,
        third["asm/IGG0290B.asm::IGG0290B"].id,
        "IGG0290B",
    ) in pairs
    # Der Sprung innerhalb des Moduls bleibt eine normale Kante, kein Modulübergang.
    assert all(
        edge["target"] != first[f"{a}.NOPURGE"].id or edge["type"] == "GOTO"
        for edge in result["edges"]
    )
