"""Werkzeuge des Chat-Agenten: Eingaben prüfen, Dateifokus halten, nur belegte Rundgänge anbieten."""

import asyncio
import json
from types import SimpleNamespace

import pytest

from services import agent_tool_executor as executor_module
from services.agent_tool_executor import AgentToolExecutor, _trace_target_names


class _Db:
    """Antwortet auf ``query(Model).filter(...).first()`` mit dem hinterlegten Objekt je Modell."""

    def __init__(self, **rows):
        self.rows = rows

    def query(self, model):
        row = self.rows.get(model.__name__)

        class _Query:
            def filter(self, *_criteria):
                return self

            def first(self):
                return row

        return _Query()


def _executor(**overrides):
    options = {
        "repo_id": 3,
        "repo_available": True,
        "project_id": 1,
        "db_session": _Db(User=SimpleNamespace(id=5)),
        "audit_user_id": 5,
        "audit_chat_session_id": 8,
        "audit_chat_message_id": 9,
        "walkthrough_documents": [],
        "mcp_tool_map": {},
        "prompt": "Question: Was passiert?",
    }
    options.update(overrides)
    return AgentToolExecutor(**options)


def _run(executor, name, args, call_id=None):
    return json.loads(asyncio.run(executor.execute(name, args, call_id)))


def test_trace_targets_come_from_backticked_names_without_file_paths():
    prompt = "System\nQuestion: Was macht `COPAUA0C.MAIN-PARA` und `UserService.create`? `app/x.cbl`, `PAY.cbl`"
    assert _trace_target_names(prompt) == {"main-para", "create"}


def test_repository_tools_disappear_without_a_repository():
    executor = _executor(repo_available=False)
    text = asyncio.run(executor.execute("list_repo_files", {}))
    assert text == "Fehler: Werkzeug 'list_repo_files' ist nicht registriert."


def test_file_focus_limits_listing_and_search(monkeypatch):
    monkeypatch.setattr(
        executor_module.repo_tools,
        "list_repo_files",
        lambda repo, directory: {
            "files": ["app/A.cbl", "app/B.cbl"],
            "total_files": 2,
            "truncated": True,
        },
    )
    monkeypatch.setattr(
        executor_module.repo_tools,
        "search_repo_code",
        lambda repo, query: {
            "matches": [{"file": "app/A.cbl"}, {"file": "./app/B.cbl"}],
            "total_matches": 2,
        },
    )
    executor = _executor()
    executor.file_focus_paths = {"app/b.cbl"}
    listed = _run(executor, "list_repo_files", {})
    assert listed == {"files": ["app/B.cbl"], "total_files": 1, "truncated": False}
    found = _run(executor, "search_repo_code", {"query": "MOVE"})
    assert found["matches"] == [{"file": "./app/B.cbl"}] and found["total_matches"] == 1


def test_view_outside_the_file_focus_is_refused_unless_one_focused_file_matches(monkeypatch):
    monkeypatch.setattr(
        executor_module.repo_tools, "find_repo_files", lambda repo, path: ["app/cbl/PAY.cbl"]
    )
    monkeypatch.setattr(
        executor_module.repo_tools,
        "view_repo_file",
        lambda repo, path, start, end: {"file_path": path, "start_line": start, "end_line": end},
    )
    executor = _executor()
    executor.file_focus_paths = {"app/cbl/pay.cbl"}
    assert (
        _run(executor, "view_repo_file", {"file_path": "PAY.cbl"})["file_path"] == "app/cbl/PAY.cbl"
    )
    executor.file_focus_paths = {"app/cbl/other.cbl"}
    refused = _run(executor, "view_repo_file", {"file_path": "PAY.cbl"})
    assert "außerhalb des Dateifokus" in refused["error"]


def test_view_resolves_an_unambiguous_basename_and_never_guesses(monkeypatch):
    def view(repo, path, start, end):
        if path == "app/cbl/PAY.cbl":
            return {"file_path": path, "start_line": start, "end_line": end}
        return {"error": "not found"}

    monkeypatch.setattr(executor_module.repo_tools, "view_repo_file", view)
    monkeypatch.setattr(
        executor_module.repo_tools, "find_repo_files", lambda repo, path: ["app/cbl/PAY.cbl"]
    )
    resolved = _run(_executor(), "view_repo_file", {"file_path": "app/old/PAY.cbl"})
    assert resolved["path_was_resolved"] and resolved["requested_file_path"] == "app/old/PAY.cbl"

    monkeypatch.setattr(
        executor_module.repo_tools, "find_repo_files", lambda repo, path: ["a/PAY.cbl", "b/PAY.cbl"]
    )
    monkeypatch.setattr(executor_module, "read_indexed_document", lambda *a, **k: None)
    assert _run(_executor(), "view_repo_file", {"file_path": "x/PAY.cbl"}) == {"error": "not found"}


