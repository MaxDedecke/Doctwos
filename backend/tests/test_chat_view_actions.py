"""Ansichtsaktionen des Chats: nur aus strukturell geprüften Werkzeugergebnissen, deterministisch, sichtbar geprüft."""

import json
from types import SimpleNamespace

import pytest

from services import chat_view_actions as actions
from services.chat_errors import ChatInvalid, ChatNotFound

KEYS = {"session_id": 7, "turn_id": 3, "project_id": 11}


def _event(name, result, call_id="call-1"):
    return {"type": "tool_result", "id": call_id, "name": name, "result": result}


def _graph_result(**overrides):
    result = {
        "status": "ok",
        "focus_id": "file:app/cbl/PAY.cbl",
        "focus_label": "  PAY.cbl  ",
        "nodes": [{"id": "file:app/cbl/PAY.cbl"}, {"id": "file:app/cpy/REC.cpy"}],
        "edges": [{"source": "file:app/cbl/PAY.cbl", "target": "file:app/cpy/REC.cpy"}],
        "relationships": ["code_dependency"],
        "direction": "outgoing",
        "limit": 40,
    }
    result.update(overrides)
    return result


def test_graph_neighborhood_becomes_a_bounded_graph_action():
    action = actions.derive_view_action(
        _event("show_graph_neighborhood", json.dumps(_graph_result())), **KEYS
    )
    assert action["view"] == "graph" and action["status"] == "requested"
    assert action["target"] == {
        "focus_id": "file:app/cbl/PAY.cbl",
        "focus_label": "PAY.cbl",
        "direction": "outgoing",
        "hops": 1,
        "limit": 40,
        "relationships": ["code_dependency"],
    }
    again = actions.derive_view_action(_event("show_graph_neighborhood", _graph_result()), **KEYS)
    assert again["action_id"] == action["action_id"], "dieselbe Runde ergibt dieselbe Aktion"
    other_turn = actions.derive_view_action(
        _event("show_graph_neighborhood", _graph_result()), **{**KEYS, "turn_id": 4}
    )
    assert other_turn["action_id"] != action["action_id"]


@pytest.mark.parametrize(
    "overrides",
    [
        {"status": "error"},
        {"focus_id": "entity:5"},
        {"focus_label": "  "},
        {"nodes": [{"id": "file:other"}]},
        {"edges": []},
        {"edges": [{}] * 41},
        {"relationships": ["code_dependency", "code_dependency"]},
        {"relationships": ["invented"]},
        {"direction": "sideways"},
        {"limit": 10},
    ],
)
def test_graph_action_rejects_anything_outside_the_contract(overrides):
    event = _event("show_graph_neighborhood", _graph_result(**overrides))
    assert actions.derive_view_action(event, **KEYS) is None


def test_graph_action_needs_a_project_and_a_json_object():
    event = _event("show_graph_neighborhood", _graph_result())
    assert actions.derive_view_action(event, **{**KEYS, "project_id": None}) is None
    assert actions.derive_view_action(_event("show_graph_neighborhood", "{kaputt"), **KEYS) is None
    assert actions.derive_view_action(_event("show_graph_neighborhood", "[1]"), **KEYS) is None
    assert actions.derive_view_action({**event, "type": "tool_call"}, **KEYS) is None
    assert actions.derive_view_action({**event, "id": 5}, **KEYS) is None


def test_change_impact_opens_the_callgraph_of_its_root():
    result = {
        "status": "ok",
        "root": {"id": 42},
        "nodes": [{"id": 42}, {"id": 43}],
        "edges": [{"id": 1}],
        "impact_summary": {"callers": 1},
    }
    action = actions.derive_view_action(_event("inspect_change_impact", result), **KEYS)
    assert action["view"] == "callgraph" and action["target"] == {"entity_id": 42}
    for broken in (
        {**result, "root": {"id": True}},
        {**result, "nodes": [{"id": 43}]},
        {**result, "edges": []},
        {**result, "impact_summary": None},
    ):
        assert actions.derive_view_action(_event("inspect_change_impact", broken), **KEYS) is None


def _code_step(**overrides):
    step = {
        "file_path": "app\\cbl\\PAY.cbl",
        "start_line": 10,
        "end_line": 12,
        "explanation": " Einstieg ",
    }
    step.update(overrides)
    return step


