"""Auswertung der Antworten (E-30): Erfassung nur nach Opt-in, Mindestgruppe, Rechte, Lücken und Frist."""

from datetime import datetime, timedelta, timezone

import pytest

from conftest import TEST_MEMBER_USERNAME, TEST_USERNAME
from codena_models.answer_analytics import (
    AnalyticsViewer,
    AnswerAnalyticsSettings,
    AnswerGap,
    AnswerSignal,
    AnswerTheme,
    anonymize_expired,
)
from codena_models.database import ChatMessage, ChatSession, Topic, User
from services.answer_signals import (
    classify_intent,
    evidence_gap_kinds,
    record_answer_signal,
    record_feedback,
)

VECTOR = [1.0] + [0.0] * 1023


@pytest.fixture(autouse=True)
def analytics_state(db_session):
    db_session.query(AnswerSignal).delete()
    db_session.query(AnswerGap).delete()
    db_session.query(AnswerTheme).delete()
    db_session.query(AnalyticsViewer).delete()
    settings = db_session.query(AnswerAnalyticsSettings).first()
    if settings is None:
        settings = AnswerAnalyticsSettings()
        db_session.add(settings)
    (
        settings.enabled,
        settings.retention_days,
        settings.min_group_size,
        settings.minutes_per_answer,
    ) = (False, 90, 5, 6)
    db_session.commit()
    yield settings
    db_session.query(AnswerSignal).delete()
    db_session.query(AnswerGap).delete()
    db_session.query(AnswerTheme).delete()
    db_session.query(AnalyticsViewer).delete()
    settings.enabled = False
    db_session.commit()


def _user(db_session, username=TEST_USERNAME):
    return db_session.query(User).filter(User.username == username).first()


def _answer(db_session, owner, question="Wer ruft PGM01 auf?"):
    session = ChatSession(title="analytics", owner_id=owner.id)
    db_session.add(session)
    db_session.commit()
    db_session.add(ChatMessage(session_id=session.id, role="user", content=question))
    answer = ChatMessage(
        session_id=session.id, role="assistant", content="Antwort", metadata_json={}
    )
    db_session.add(answer)
    db_session.commit()
    return answer


def _signal(
    db_session,
    owner,
    *,
    actor,
    project_id=None,
    cited=1,
    gaps=(),
    feedback=None,
    created=None,
    gap_id=None,
    question="Wer ruft PGM01 auf?",
):
    answer = _answer(db_session, owner, question)
    signal = AnswerSignal(
        chat_message_id=answer.id,
        project_id=project_id,
        channel="web",
        intent="code",
        retrieval_used=True,
        cited_count=cited,
        gap_kinds=list(gaps),
        feedback=feedback,
        actor_key=actor,
        question=question,
        gap_id=gap_id,
        retried=0,
        created_at=created or datetime.now(timezone.utc),
        embedding=VECTOR if gap_id else None,
    )
    db_session.add(signal)
    db_session.commit()
    return signal


def _record(db_session, user, answer, **overrides):
    values = dict(
        message=answer,
        user=user,
        question="Wer ruft PGM01 auf?",
        channel="teams",
        project_id=None,
        topic_id=None,
        chat_mode="evidence",
        retrieval_used=True,
        cited_count=0,
        citations_rejected=False,
        index_stale=False,
        agent_steps=[],
    )
    values.update(overrides)
    return record_answer_signal(db_session, **values)


def test_nothing_is_recorded_until_an_admin_opts_in(client, db_session, analytics_state):
    user = _user(db_session)
    assert _record(db_session, user, _answer(db_session, user)) is None
    db_session.commit()
    assert db_session.query(AnswerSignal).count() == 0


def test_signal_carries_no_user_and_retry_counts_as_unsolved(client, db_session, analytics_state):
    analytics_state.enabled = True
    db_session.commit()
    user = _user(db_session)
    answer = _answer(db_session, user)
    steps = [
        {
            "type": "tool_result",
            "name": "answer_context",
            "result": '{"evidence": {"unresolved_terms": ["XYZ"]}}',
        }
    ]
    signal = _record(db_session, user, answer, agent_steps=steps)
    db_session.commit()
    assert signal.channel == "teams"
    assert signal.gap_kinds == ["no_sources", "unresolved"]
    assert signal.actor_key and str(user.id) not in signal.actor_key
    assert not hasattr(signal, "user_id")

    again = _record(db_session, user, answer, cited_count=2, agent_steps=[])
    db_session.commit()
    assert again.id == signal.id and again.retried == 1 and again.gap_kinds == []

    response = client.patch(
        f"/chat/messages/{answer.id}/feedback", json={"feedback": "down", "reason": "incorrect"}
    )
    assert response.status_code == 200, response.text
    db_session.refresh(again)
    assert again.feedback == "down" and again.feedback_reason == "incorrect"