def test_view_falls_back_to_an_indexed_document(monkeypatch):
    monkeypatch.setattr(
        executor_module.repo_tools, "view_repo_file", lambda *a: {"error": "kein Pfad"}
    )
    monkeypatch.setattr(executor_module.repo_tools, "find_repo_files", lambda *a: [])
    calls = []

    def read(db, **kwargs):
        calls.append(kwargs)
        return {"path": kwargs["path"], "text": "Issue"}

    monkeypatch.setattr(executor_module, "read_indexed_document", read)
    result = _run(_executor(), "view_repo_file", {"file_path": "SYNCOPE-2013", "start_line": "x"})
    assert result == {"path": "SYNCOPE-2013", "text": "Issue"}
    assert calls[0]["start_line"] == 1 and calls[0]["end_line"] is None


def test_read_document_checks_its_path(monkeypatch):
    monkeypatch.setattr(executor_module, "read_indexed_document", lambda *a, **k: None)
    assert "1 to 500" in _run(_executor(), "read_document", {"path": " "})["error"]
    assert "No indexed document" in _run(_executor(), "read_document", {"path": "ENG/1"})["error"]
    assert "nicht registriert" in asyncio.run(
        _executor(audit_user_id=None).execute("read_document", {"path": "ENG/1"})
    )


def _flow():
    return {
        "status": "ok",
        "nodes": [{"id": 1, "name": "PAY", "file_path": "app\\PAY.cbl"}, {"id": 2, "name": "CALC"}],
        "edges": [
            {"id": 10, "source": 1, "target": 2, "resolution": "resolved", "start_line": 5},
            {"id": 11, "source": 1, "target": 2, "resolution": "unresolved"},
        ],
    }


def _with_trace(monkeypatch, **overrides):
    monkeypatch.setattr(executor_module, "trace_call_flow", lambda db, **kwargs: _flow())
    executor = _executor(**overrides)
    traced = _run(executor, "trace_call_flow", {"entity_id": 1}, "trace-1")
    assert traced["tool_call_id"] == "trace-1"
    return executor


def _graph_step(edge_id=10, trace="trace-1"):
    return {
        "kind": "callgraph",
        "trace_tool_call_id": trace,
        "edge_id": edge_id,
        "explanation": "ruft",
    }


def test_code_walkthrough_accepts_traced_edges_without_a_repository(monkeypatch):
    executor = _with_trace(monkeypatch, repo_available=False)
    result = _run(
        executor,
        "offer_code_walkthrough",
        {"title": " Ablauf ", "steps": [_graph_step(), _graph_step()]},
    )
    assert result["status"] == "ok" and result["title"] == "Ablauf"
    assert result["steps"][0]["file_path"] == "app/PAY.cbl"
    assert result["steps"][0]["target_name"] == "CALC"


@pytest.mark.parametrize(
    "steps, error",
    [
        ([_graph_step()], "2 to 6 steps"),
        ([_graph_step(), "x"], "must be an object"),
        ([_graph_step(), {**_graph_step(), "explanation": " "}], "needs an explanation"),
        ([_graph_step(), _graph_step(trace="fremd")], "earlier successful call-flow"),
        ([_graph_step(), _graph_step(edge_id=11)], "not a resolved edge"),
        ([_graph_step(), {"kind": "movie", "explanation": "x"}], "must be code or callgraph"),
        (
            [_graph_step(), {"file_path": "a.cbl", "explanation": "x"}],
            "require an available repository",
        ),
    ],
)
def test_code_walkthrough_rejects_unbacked_steps(monkeypatch, steps, error):
    executor = _with_trace(monkeypatch, repo_available=False)
    result = _run(executor, "offer_code_walkthrough", {"title": "T", "steps": steps})
    assert error in result["error"]


