"""Lückengruppen der Auswertung: ähnliche Fragen zusammen, andere getrennt, erledigte Lücke öffnet wieder."""

from uuid import uuid4

import pytest

from db import SessionLocal
from codena_models.answer_analytics import (
    AnswerAnalyticsSettings,
    AnswerGap,
    AnswerSignal,
    AnswerTheme,
)
from codena_models.database import ChatMessage, ChatSession, User
from tasks import answer_gaps as worker
from tasks import answer_themes


def _vector(axis: int, tilt: float = 0.0) -> list[float]:
    vector = [0.0] * 1024
    vector[axis] = 1.0
    vector[(axis + 1) % 1024] = tilt
    return vector


@pytest.fixture
def analytics(monkeypatch):
    with SessionLocal() as db:
        db.query(AnswerSignal).delete()
        db.query(AnswerGap).delete()
        db.query(AnswerTheme).delete()
        settings = db.query(AnswerAnalyticsSettings).first() or AnswerAnalyticsSettings()
        settings.enabled, settings.retention_days, settings.min_group_size = True, 90, 5
        settings.minutes_per_answer = 5
        db.add(settings)
        user = User(username="gaps-" + uuid4().hex, role="user")
        db.add(user)
        db.flush()
        session = ChatSession(title="gaps", owner_id=user.id)
        db.add(session)
        db.commit()
        ids = {"user": user.id, "session": session.id}
    monkeypatch.setattr(
        worker,
        "_effective_embedding_settings",
        lambda: {
            "provider": "ollama",
            "base_url": "http://fixture",
            "model": "fixture",
            "api_key": None,
            "path": None,
            "dimension": 1024,
            "context": 8100,
        },
    )
    yield ids
    with SessionLocal() as db:
        db.query(AnswerSignal).delete()
        db.query(AnswerGap).delete()
        db.query(AnswerTheme).delete()
        db.query(ChatSession).filter_by(id=ids["session"]).delete()
        db.query(User).filter_by(id=ids["user"]).delete()
        settings = db.query(AnswerAnalyticsSettings).first()
        settings.enabled = False
        db.commit()


def _add(session_id: int, question: str, *, gaps=("no_sources",), feedback=None, actor="a") -> int:
    with SessionLocal() as db:
        message = ChatMessage(session_id=session_id, role="assistant", content="x")
        db.add(message)
        db.flush()
        signal = AnswerSignal(
            chat_message_id=message.id,
            channel="web",
            intent="lookup",
            retrieval_used=True,
            cited_count=0,
            gap_kinds=list(gaps),
            feedback=feedback,
            retried=0,
            actor_key=actor,
            question=question,
        )
        db.add(signal)
        db.commit()
        return signal.id


@pytest.mark.asyncio
async def test_similar_questions_share_a_gap_and_done_gaps_reopen(analytics, monkeypatch):
    vectors = {
        "Wo ist KDCDEF?": _vector(0),
        "Wo steht KDCDEF?": _vector(0, 0.1),
        "Was ist SDF?": _vector(5),
    }

    async def embed(texts, *args):
        return [vectors[text] for text in texts]

    monkeypatch.setattr(worker, "_get_embeddings_sub_batch", embed)
    first = _add(analytics["session"], "Wo ist KDCDEF?")
    second = _add(analytics["session"], "Wo steht KDCDEF?")
    other = _add(analytics["session"], "Was ist SDF?")
    solved = _add(analytics["session"], "Wo ist KDCDEF?", gaps=())

    result = await worker.refresh_answer_gaps()
    assert result["assigned"] == 3
    with SessionLocal() as db:
        gap_of = {s.id: s.gap_id for s in db.query(AnswerSignal)}
        assert gap_of[first] == gap_of[second] != gap_of[other]
        assert gap_of[solved] is None
        db.get(AnswerGap, gap_of[first]).status = "done"
        db.commit()

    _add(analytics["session"], "Wo ist KDCDEF?", gaps=(), feedback="down")
    assert (await worker.refresh_answer_gaps())["assigned"] == 1
    with SessionLocal() as db:
        assert db.get(AnswerGap, gap_of[first]).status == "open"


@pytest.mark.asyncio
async def test_disabled_analytics_only_anonymizes(analytics, monkeypatch):
    async def embed(texts, *args):  # pragma: no cover - darf nicht aufgerufen werden
        raise AssertionError("kein Embedding ohne Opt-in")

    monkeypatch.setattr(worker, "_get_embeddings_sub_batch", embed)
    _add(analytics["session"], "Wo ist KDCDEF?")
    with SessionLocal() as db:
        db.query(AnswerAnalyticsSettings).first().enabled = False
        db.commit()
    assert (await worker.refresh_answer_gaps())["disabled"] is True


@pytest.mark.asyncio
async def test_every_question_gets_a_theme_and_themes_are_named_from_the_minimum_on(
    analytics, monkeypatch
):
    async def embed(texts, *args):
        return [
            _vector(0, 0.05 * index) if "KDCDEF" in text else _vector(9)
            for index, text in enumerate(texts)
        ]

    monkeypatch.setattr(worker, "_get_embeddings_sub_batch", embed)
    solved = [
        _add(analytics["session"], f"Wie erzeuge ich KDCDEF Variante {i}?", gaps=(), actor=f"u{i}")
        for i in range(5)
    ]
    lonely = _add(analytics["session"], "Was ist SDF?", gaps=(), actor="x")

    result = await worker.refresh_answer_gaps()
    assert result["themed"] == 6 and result["assigned"] == 0
    with SessionLocal() as db:
        theme_of = {s.id: s.theme_id for s in db.query(AnswerSignal)}
        assert len({theme_of[i] for i in solved}) == 1 and theme_of[lonely] not in {
            theme_of[solved[0]]
        }
        assert all(s.gap_id is None for s in db.query(AnswerSignal))

    prompts = []

    async def chat(prompt, model, timeout=None):
        prompts.append(prompt)
        return {
            "label": "KDCDEF erzeugen",
            "topic_id": 999999,
            "suggested_topic": "openUTM-Generierung",
        }

    monkeypatch.setattr(answer_themes, "get_chat_json", chat)
    assert (await answer_themes.label_answer_themes())["labeled"] == 1
    assert len(prompts) == 1 and "Was ist SDF?" not in prompts[0]
    with SessionLocal() as db:
        theme = db.get(AnswerTheme, theme_of[solved[0]])
        assert theme.label == "KDCDEF erzeugen" and theme.topic_id is None
        assert theme.suggested_topic == "openUTM-Generierung" and theme.labeled_questions == 5
        assert db.get(AnswerTheme, theme_of[lonely]).label is None
    # Ohne deutliches Wachstum wird nicht neu benannt.
    assert (await answer_themes.label_answer_themes())["labeled"] == 0


def test_label_answer_is_checked_against_the_project_topics():
    topics = [(3, "Onlineprogramme"), (4, "Batch")]
    assert answer_themes.parse_label(
        {"label": "  Aufrufer  von COSGN00C ", "topic_id": 3}, topics
    ) == {
        "label": "Aufrufer von COSGN00C",
        "topic_id": 3,
        "suggested_topic": None,
    }
    assert answer_themes.parse_label({"label": "x", "topic_id": "3"}, topics)["topic_id"] is None
    assert answer_themes.parse_label({"label": ""}, topics) is None
    assert answer_themes.parse_label(["kein", "objekt"], topics) is None