def test_intent_and_gap_kinds_are_derived_without_a_model_call():
    assert classify_intent("Warum bricht der Job mit SQLCODE -805 ab?") == "troubleshoot"
    assert classify_intent("Wie richte ich die Quelle ein?") == "howto"
    assert classify_intent("Wer ruft PGM01 auf?") == "code"
    assert classify_intent("Was bedeutet KDCS?") == "lookup"
    assert classify_intent("Hallo") == "other"
    steps = [
        {"type": "tool_call", "result": {"unknown": ["x"]}},
        {"type": "tool_result", "result": {"edges": [{"external": True}], "unknown": []}},
    ]
    assert evidence_gap_kinds(steps) == {"external"}


def test_summary_hides_groups_below_the_minimum(client, db_session, analytics_state):
    user = _user(db_session)
    for index in range(3):
        _signal(db_session, user, actor=f"a{index}")
    assert client.get("/analytics/summary").json()["suppressed"] is True

    for index in range(3, 6):
        _signal(db_session, user, actor=f"a{index}", cited=0, gaps=["no_sources"])
    data = client.get("/analytics/summary").json()
    assert data["suppressed"] is False
    assert data["totals"]["questions"] == 6
    assert data["totals"]["self_served"] == 3
    assert data["totals"]["self_served_rate"] == 0.5
    assert data["hours_saved"] == round(3 * 6 / 60, 1)
    assert data["askers"] == 6
    assert client.get("/analytics/summary.csv").text.startswith("group;key;questions")


def test_anonymized_history_is_shown_without_askers(client, db_session, analytics_state):
    user = _user(db_session)
    old = datetime.now(timezone.utc) - timedelta(days=120)
    for _ in range(2):
        _signal(db_session, user, actor="same", created=old)
    assert anonymize_expired(db_session) == 2
    row = db_session.query(AnswerSignal).first()
    assert row.question is None and row.actor_key is None and row.anonymized_at is not None
    data = client.get("/analytics/summary", params={"days": 365}).json()
    assert data["suppressed"] is False and data["totals"]["questions"] == 2


def test_viewer_right_is_needed_and_limited_to_visible_projects(
    client, member_client, db_session, analytics_state, test_project
):
    admin = _user(db_session)
    member = _user(db_session, TEST_MEMBER_USERNAME)
    for index in range(5):
        _signal(db_session, admin, actor=f"p{index}", project_id=test_project)
    assert member_client.get("/analytics/summary").status_code == 403

    db_session.add(AnalyticsViewer(user_id=member.id))
    db_session.commit()
    data = member_client.get("/analytics/summary").json()
    assert data["totals"]["questions"] == 0
    assert (
        member_client.get("/analytics/summary", params={"project_id": test_project}).status_code
        == 404
    )
    assert member_client.get("/auth/me").json()["can_view_analytics"] is True


def test_gap_list_shows_examples_only_from_the_minimum_on(client, db_session, analytics_state):
    user = _user(db_session)
    gap = AnswerGap(status="open", profile_key="k", centroid=VECTOR)
    small = AnswerGap(status="open", profile_key="k", centroid=VECTOR)
    db_session.add_all([gap, small])
    db_session.commit()
    for index in range(5):
        _signal(
            db_session,
            user,
            actor=f"g{index}",
            cited=0,
            gaps=["no_sources"],
            gap_id=gap.id,
            question=f"Wo ist die Doku zu KDCDEF {index}?",
        )
    _signal(db_session, user, actor="x", cited=0, gaps=["no_sources"], gap_id=small.id)

    listing = client.get("/analytics/gaps").json()
    assert [item["id"] for item in listing["items"]] == [gap.id]
    item = listing["items"][0]
    assert item["questions"] == 5 and item["kinds"]["no_sources"] == 5
    assert len(item["examples"]) == 5 and item["title"].startswith("Wo ist die Doku")

    updated = client.patch(
        f"/analytics/gaps/{gap.id}", json={"status": "in_progress", "note": "Doku fehlt"}
    )
    assert updated.status_code == 200 and updated.json()["status"] == "in_progress"
    assert client.patch(f"/analytics/gaps/{gap.id}", json={"insight_id": 999999}).status_code == 404
    assert client.get("/analytics/gaps", params={"status": ["done"]}).json()["items"] == []


