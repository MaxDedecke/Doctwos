"""Diagnose-Bundle gegen eine echte DB: Ablauf des Laufs und keine Zugangsdaten im Archiv."""

import asyncio
import tarfile
import uuid

import pytest

from codena_models.database import DiagnosticsRun, KnowledgeSource, Team
from db import SessionLocal
from tasks import diagnostics

SECRET = "sehr-geheimes-passwort-4711"


@pytest.fixture
def run(tmp_path, monkeypatch):
    monkeypatch.setattr(diagnostics, "BUNDLE_OUTPUT_DIR", str(tmp_path / "out"))
    monkeypatch.setattr(diagnostics, "LOGS_ROOT", str(tmp_path / "logs"))
    monkeypatch.setenv("JIRA_API_TOKEN", SECRET)
    (tmp_path / "logs" / "backend").mkdir(parents=True)
    (tmp_path / "logs" / "backend" / "backend.log").write_text(f"Anmeldung mit {SECRET}\n")

    def offline(url, **kwargs):
        raise ConnectionError("kein Backend im Test")

    import httpx

    monkeypatch.setattr(httpx, "get", offline)
    db = SessionLocal()
    team = Team(name=f"diag-{uuid.uuid4().hex[:8]}")
    db.add(team)
    db.flush()
    source = KnowledgeSource(
        name="Jira prod",
        type="Jira",
        team_id=team.id,
        url="https://bot:tokenwert123@jira.example",
        sync_log="Zeile 1\nAuthorization: Bearer abcdefghijkl\nZeile 3",
    )
    row = DiagnosticsRun(status="pending")
    db.add_all([source, row])
    db.commit()
    yield db, row
    db.rollback()
    db.query(DiagnosticsRun).filter(DiagnosticsRun.id == row.id).delete()
    db.query(KnowledgeSource).filter(KnowledgeSource.id == source.id).delete()
    db.query(Team).filter(Team.id == team.id).delete()
    db.commit()
    db.close()


def _archive_text(path):
    texts = []
    with tarfile.open(path) as tar:
        for member in tar.getmembers():
            if member.isfile():
                texts.append(tar.extractfile(member).read().decode("utf-8", errors="replace"))
    return "\n".join(texts)


def test_bundle_contains_metadata_and_logs_without_credentials(run, tmp_path):
    db, row = run
    asyncio.run(diagnostics.generate_diagnostics_bundle_async(row.id))
    db.refresh(row)
    assert row.status == "completed" and row.bundle_path.endswith(".tar.gz")
    text = _archive_text(row.bundle_path)
    assert "Jira prod" in text and "Zeile 3" in text, "Metadaten und Sync-Log sind drin"
    assert "Anmeldung mit [REDACTED]" in text, "Service-Log ist drin, das Geheimnis nicht"
    for secret in (SECRET, "tokenwert123", "abcdefghijkl", "password_hash"):
        assert secret not in text
    assert not any(path.name.startswith(".tmp-") for path in (tmp_path / "out").iterdir())


def test_a_failing_step_marks_the_run_failed_and_cleans_up(run, tmp_path, monkeypatch):
    db, row = run

    def broken(*args):
        raise RuntimeError("Tabelle fehlt")

    monkeypatch.setattr(diagnostics, "_dump_db_tables", broken)
    asyncio.run(diagnostics.generate_diagnostics_bundle_async(row.id))
    db.refresh(row)
    assert (row.status, row.error_message) == ("failed", "Tabelle fehlt")
    assert row.finished_at is not None
    assert list((tmp_path / "out").iterdir()) == []


def test_a_cancelled_or_missing_run_does_nothing(run, tmp_path):
    db, row = run
    row.status = "cancelled"
    db.commit()
    asyncio.run(diagnostics.generate_diagnostics_bundle_async(row.id))
    asyncio.run(diagnostics.generate_diagnostics_bundle_async(10**9))
    db.refresh(row)
    assert row.status == "cancelled" and not (tmp_path / "out").exists()


def test_database_url_password_is_a_known_secret(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://admin:dbpasswort@db:5432/codena")
    monkeypatch.setenv("HARMLESS", "wert")
    secrets = diagnostics._collect_secrets_from_env()
    assert "dbpasswort" in secrets and "wert" not in secrets
