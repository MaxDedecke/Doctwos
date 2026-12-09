"""Worker: welche Quelle wann automatisch synchronisiert, Zeitlimits und Task-Registrierung."""

import asyncio
import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

import worker
from codena_models.database import KnowledgeSource, Team
from connectors.errors import NEEDS_ACTION
from db import SessionLocal

NOW = datetime(2026, 12, 9, 12, 0, tzinfo=timezone.utc)


def _source(**fields):
    values = {
        "failure_count": 0,
        "error_kind": None,
        "last_attempt_at": None,
        "last_synced_at": None,
    }
    values.update(fields)
    return SimpleNamespace(**values)


@pytest.mark.parametrize(
    "fields, due",
    [
        ({}, True),
        ({"last_synced_at": NOW - timedelta(minutes=55)}, True),  # Toleranz von 7 Minuten
        ({"last_synced_at": NOW - timedelta(minutes=50)}, False),
        ({"last_synced_at": (NOW - timedelta(hours=2)).replace(tzinfo=None)}, True),
        ({"failure_count": 1, "last_attempt_at": NOW - timedelta(minutes=55)}, True),
        ({"failure_count": 2, "last_attempt_at": NOW - timedelta(minutes=90)}, False),
        ({"failure_count": 2, "last_attempt_at": NOW - timedelta(minutes=115)}, True),
        ({"failure_count": 12, "last_attempt_at": NOW - timedelta(hours=23)}, False),
        ({"failure_count": 12, "last_attempt_at": NOW - timedelta(hours=24)}, True),
        ({"failure_count": 1}, True),
    ],
)
def test_auto_sync_waits_for_the_interval_and_backs_off_after_failures(fields, due):
    assert worker._auto_sync_due(_source(**fields), 60, NOW) is due


def test_rejected_credentials_pause_after_three_failures():
    kind = sorted(NEEDS_ACTION)[0]
    old = NOW - timedelta(days=30)
    assert worker._auto_sync_due(
        _source(failure_count=2, error_kind=kind, last_attempt_at=old), 60, NOW
    )
    assert not worker._auto_sync_due(
        _source(failure_count=3, error_kind=kind, last_attempt_at=old), 60, NOW
    )


@pytest.fixture
def sources():
    db = SessionLocal()
    team = Team(name=f"worker-{uuid.uuid4().hex[:8]}")
    db.add(team)
    db.flush()

    def source(name, kind, interval, synced=None):
        row = KnowledgeSource(
            name=name,
            type=kind,
            team_id=team.id,
            sync_interval_minutes=interval,
            last_synced_at=synced,
        )
        db.add(row)
        return row

    rows = SimpleNamespace(
        due=source("fällig", "git", 60),
        manual=source("manuell", "Git", 0),
        unknown=source("unbekannt", "Notion", 60),
        fresh=source("frisch", "Jira", 60, datetime.now(timezone.utc)),
    )
    db.commit()
    yield rows
    db.query(KnowledgeSource).filter(KnowledgeSource.team_id == team.id).delete()
    db.query(Team).filter(Team.id == team.id).delete()
    db.commit()
    db.close()


def test_beat_scan_triggers_only_due_registered_sources(sources, monkeypatch):
    sent = []
    monkeypatch.setattr(worker, "recover_interrupted_syncs", lambda: sent.append("recover"))
    monkeypatch.setattr(worker.app, "send_task", lambda name, args: sent.append((name, args[0])))
    result = worker.scan_pull_sources()
    assert sent[0] == "recover", "hängende Läufe werden zuerst beendet"
    triggered = {source_id for _name, source_id in sent[1:]}
    assert sources.due.id in triggered
    assert not triggered & {sources.manual.id, sources.unknown.id, sources.fresh.id}
    assert result["triggered"] == len(sent) - 1


def test_a_sync_over_its_time_limit_is_ended_and_releases_its_locks(monkeypatch):
    ended, released = [], []
    monkeypatch.setattr(
        worker,
        "end_interrupted_sync",
        lambda source_id, message: ended.append((source_id, message)),
    )
    monkeypatch.setattr(worker.sync_lock, "release_all", lambda: released.append(True))

    async def endless():
        await asyncio.sleep(10)

    with pytest.raises(TimeoutError):
        worker._run_source_task(7, endless(), 0.01)
    assert ended[0][0] == 7 and "Zeitlimit" in ended[0][1] and released == [True]

    async def quick():
        return None

    worker._run_source_task(8, quick(), 5)
    assert released == [True, True] and len(ended) == 1


def test_task_ids_are_stored_for_the_job_center(sources):
    worker._register_task_id(KnowledgeSource, sources.due.id, "celery-123")
    worker._register_task_id(KnowledgeSource, sources.due.id, None)
    db = SessionLocal()
    try:
        assert db.get(KnowledgeSource, sources.due.id).celery_task_id == "celery-123"
    finally:
        db.close()


def test_embedding_migration_rejects_unknown_actions(monkeypatch):
    monkeypatch.setattr(worker, "_refresh_worker_ai_settings", lambda: None)
    with pytest.raises(ValueError):
        worker.embedding_migration_task.run(1, "explode")


def test_graph_rebuild_tasks_commit_their_counts(monkeypatch):
    monkeypatch.setattr(worker, "refresh_code_file_edges", lambda db, project_id: 5)
    monkeypatch.setattr(worker, "refresh_code_file_groups", lambda db, project_id: 2)
    assert worker.rebuild_code_file_edges_task.run(3)["file_edges"] == 5
    assert worker.rebuild_code_file_groups_task.run(None)["groups"] == 2