def test_code_walkthrough_normalizes_paths_and_trims_text():
    result = {
        "status": "ok",
        "title": " Zahlung ",
        "steps": [_code_step(), _code_step(start_line=20, end_line=20)],
    }
    action = actions.derive_view_action(_event("offer_code_walkthrough", result), **KEYS)
    assert action["view"] == "walkthrough"
    assert action["target"]["title"] == "Zahlung"
    assert action["target"]["steps"][0] == {
        "file_path": "app/cbl/PAY.cbl",
        "start_line": 10,
        "end_line": 12,
        "explanation": "Einstieg",
    }


@pytest.mark.parametrize(
    "step",
    [
        _code_step(file_path="/etc/passwd"),
        _code_step(file_path="app/../../secret"),
        _code_step(start_line=0),
        _code_step(end_line=5),
        _code_step(start_line=True),
        _code_step(explanation=""),
        {"kind": "video"},
        "kein Objekt",
    ],
)
def test_code_walkthrough_rejects_unsafe_or_incomplete_steps(step):
    result = {"status": "ok", "title": "T", "steps": [_code_step(), step]}
    assert actions.derive_view_action(_event("offer_code_walkthrough", result), **KEYS) is None


def test_walkthrough_needs_title_and_two_to_six_code_steps():
    one = {"status": "ok", "title": "T", "steps": [_code_step()]}
    seven = {"status": "ok", "title": "T", "steps": [_code_step()] * 7}
    untitled = {"status": "ok", "title": " ", "steps": [_code_step()] * 2}
    for result in (one, seven, untitled):
        assert actions.derive_view_action(_event("offer_code_walkthrough", result), **KEYS) is None
    assert actions.derive_view_action(_event("unknown_tool", one), **KEYS) is None


def test_source_walkthrough_carries_document_steps():
    step = {
        "kind": "document",
        "chunk_id": 5,
        "source_id": 9,
        "file_path": " ENG/123 ",
        "page": 2,
        "url": "https://wiki/x",
        "excerpt": "x" * 2000,
        "explanation": "Fachregel",
    }
    result = {"status": "ok", "title": "Regel", "steps": [step]}
    action = actions.derive_view_action(_event("offer_source_walkthrough", result), **KEYS)
    document = action["target"]["steps"][0]
    assert document["file_path"] == "ENG/123" and len(document["excerpt"]) == 1200
    assert document["kind"] == "document" and document["source_id"] == 9
    for broken in (
        {**step, "chunk_id": "5"},
        {**step, "source_id": None},
        {**step, "explanation": ""},
    ):
        bad = {"status": "ok", "title": "Regel", "steps": [broken]}
        assert actions.derive_view_action(_event("offer_source_walkthrough", bad), **KEYS) is None


def _flow():
    return {
        "status": "ok",
        "nodes": [
            {"id": 1, "name": "PAY", "file_path": "app\\cbl\\PAY.cbl"},
            {"id": 2, "name": "CALC"},
        ],
        "edges": [
            {"id": 100, "source": 1, "target": 2, "resolution": "resolved", "start_line": 40},
            {"id": 101, "source": 1, "target": 2, "resolution": "unresolved"},
        ],
    }


def _callgraph_step(edge_id=100, trace="trace-1"):
    return {
        "kind": "callgraph",
        "trace_tool_call_id": trace,
        "edge_id": edge_id,
        "explanation": "ruft auf",
    }


def test_tracker_links_callgraph_steps_to_an_earlier_trace_in_the_same_turn():
    tracker = actions.ViewActionTracker(**KEYS)
    assert tracker.observe(_event("trace_call_flow", json.dumps(_flow()), "trace-1")) is None
    walkthrough = {
        "status": "ok",
        "title": "Ablauf",
        "steps": [_callgraph_step(), _code_step()],
    }
    action = tracker.observe(_event("offer_code_walkthrough", walkthrough, "offer-1"))
    step = action["target"]["steps"][0]
    assert (step["source_name"], step["target_name"], step["file_path"]) == (
        "PAY",
        "CALC",
        "app/cbl/PAY.cbl",
    )
    # Dieselbe Aktion zählt nur einmal, auch wenn das Ereignis erneut kommt.
    assert tracker.observe(_event("offer_code_walkthrough", walkthrough, "offer-1")) is None
    assert tracker.actions == [action]


@pytest.mark.parametrize(
    "step",
    [
        _callgraph_step(edge_id=101),  # nicht aufgelöste Kante
        _callgraph_step(edge_id=999),  # unbekannte Kante
        _callgraph_step(trace="other"),  # kein Trace dieser Runde
        _callgraph_step(edge_id=True),
    ],
)
def test_callgraph_steps_only_follow_resolved_traced_edges(step):
    tracker = actions.ViewActionTracker(**KEYS)
    tracker.observe(_event("trace_call_flow", _flow(), "trace-1"))
    walkthrough = {"status": "ok", "title": "Ablauf", "steps": [step, _code_step()]}
    assert tracker.observe(_event("offer_code_walkthrough", walkthrough)) is None