def test_code_steps_are_read_back_from_the_repository(monkeypatch):
    def view(repo, path, start, end):
        if path == "missing.cbl":
            return {"error": "nicht da"}
        return {"file_path": path, "start_line": start, "end_line": end + 1}

    monkeypatch.setattr(executor_module.repo_tools, "view_repo_file", view)
    executor = _executor()
    ok = _run(
        executor,
        "offer_code_walkthrough",
        {
            "title": "T",
            "steps": [
                {"file_path": "a\\PAY.cbl", "start_line": 3, "explanation": "x"},
                {"file_path": "b.cbl", "start_line": 1, "end_line": 2, "explanation": "y"},
            ],
        },
    )
    assert ok["steps"][0] == {
        "file_path": "a/PAY.cbl",
        "start_line": 3,
        "end_line": 4,
        "explanation": "x",
    }
    bad_line = {"file_path": "a.cbl", "start_line": "eins", "explanation": "x"}
    missing = {"file_path": "missing.cbl", "explanation": "x"}
    for step in (bad_line, missing):
        result = _run(executor, "offer_code_walkthrough", {"title": "T", "steps": [step, step]})
        assert "error" in result


def test_source_walkthrough_uses_only_documents_of_this_turn():
    documents = [{"chunk_id": 4, "source_id": 2, "file_path": "ENG/1"}]
    executor = _executor(walkthrough_documents=documents)
    ok = _run(
        executor,
        "offer_source_walkthrough",
        {"title": "Regel", "steps": [{"chunk_id": 4, "explanation": "Quelle"}]},
    )
    assert ok["steps"] == [{**documents[0], "kind": "document", "explanation": "Quelle"}]
    for steps in ([], ["x"], [{"chunk_id": 5, "explanation": "x"}], [{"chunk_id": 4}]):
        assert "error" in _run(
            executor, "offer_source_walkthrough", {"title": "Regel", "steps": steps}
        )
    assert "nicht registriert" in asyncio.run(_executor().execute("offer_source_walkthrough", {}))


@pytest.mark.parametrize(
    "args",
    [
        {},
        {"symbols": "PAY"},
        {"symbols": ["x"] * 9},
        {"symbols": [" "]},
        {"topic": 5},
        {"topic": " "},
    ],
)
def test_answer_context_validates_symbols_and_topic(args):
    assert "symbols muss" in _run(_executor(), "answer_context", args)["error"]


def test_answer_context_needs_a_user_and_passes_trimmed_input(monkeypatch):
    assert (
        "Kein Benutzerkontext"
        in _run(_executor(db_session=_Db()), "answer_context", {"topic": "Ablauf"})["error"]
    )
    seen = {}

    def build(db, user, project_id, **kwargs):
        seen.update(kwargs, project_id=project_id)
        return {"evidence": []}

    import services.answer_context as answer_context

    monkeypatch.setattr(answer_context, "build_answer_context", build)
    result = _run(
        _executor(evidence_chars=900), "answer_context", {"symbols": [" PAY "], "topic": " Ablauf "}
    )
    assert result == {"evidence": []}
    assert seen == {
        "symbols": ["PAY"],
        "topic": "Ablauf",
        "max_chars": 900,
        "overview": False,
        "project_id": 1,
    }


def test_entity_lookup_by_name_unlocks_trace_targets(monkeypatch):
    monkeypatch.setattr(
        executor_module.repo_tools,
        "get_repo_entities",
        lambda project, db, query, limit, paths, names: {
            "entities": [{"id": 7, "name": "MAIN-PARA"}, {"id": "x"}, "y"]
        },
    )
    monkeypatch.setattr(executor_module, "trace_call_flow", lambda db, **kwargs: {"status": "ok"})
    executor = _executor(prompt="Question: Was tut `COPAUA0C.MAIN-PARA`?")
    blocked = _run(executor, "trace_call_flow", {"entity_id": 7})
    assert blocked["resolution_status"] == "entity_not_exactly_resolved"
    _run(executor, "get_repo_entities", {"entity_names": ["MAIN-PARA"]})
    assert executor.exact_trace_entities == {7: {"id": 7, "name": "MAIN-PARA"}}
    assert _run(executor, "trace_call_flow", {"entity_id": 7}) == {"status": "ok"}


def test_trace_refuses_an_entity_that_is_not_the_named_target(monkeypatch):
    executor = _executor(prompt="Question: `PAY.CALC`")
    executor.exact_trace_entities = {3: {"id": 3, "name": "OTHER"}}
    result = _run(executor, "trace_call_flow", {"entity_id": 3})
    assert result["resolution_status"] == "entity_name_mismatch"


