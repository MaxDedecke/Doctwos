"""Gelöschte Git-Quellen geben ihren Checkout über einen Parser-Task frei, nicht im Request."""

from unittest.mock import patch

from codena_models.database import KnowledgeSource, Project


def _source(db_session, project_id, name, kind, fingerprint=None):
    team_id = db_session.query(Project).filter(Project.id == project_id).one().team_id
    row = KnowledgeSource(
        name=name,
        type=kind,
        url=f"https://git.example/{name}.git" if kind.lower() == "git" else None,
        project_id=project_id,
        team_id=team_id,
        repo_fingerprint=fingerprint,
        spaces={},
    )
    db_session.add(row)
    db_session.commit()
    db_session.refresh(row)
    return row.id


def _cleanups(send_task):
    return [
        call.kwargs["args"]
        for call in send_task.call_args_list
        if call.args == ("cleanup_git_source",)
    ]


def test_deleting_a_git_source_schedules_its_checkout_cleanup(client, db_session, test_project):
    source_id = _source(db_session, test_project, "mirror", "Git", fingerprint="fp-1")
    with patch("core.config.celery_app.send_task") as send_task:
        assert client.delete(f"/knowledge-sources/{source_id}").status_code == 200
    assert _cleanups(send_task) == [[source_id, "fp-1"]]
    db_session.expire_all()
    assert db_session.get(KnowledgeSource, source_id) is None


def test_deleting_another_source_type_schedules_no_checkout_cleanup(
    client, db_session, test_project
):
    source_id = _source(db_session, test_project, "wiki", "Confluence")
    with patch("core.config.celery_app.send_task") as send_task:
        assert client.delete(f"/knowledge-sources/{source_id}").status_code == 200
    assert _cleanups(send_task) == []


def test_deleting_a_project_cleans_up_every_git_checkout(client, db_session, test_project):
    synced = _source(db_session, test_project, "synced", "Git", fingerprint="fp-2")
    never_synced = _source(db_session, test_project, "fresh", "git")
    _source(db_session, test_project, "wiki", "Confluence")
    with patch("core.config.celery_app.send_task") as send_task:
        assert client.delete(f"/projects/{test_project}").status_code == 200
    assert sorted(_cleanups(send_task)) == sorted([[synced, "fp-2"], [never_synced, None]])