def test_source_walkthrough_may_not_contain_callgraph_steps():
    tracker = actions.ViewActionTracker(**KEYS)
    tracker.observe(_event("trace_call_flow", _flow(), "trace-1"))
    result = {"status": "ok", "title": "T", "steps": [_callgraph_step()]}
    assert tracker.observe(_event("offer_source_walkthrough", result)) is None


def test_failed_trace_is_not_remembered():
    tracker = actions.ViewActionTracker(**KEYS)
    tracker.observe(_event("trace_call_flow", "{kaputt", "trace-1"))
    tracker.observe(_event("trace_call_flow", {"status": "error"}, "trace-2"))
    assert tracker._call_flows == {}


def test_merge_keeps_streamed_actions_missing_from_the_final_steps():
    tracker = actions.ViewActionTracker(**KEYS)
    action = tracker.observe(_event("show_graph_neighborhood", _graph_result()))
    final = [{"type": "text", "text": "fertig"}]
    assert tracker.merge_into(final) == final + [action]
    assert tracker.merge_into([action]) == [action]


class _Db:
    def __init__(self, sources=()):
        self.sources = {source.id: source for source in sources}
        self.commits = 0

    def query(self, _model):
        db = self

        class _Query:
            def filter(self, criterion):
                self.wanted = criterion.right.value
                return self

            def first(self):
                return db.sources.get(self.wanted)

        return _Query()

    def commit(self):
        self.commits += 1


def _message(*steps, session_id=7):
    return SimpleNamespace(session_id=session_id, metadata_json={"agent_steps": list(steps)})


def test_status_update_marks_only_the_named_action(monkeypatch):
    seen = []
    monkeypatch.setattr(
        actions, "assert_project_visible", lambda pid, user, db, msg: seen.append(pid)
    )
    action = actions.derive_view_action(_event("show_graph_neighborhood", _graph_result()), **KEYS)
    other = {**action, "action_id": "other"}
    message, db = _message(action, other, {"type": "text"}), _Db()
    actions.update_view_action_status(db, message, action["action_id"], "opened", user=None)
    statuses = [step.get("status") for step in message.metadata_json["agent_steps"]]
    assert statuses == ["opened", "requested", None] and seen == [11] and db.commits == 1


def test_status_update_rejects_unknown_status_and_foreign_actions(monkeypatch):
    monkeypatch.setattr(actions, "assert_project_visible", lambda *args: None)
    action = actions.derive_view_action(_event("show_graph_neighborhood", _graph_result()), **KEYS)
    with pytest.raises(ChatInvalid):
        actions.update_view_action_status(
            _Db(), _message(action), action["action_id"], "requested", None
        )
    with pytest.raises(ChatNotFound):
        actions.update_view_action_status(
            _Db(), _message(action, session_id=8), action["action_id"], "opened", None
        )
    with pytest.raises(ChatNotFound):
        actions.update_view_action_status(
            _Db(), SimpleNamespace(session_id=7, metadata_json={}), "x", "opened", None
        )


def test_projectless_walkthrough_needs_every_source_visible(monkeypatch):
    checked = []
    monkeypatch.setattr(
        actions,
        "assert_knowledge_source_visible",
        lambda source, user, db, msg: checked.append(source.id),
    )
    step = {
        "type": "view_action",
        "action_id": "a",
        "session_id": 7,
        "project_id": None,
        "view": "walkthrough",
        "target": {"steps": [{"kind": "document", "source_id": 9}]},
    }
    actions.update_view_action_status(
        _Db([SimpleNamespace(id=9)]), _message(step), "a", "manual", None
    )
    assert checked == [9]
    with pytest.raises(ChatNotFound):  # Quelle existiert nicht (mehr)
        actions.update_view_action_status(_Db(), _message(step), "a", "manual", None)
    graph_without_project = {**step, "view": "graph"}
    with pytest.raises(ChatNotFound):
        actions.update_view_action_status(
            _Db(), _message(graph_without_project), "a", "manual", None
        )
    code_only = {**step, "target": {"steps": [{"file_path": "x"}]}}
    with pytest.raises(ChatNotFound):
        actions.update_view_action_status(_Db(), _message(code_only), "a", "manual", None)
