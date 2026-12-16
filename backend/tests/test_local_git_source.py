"""Git-Quelle aus einer Kopie auf dem Server (O-411): Pfadprüfung, Branch-Liste und abgewiesene Adressen."""

import subprocess
from unittest.mock import patch

import pytest

from codena_models import local_git
from test_knowledge_sources import make_project  # noqa: F401, F811  (Fixture)


def git(*args, cwd=None):
    subprocess.run(
        ["git", "-c", "user.email=t@t", "-c", "user.name=t", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
    )


@pytest.fixture
def watched(tmp_path, monkeypatch):
    from api import knowledge_sources

    root = tmp_path / "watched"
    origin = tmp_path / "origin"
    git("init", "-q", "-b", "main", str(origin))
    (origin / "A.cbl").write_text("x\n")
    git("add", ".", cwd=origin)
    git("commit", "-qm", "1", cwd=origin)
    git("branch", "develop", cwd=origin)
    root.mkdir()
    git("clone", "-q", str(origin), str(root / "projekt"))
    git("bundle", "create", str(root / "projekt.bundle"), "--all", cwd=origin)
    (root / "leer").mkdir()
    monkeypatch.setattr(knowledge_sources, "WATCHED_ROOT", str(root))
    monkeypatch.setattr(local_git, "WATCHED_ROOT", str(root))
    return root


def test_clone_and_bundle_list_their_branches_default_first(client, watched):
    clone = client.get("/knowledge-sources/local-git", params={"path": str(watched / "projekt")})
    assert clone.status_code == 200, clone.text
    body = clone.json()
    assert body["kind"] == "repository" and body["url"] == f"file://{watched / 'projekt'}"
    assert body["branches"] == ["main", "develop"] and body["default_branch"] == "main"

    bundle = client.get(
        "/knowledge-sources/local-git", params={"path": str(watched / "projekt.bundle")}
    ).json()
    assert bundle["kind"] == "bundle" and bundle["default_branch"] == "main"
    assert set(bundle["branches"]) == {"main", "develop"}


def test_folders_without_repository_and_paths_outside_are_refused(client, watched, tmp_path):
    for path in (str(watched / "leer"), str(watched), str(tmp_path / "origin"), "/etc"):
        response = client.get("/knowledge-sources/local-git", params={"path": path})
        assert response.status_code == 400, path


def test_git_source_accepts_local_copy_and_refuses_other_local_addresses(
    client,
    watched,
    make_project,  # noqa: F811
):
    project_id = make_project()
    with patch("api.knowledge_sources.send_tracked_task"):
        created = client.post(
            "/knowledge-sources/git",
            json={
                "name": "projekt",
                "url": f"file://{watched / 'projekt'}",
                "branch": "develop",
                "token": "wird verworfen",
                "project_id": project_id,
            },
        )
        assert created.status_code == 200, created.text
        assert created.json()["url"] == f"file://{watched / 'projekt'}"

        for url in ("file:///repos/bare/abc.git", "/watched/projekt", "ext::sh -c id"):
            refused = client.post(
                "/knowledge-sources/git",
                json={"name": "x", "url": url, "project_id": project_id},
            )
            assert refused.status_code == 400, url

        remote = client.post(
            "/knowledge-sources/git",
            json={"name": "r", "url": "git@gitlab.intern:team/app.git", "project_id": project_id},
        )
        assert remote.status_code == 200, remote.text


def test_git_browsing_marks_repositories_and_lists_bundles(client, watched):
    plain = client.get("/knowledge-sources/folders", params={"path": str(watched)}).json()
    assert [f["name"] for f in plain["folders"]] == ["leer", "projekt"]
    assert all("git" not in f for f in plain["folders"])

    body = client.get(
        "/knowledge-sources/folders", params={"path": str(watched), "git": True}
    ).json()
    assert {f["name"]: f["git"] for f in body["folders"]} == {
        "leer": None,
        "projekt": "repository",
        "projekt.bundle": "bundle",
    }
