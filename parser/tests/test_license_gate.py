"""Lizenzsperre im Worker: gesperrt startet kein Sync, Log-Pflege läuft weiter."""

from celery import Celery

from core import license_gate

app = Celery("license-gate-test", task_cls=license_gate.LicensedTask)
calls: list = []


@app.task(name="process_knowledge_source", bind=True)
def fake_sync(task, source_id: int):
    calls.append(("sync", source_id))
    return "ran"


@app.task(name="trim_logs")
def fake_trim():
    calls.append(("trim",))
    return "ran"


def test_locked_license_skips_sync_and_ends_it(monkeypatch):
    import tasks.recovery

    ended = []
    calls.clear()
    monkeypatch.setattr(license_gate, "_locked_message", lambda: "Lizenz abgelaufen.")
    monkeypatch.setattr(
        tasks.recovery,
        "end_interrupted_sync",
        lambda source_id, message: ended.append((source_id, message)),
    )
    assert fake_sync(7) is None
    assert calls == []
    assert ended == [(7, "Nicht ausgeführt: Lizenz abgelaufen.")]


def test_locked_license_keeps_log_trimming(monkeypatch):
    calls.clear()
    monkeypatch.setattr(license_gate, "_locked_message", lambda: "Lizenz abgelaufen.")
    assert fake_trim() == "ran"


def test_valid_license_runs_tasks(monkeypatch):
    calls.clear()
    monkeypatch.setattr(license_gate, "_locked_message", lambda: None)
    assert fake_sync(3) == "ran"
    assert calls == [("sync", 3)]