@pytest.mark.parametrize(
    "args, error",
    [
        ({"entity_id": 0}, "positive indexed entity_id"),
        ({"entity_id": True}, "positive indexed entity_id"),
        ({"entity_id": 1, "direction": "up"}, "direction must"),
        ({"entity_id": 1, "relationships": []}, "relationships must"),
        ({"entity_id": 1, "relationships": ["manual", "manual"]}, "relationships must"),
        ({"entity_id": 1, "relationships": ["calls"]}, "relationships must"),
    ],
)
def test_graph_neighborhood_validates_its_arguments(args, error):
    assert error in _run(_executor(), "show_graph_neighborhood", args)["error"]


def test_graph_neighborhood_needs_a_visible_entity_and_survives_graph_errors(monkeypatch):
    no_entity = _executor(db_session=_Db(User=SimpleNamespace(id=5)))
    assert "unavailable" in _run(no_entity, "show_graph_neighborhood", {"entity_id": 1})["error"]

    def broken(**kwargs):
        raise RuntimeError("db weg")

    monkeypatch.setattr(executor_module, "get_graph_neighborhood", broken)
    executor = _executor(
        db_session=_Db(User=SimpleNamespace(id=5), CodeEntity=SimpleNamespace(id=1))
    )
    assert (
        "could not be loaded"
        in _run(executor, "show_graph_neighborhood", {"entity_id": 1})["error"]
    )
    monkeypatch.setattr(executor_module, "get_graph_neighborhood", lambda **kwargs: {"nodes": []})
    assert (
        "no visible graph" in _run(executor, "show_graph_neighborhood", {"entity_id": 1})["error"]
    )


def test_graph_neighborhood_applies_direction_to_documents_and_directed_links(monkeypatch):
    focus = "entity:1"
    graph = {
        "focus_id": focus,
        "nodes": [
            {"id": focus, "label": "PAY"},
            {"id": "doc:1"},
            {"id": "entity:2"},
            {"id": "entity:3"},
            {"id": "entity:9"},
        ],
        "edges": [
            {"id": "e1", "relation_type": "code_dependency", "source": focus, "target": "entity:2"},
            {"id": "d1", "relation_type": "documented", "source": "doc:1", "target": focus},
            {"id": "kl:1", "direction": "directed", "source": "entity:3", "target": focus},
            {
                "id": "kl:2",
                "direction": "directed",
                "source": {"id": focus},
                "target": {"id": "entity:3"},
            },
            "kaputt",
        ],
    }
    monkeypatch.setattr(executor_module, "get_graph_neighborhood", lambda **kwargs: graph)
    executor = _executor(
        db_session=_Db(User=SimpleNamespace(id=5), CodeEntity=SimpleNamespace(id=1))
    )
    outgoing = _run(executor, "show_graph_neighborhood", {"entity_id": 1, "direction": "outgoing"})
    assert [edge["id"] for edge in outgoing["edges"]] == ["e1", "kl:2"]
    assert {node["id"] for node in outgoing["nodes"]} == {focus, "entity:2", "entity:3"}
    assert (
        outgoing["focus_label"] == "PAY" and outgoing["limit"] == 40 and not outgoing["truncated"]
    )
    incoming = _run(executor, "show_graph_neighborhood", {"entity_id": 1, "direction": "incoming"})
    assert [edge["id"] for edge in incoming["edges"]] == ["e1", "d1", "kl:1"]


@pytest.mark.parametrize(
    "args, error",
    [
        ({"query": ""}, "1 to 200"),
        ({"query": "x" * 201}, "1 to 200"),
        ({"query": "x", "types": ["code"]}, "types must"),
        ({"query": "x", "types": []}, "types must"),
        ({"query": "x", "source_id": 0}, "source_id requires"),
        ({"query": "x", "types": ["entity"], "source_id": 3}, "source_id requires"),
    ],
)
def test_knowledge_search_validates_its_arguments(args, error):
    assert error in _run(_executor(), "search_knowledge", args)["error"]


def test_knowledge_search_checks_user_project_and_source(monkeypatch):
    assert (
        "user context"
        in _run(_executor(db_session=_Db()), "search_knowledge", {"query": "x"})["error"]
    )
    monkeypatch.setattr(executor_module, "get_visible_project_ids", lambda user, db: [99])
    assert "not available" in _run(_executor(), "search_knowledge", {"query": "x"})["error"]
    monkeypatch.setattr(executor_module, "get_visible_project_ids", lambda user, db: None)
    monkeypatch.setattr(executor_module, "get_visible_team_ids", lambda user, db: [1])
    foreign = SimpleNamespace(id=3, project_id=1, team_id=2)
    executor = _executor(db_session=_Db(User=SimpleNamespace(id=5), KnowledgeSource=foreign))
    assert (
        "selected source"
        in _run(executor, "search_knowledge", {"query": "x", "source_id": 3})["error"]
    )


