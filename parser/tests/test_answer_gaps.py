"""Lückengruppen der Auswertung: ähnliche Fragen zusammen, andere getrennt, erledigte Lücke öffnet wieder."""

from uuid import uuid4

import pytest

from db import SessionLocal
from codena_models.answer_analytics import AnswerAnalyticsSettings, AnswerGap, AnswerSignal
from codena_models.database import ChatMessage, ChatSession, User
from tasks import answer_gaps as worker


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
        db.query(ChatSession).filter_by(id=ids["session"]).delete()
        db.query(User).filter_by(id=ids["user"]).delete()
        settings = db.query(AnswerAnalyticsSettings).first()
        settings.enabled = False
        db.commit()


def _add(session_id: int, question: str, *, gaps=("no_sources",), feedback=None) -> int:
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
            actor_key="a",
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