def test_gap_is_done_only_after_its_examples_are_answered_with_evidence(
    client, db_session, analytics_state
):
    analytics_state.enabled = True
    db_session.commit()
    user = _user(db_session)
    gap = AnswerGap(status="in_progress", profile_key="k", centroid=VECTOR)
    db_session.add(gap)
    db_session.commit()
    for index in range(5):
        _signal(
            db_session,
            user,
            actor=f"c{index}",
            cited=0,
            gaps=["no_sources"],
            gap_id=gap.id,
            question=f"Wie wird KDCDEF {index} erzeugt?",
        )
    assert client.patch(f"/analytics/gaps/{gap.id}", json={"status": "done"}).status_code == 422

    started = client.post(f"/analytics/gaps/{gap.id}/check").json()
    assert started["status"] == "checking"
    questions = [item["question"] for item in started["check"]["questions"]]
    assert len(questions) == 3 and {i["state"] for i in started["check"]["questions"]} == {
        "pending"
    }

    def ask(question, cited=1, gap_check=gap.id):
        signal = _record(
            db_session,
            user,
            _answer(db_session, user, question),
            question=question,
            cited_count=cited,
            gap_check=gap_check,
        )
        db_session.commit()
        return signal

    unrelated = ask("Was macht PGM01?")
    assert unrelated.check_gap_id is None
    ask(questions[0])
    ask(questions[1])
    db_session.refresh(gap)
    assert gap.status == "checking"
    ask(questions[2], cited=0)
    db_session.refresh(gap)
    assert gap.status == "in_progress"

    client.post(f"/analytics/gaps/{gap.id}/check")
    answers = [ask(question) for question in questions]
    db_session.refresh(gap)
    assert gap.status == "done"
    summary = client.get("/analytics/summary").json()
    assert summary["totals"]["questions"] == 6  # fünf Lückenfragen und die eine gewöhnliche Frage

    record_feedback(db_session, answers[1].chat_message_id, "down", "wrong")
    db_session.commit()
    db_session.refresh(gap)
    assert gap.status == "in_progress"


def test_settings_keep_the_group_size_floor(client, db_session, analytics_state):
    body = {"enabled": True, "retention_days": 30, "min_group_size": 3, "minutes_per_answer": 5}
    assert client.put("/analytics/settings", json=body).status_code == 422
    body["min_group_size"] = 5
    assert client.put("/analytics/settings", json=body).json()["enabled"] is True


def test_themes_show_what_is_asked_from_the_minimum_on(client, db_session, analytics_state):
    user = _user(db_session)
    theme = AnswerTheme(profile_key="k", centroid=VECTOR, label="KDCDEF erzeugen")
    small = AnswerTheme(profile_key="k", centroid=VECTOR, label="Einzelfrage")
    db_session.add_all([theme, small])
    db_session.commit()
    for index in range(6):
        signal = _signal(
            db_session,
            user,
            actor=f"t{index % 5}",
            cited=0 if index == 0 else 2,
            gaps=["no_sources"] if index == 0 else [],
            question=f"Wie erzeuge ich KDCDEF {index}?",
            created=datetime.now(timezone.utc) - timedelta(days=10 if index < 2 else 1),
        )
        signal.theme_id, signal.embedding = theme.id, VECTOR
    lonely = _signal(db_session, user, actor="z", question="Was ist SDF?")
    lonely.theme_id = small.id
    _signal(db_session, user, actor="n", question="Noch ohne Thema")
    db_session.commit()

    data = client.get("/analytics/themes").json()
    assert [item["label"] for item in data["items"]] == ["KDCDEF erzeugen"]
    item = data["items"][0]
    assert item["questions"] == 6 and item["askers"] == 5
    assert item["self_served"] == 5 and (item["recent"], item["previous"]) == (4, 2)
    assert len(item["examples"]) == 3
    assert data["hidden_questions"] == 1 and data["pending_questions"] == 1

    own = Topic(name="Generierung", project_id=None)
    db_session.add(own)
    db_session.commit()
    linked = client.patch(f"/analytics/themes/{theme.id}", json={"topic_id": own.id}).json()
    assert linked["topic"] == {"id": own.id, "name": "Generierung"}
    assert (
        client.patch(f"/analytics/themes/{theme.id}", json={"topic_id": 999999}).status_code == 404
    )
    db_session.delete(own)
    db_session.commit()