def test_knowledge_search_reports_more_results_and_survives_search_errors(monkeypatch):
    monkeypatch.setattr(executor_module, "get_visible_project_ids", lambda user, db: None)
    monkeypatch.setattr(executor_module, "get_visible_team_ids", lambda user, db: None)
    monkeypatch.setattr(executor_module, "project_evidence", lambda *a, **k: {"insights": []})
    monkeypatch.setattr(
        executor_module,
        "search_nodes",
        lambda db, **kwargs: ([{"node_type": "entity", "id": 1}], {"entity": 3, "document": 0}),
    )
    result = _run(_executor(), "search_knowledge", {"query": " PAY "})
    assert result["status"] == "ok" and result["query"] == "PAY"
    assert result["counts"] == {"entity": 3, "document": 0} and result["has_more"]

    def broken(db, **kwargs):
        raise RuntimeError("weg")

    monkeypatch.setattr(executor_module, "search_nodes", broken)
    assert (
        "could not be completed" in _run(_executor(), "search_knowledge", {"query": "x"})["error"]
    )


class _Mcp:
    name = "wiki"
    source_id = 4

    def __init__(self, response=None, error=None):
        self.response, self.error = response, error

    async def call_tool(self, name, args):
        if self.error:
            raise self.error
        return self.response


def test_mcp_calls_are_measured_and_audited(monkeypatch):
    audits = []
    monkeypatch.setattr(
        executor_module, "record_mcp_tool_call", lambda db, **kwargs: audits.append(kwargs)
    )
    ok = _executor(
        mcp_tool_map={"wiki_search": _Mcp({"content": [{"type": "text", "text": "Treffer"}]})}
    )
    assert asyncio.run(ok.execute("wiki_search", {"q": "x"}, "c1")) == "Treffer"
    assert ok.execution_metadata("c1")["mcp_status"] == "success"
    assert ok.execution_metadata("c1") == {}, "Messwerte gehören einem Aufruf und werden abgeholt"

    failing = _executor(mcp_tool_map={"wiki_search": _Mcp({"isError": True})})
    assert json.loads(asyncio.run(failing.execute("wiki_search", {}, "c2"))) == {"isError": True}
    assert failing.execution_metadata("c2")["mcp_status"] == "error"

    raising = _executor(mcp_tool_map={"wiki_search": _Mcp(error=TimeoutError("zu langsam"))})
    assert asyncio.run(raising.execute("wiki_search", {})).startswith("Fehler beim Aufruf")
    assert [(a["success"], a["knowledge_source_id"]) for a in audits] == [
        (True, 4),
        (False, 4),
        (False, 4),
    ]


def test_commit_diff_and_source_status_clean_their_arguments(monkeypatch):
    seen = []
    monkeypatch.setattr(
        executor_module, "commit_diff", lambda db, **kwargs: seen.append(kwargs) or {"ok": 1}
    )
    monkeypatch.setattr(
        executor_module, "source_status", lambda db, **kwargs: seen.append(kwargs) or {"ok": 2}
    )
    assert "required" in _run(_executor(), "view_commit_diff", {"base_ref": "a"})["error"]
    _run(
        _executor(),
        "view_commit_diff",
        {"base_ref": "a", "head_ref": "b", "source_id": True, "file_path": 3},
    )
    _run(_executor(), "get_source_status", {"source_id": 2, "language": " "})
    assert seen == [
        {"project_id": 1, "base_ref": "a", "head_ref": "b", "source_id": None, "file_path": None},
        {"project_id": 1, "source_id": 2, "language": None},
    ]


def test_change_tools_pass_defaults_through(monkeypatch):
    seen = {}
    monkeypatch.setattr(
        executor_module,
        "inspect_change_impact",
        lambda db, **kwargs: seen.setdefault("impact", kwargs),
    )
    monkeypatch.setattr(
        executor_module,
        "inspect_change_package",
        lambda db, **kwargs: seen.setdefault("package", kwargs) and {},
    )
    _run(_executor(), "inspect_change_impact", {"entity_id": 4})
    asyncio.run(_executor().execute("inspect_change_package", {"file_path": "a.cbl"}))
    assert seen["impact"]["direction"] == "incoming" and seen["impact"]["hops"] == 2
    assert seen["package"]["file_path"] == "a.cbl" and seen["package"]["limit"] == 40
