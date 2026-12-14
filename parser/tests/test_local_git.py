"""Git-Quellen aus einer Kopie auf dem Server (O-411): Klon, Mirror und Bundle unter dem überwachten Ordner."""

import subprocess

import pytest

import git_utils
from codena_models import local_git
from codena_models.local_git import local_git_url


def git(*args, cwd=None):
    return subprocess.run(
        ["git", "-c", "user.email=t@t", "-c", "user.name=t", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


@pytest.fixture
def origin(tmp_path):
    repo = tmp_path / "origin"
    git("init", "-q", "-b", "main", str(repo))
    (repo / "A.java").write_text("class A {}\n")
    git("add", ".", cwd=repo)
    git("commit", "-qm", "main", cwd=repo)
    git("checkout", "-qb", "develop", cwd=repo)
    (repo / "B.java").write_text("class B {}\n")
    git("add", ".", cwd=repo)
    git("commit", "-qm", "develop", cwd=repo)
    git("checkout", "-q", "main", cwd=repo)
    return repo


@pytest.fixture
def watched(tmp_path, monkeypatch):
    root = tmp_path / "watched"
    root.mkdir()
    monkeypatch.setattr(local_git, "WATCHED_ROOT", str(root))
    return root


def mirror_branch(tmp_path, url, branch):
    bare = git_utils.ensure_bare_mirror(str(tmp_path / "repos"), "fp", url)
    git_utils.fetch_branch(bare, branch, local=True)
    return git("-C", bare, "ls-tree", "--name-only", branch)


def test_plain_clone_serves_its_other_branches_from_origin_refs(tmp_path, origin, watched):
    copy = watched / "projekt"
    git("clone", "-q", str(origin), str(copy))
    url = local_git_url(str(copy))
    assert git_utils.remote_default_branch(url) == "main"
    assert mirror_branch(tmp_path, url, "develop").split() == ["A.java", "B.java"]
    assert local_git.local_repository_kind(str(copy)) == "repository"


def test_mirror_and_bundle_work_and_bundle_names_its_default_branch(tmp_path, origin, watched):
    mirror = watched / "projekt.git"
    git("clone", "-q", "--mirror", str(origin), str(mirror))
    assert local_git.local_repository_kind(str(mirror)) == "bare"
    assert mirror_branch(tmp_path / "m", local_git_url(str(mirror)), "main") == "A.java"

    bundle = watched / "projekt.bundle"
    git("bundle", "create", str(bundle), "--all", cwd=origin)
    url = local_git_url(str(bundle))
    assert local_git.git_remote_arg(url) == str(bundle)
    assert git_utils.remote_default_branch(url) == "main"
    assert mirror_branch(tmp_path / "b", url, "develop").split() == ["A.java", "B.java"]


def test_replaced_copy_brings_new_commits(tmp_path, origin, watched):
    copy = watched / "projekt.git"
    git("clone", "-q", "--mirror", str(origin), str(copy))
    url = local_git_url(str(copy))
    mirror_branch(tmp_path, url, "main")
    (origin / "C.java").write_text("class C {}\n")
    git("add", ".", cwd=origin)
    git("commit", "-qm", "neu", cwd=origin)
    git("-C", str(copy), "fetch", "-q", "origin", "+refs/heads/*:refs/heads/*")
    assert mirror_branch(tmp_path, url, "main").split() == ["A.java", "C.java"]


def test_paths_outside_the_watched_folder_are_not_local_sources(tmp_path, origin, watched):
    assert local_git.within_watched_root(str(origin)) is None
    assert local_git.within_watched_root(str(watched)) is None
    link = watched / "flucht"
    link.symlink_to(origin)
    assert local_git.within_watched_root(str(link)) is None
    assert local_git.is_remote_git_url("git@gitlab.intern:team/app.git")
    assert local_git.is_remote_git_url("https://gitlab.intern/team/app.git")
    for bad in ("file:///repos/bare/x.git", "ext::sh -c id", "/watched/x", "C:\\repo"):
        assert not local_git.is_remote_git_url(bad)


def test_bundle_default_prefers_usual_name_when_branches_share_heads_commit():
    shas = {"release": "a", "main": "a", "feature": "b"}
    assert local_git.guess_default_branch("a", shas) == "main"
    assert local_git.guess_default_branch("b", shas) == "feature"
    assert local_git.guess_default_branch("c", shas) is None
