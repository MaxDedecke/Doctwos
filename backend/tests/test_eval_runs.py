"""Prüffragen und Prüfläufe je KI-Profil (DRV-Abgleich M6 Auswahltest, M10 fachliche Korrektheit)."""

import json
from pathlib import Path

import pytest

from codena_models.database import AIProfile, EvalQuestion, EvalRun
from services.eval_scoring import score

FIXTURE = Path(__file__).parent / "fixtures" / "eval_chat_cases.json"


@pytest.fixture
def profile(db_session):
    row = AIProfile(
        name="Prüfprofil",
        kind="remote",
        provider="ollama",
        protocol="ollama",
        llm_model="qwen3:8b",
        embedding_provider="ollama",
        embedding_model="bge-m3",
    )
    db_session.add(row)
    db_session.commit()
    yield row
    db_session.query(EvalRun).filter(EvalRun.profile_id == row.id).delete()
    db_session.delete(row)
    db_session.commit()


@pytest.fixture
def cleanup(db_session, test_project):
    yield test_project
    db_session.query(EvalRun).filter(EvalRun.project_id == test_project).delete()
    db_session.query(EvalQuestion).filter(EvalQuestion.project_id == test_project).delete()
    db_session.commit()


def test_scoring_matches_the_cli_checklist():
    checks = {
        "answer_all": ["ZAHLUNG", "BBG"],
        "answer_any": ["offen|unaufgelöst"],
        "no_claim": "ruft LOHN auf",
        "cites": [{"file": "src/RENTE.cbl", "lines": [10, 20]}],
    }
    items = dict(score(checks, "ZAHLUNG prüft BBG (RENTE.cbl:12-14); CALL bleibt OFFEN.", []))
    assert all(items.values()), items
    items = dict(
        score(checks, "ZAHLUNG ruft LOHN auf.", [{"file": "src/RENTE.cbl", "lines": [30, 40]}])
    )
    assert not items["Antwort behauptet nichts Falsches"]
    assert not items["Zitat trifft erwartete Datei und Zeilen"]
    assert not dict(score({}, "nicht belastbar belegt"))[
        "Antwort nicht leer, nicht „nicht belastbar belegt“"
    ]


def test_import_export_roundtrip_and_regex_validation(client, cleanup):
    cases = json.loads(FIXTURE.read_text(encoding="utf-8"))["cases"][:3]
    res = client.post(f"/eval/questions/import?project_id={cleanup}", json={"cases": cases})
    assert res.json() == {"created": 3, "updated": 0}
    res = client.post(f"/eval/questions/import?project_id={cleanup}", json={"cases": cases[:1]})
    assert res.json() == {"created": 0, "updated": 1}

    exported = client.get(f"/eval/questions/export?project_id={cleanup}").json()["cases"]
    assert {case["question"] for case in exported} == {case["question"] for case in cases}
    first = next(case for case in exported if case["label"].startswith("Q1"))
    assert first["checks"]["cites"][0]["lines"] == [35, 48]

    bad = client.post(
        "/eval/questions",
        json={
            "project_id": cleanup,
            "label": "x",
            "question": "y",
            "checks": {"answer_all": ["(["]},
        },
    )
    assert bad.status_code == 422


def test_run_scores_answers_compares_profiles_and_takes_expert_ratings(client, cleanup, profile):
    question = client.post(
        "/eval/questions",
        json={
            "project_id": cleanup,
            "label": "Warnung 235008",
            "question": "Wann erscheint Warnung 235008?",
            "checks": {"answer_all": ["235008"], "cites": [{"file": "src/W.cbl", "lines": [1, 9]}]},
            "reference_answer": "Bei fehlender Versicherungsnummer.",
        },
    ).json()
    run = client.post("/eval/runs", json={"project_id": cleanup, "profile_id": profile.id}).json()
    assert run["profile_name"] == "Prüfprofil" and run["model"] == "qwen3:8b"

    result = client.post(
        f"/eval/runs/{run['id']}/results",
        json={
            "question_id": question["id"],
            "answer": "Warnung 235008 erscheint ohne Versicherungsnummer (W.cbl:4).",
            "seconds": 12.5,
            "tool_calls": 1,
        },
    ).json()
    assert result["passed"] and len(result["items"]) == 3

    rated = client.patch(
        f"/eval/runs/{run['id']}/results/{question['id']}",
        json={"rating": "partial", "note": "Sonderfall Ausland fehlt"},
    ).json()
    assert rated["rating"] == "partial" and rated["rated_by"]

    assert client.post(f"/eval/runs/{run['id']}/finish").status_code == 200
    listed = client.get(f"/eval/runs?project_id={cleanup}").json()
    assert listed[0]["summary"] == {
        "answered": 1,
        "errors": 0,
        "passed": 1,
        "checks_ok": 3,
        "checks_total": 3,
        "rated": 1,
        "correct": 0,
        "partial": 1,
        "wrong": 0,
        "avg_seconds": 12.5,
    }
    late = client.post(
        f"/eval/runs/{run['id']}/results", json={"question_id": question["id"], "answer": "x"}
    )
    assert late.status_code == 409


def test_members_read_and_rate_but_do_not_manage(member_client):
    assert (
        member_client.post(
            "/eval/questions", json={"project_id": 1, "label": "x", "question": "y"}
        ).status_code
        == 403
    )
    assert (
        member_client.post("/eval/runs", json={"project_id": 1, "profile_id": 1}).status_code == 403
    )
