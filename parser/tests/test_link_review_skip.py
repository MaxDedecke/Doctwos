import json

import httpx
import pytest

from tasks.link_review_skip import MAX_CONSECUTIVE_SKIPS, SkipTracker, unusable_answer


def _wrapped(cause):
    try:
        raise RuntimeError("LLM-Prüfung für X fehlgeschlagen") from cause
    except RuntimeError as exc:
        return exc


def test_answer_errors_are_skippable_and_transport_errors_are_not():
    assert unusable_answer(_wrapped(ValueError("LLM lieferte keine Kandidatenbewertung")))
    assert unusable_answer(_wrapped(json.JSONDecodeError("Expecting value", "", 0)))
    assert unusable_answer(_wrapped(KeyError("choices")))
    assert not unusable_answer(_wrapped(httpx.ConnectError("refused")))
    assert not unusable_answer(RuntimeError("Das aktive LLM-Profil ist deaktiviert"))


def test_tracker_counts_across_resumed_runs_and_gives_up_after_a_long_streak():
    tracker = SkipTracker(
        {"skipped_items": 2, "skipped_sample": [{"name": "A", "error": "x"}]}, "Entity"
    )
    tracker.skip("B", ValueError("Rückfrage"))
    tracker.ok()
    assert tracker.store({}) == {
        "skipped_items": 3,
        "skipped_sample": [{"name": "A", "error": "x"}, {"name": "B", "error": "Rückfrage"}],
    }
    assert "3 übersprungen" in tracker.note()

    fresh = SkipTracker(None, "Entity")
    assert fresh.note() == "" and fresh.store({}) == {}
    for index in range(MAX_CONSECUTIVE_SKIPS):
        fresh.skip(f"E{index}", ValueError("Rückfrage"))
    with pytest.raises(RuntimeError, match="in Folge"):
        fresh.skip("zu viel", ValueError("Rückfrage"))
