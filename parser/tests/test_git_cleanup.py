"""Aufräumen gelöschter Git-Quellen mit echtem Repository, Spiegel und Worktrees (tasks/git_cleanup.py)."""

import asyncio
import os
import subprocess
import uuid
from contextlib import asynccontextmanager

import pytest

import git_utils
from codena_models.database import KnowledgeSource, Team
from codena_models.local_git import local_git_url
from connectors.git import _git_fetch_lock, redis_client
from core import sync_lock
from db import SessionLocal
from tasks import git_cleanup
from tasks.git_cleanup import SourceStillSyncing, remove_git_checkout, sweep_orphaned_git_checkouts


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
    (repo / "A.cbl").write_text("       IDENTIFICATION DIVISION.\n")
    git("add", ".", cwd=repo)
    git("commit", "-qm", "main", cwd=repo)
    return local_git_url(str(repo))


@pytest.fixture
def repos(tmp_path):
    return str(tmp_path / "repos")


@pytest.fixture
def db():
    session = SessionLocal()
    team = Team(name=f"cleanup-{uuid.uuid4().hex[:8]}")
    session.add(team)
    session.commit()
    session.info["team_id"] = team.id
    yield session
    session.rollback()
    session.query(KnowledgeSource).filter(KnowledgeSource.team_id == team.id).delete()
    session.query(Team).filter(Team.id == team.id).delete()
    session.commit()
    session.close()


def add_source(db, url, fingerprint):
    row = KnowledgeSource(
        name=f"git-{uuid.uuid4().hex[:6]}",
        type="Git",
        url=url,
        repo_fingerprint=fingerprint,
        team_id=db.info["team_id"],
        spaces={},
    )
    db.add(row)
    db.commit()
    return row


def checkout(repos, url, fingerprint, source_id):
    """Was ein Sync anlegt: Spiegel plus Worktree der Quelle."""
    bare = git_utils.ensure_bare_mirror(repos, fingerprint, url)
    git_utils.fetch_branch(bare, "main", local=True)
    git_utils.ensure_worktree(bare, git_utils.worktree_path(repos, source_id), "main")
    return bare


def worktree_names(bare):
    out = git("-C", bare, "worktree", "list", "--porcelain")
    return sorted(
        os.path.basename(line.split(" ", 1)[1])
        for line in out.splitlines()
        if line.startswith("worktree ")
    )


def fingerprint():
    return f"test-{uuid.uuid4().hex}"


def run(coro):
    return asyncio.run(coro)


def test_shared_mirror_stays_until_its_last_source_is_gone(db, repos, origin):
    fp = fingerprint()
    keep = add_source(db, origin, fp)
    gone_id = keep.id + 100_000
    bare = checkout(repos, origin, fp, keep.id)
    checkout(repos, origin, fp, gone_id)

    result = run(remove_git_checkout(db, gone_id, fp, repos))

    assert result == {"source_id": gone_id, "worktree": True, "mirror": False}
    assert not os.path.exists(git_utils.worktree_path(repos, gone_id))
    assert worktree_names(bare) == sorted([os.path.basename(bare), f"ks_{keep.id}"])
    assert git("-C", git_utils.worktree_path(repos, keep.id), "ls-files") == "A.cbl"

    db.delete(keep)
    db.commit()
    result = run(remove_git_checkout(db, keep.id, fp, repos))

    assert result == {"source_id": keep.id, "worktree": True, "mirror": True}
    assert not os.path.exists(bare)
    assert os.listdir(os.path.join(repos, "trash")) == []


def test_source_without_stored_fingerprint_finds_its_mirror_through_the_worktree(db, repos, origin):
    fp = fingerprint()
    bare = checkout(repos, origin, fp, 424242)

    assert run(remove_git_checkout(db, 424242, None, repos))["mirror"] is True
    assert not os.path.exists(bare)


def test_never_synced_source_without_checkout_is_a_no_op(db, repos):
    assert run(remove_git_checkout(db, 434343, None, repos)) == {
        "source_id": 434343,
        "worktree": False,
        "mirror": False,
    }


def test_mirror_stays_for_a_not_yet_synced_source_with_the_same_url(db, repos, origin):
    fp = git_utils.compute_repo_fingerprint(origin)
    add_source(db, origin, None)
    bare = checkout(repos, origin, fp, 454545)

    assert run(remove_git_checkout(db, 454545, fp, repos))["mirror"] is False
    assert os.path.isdir(bare)
    assert worktree_names(bare) == [os.path.basename(bare)]


def test_cleanup_holds_the_fetch_lock_of_the_mirror(db, repos, origin):
    fp = fingerprint()
    checkout(repos, origin, fp, 464646)
    seen = []

    @asynccontextmanager
    async def recording_lock(key, log=None):
        async with _git_fetch_lock(key, log):
            seen.append((key, redis_client.get(f"lock:git_fetch:{key}") is not None))
            yield

    run(remove_git_checkout(db, 464646, fp, repos, lock=recording_lock))

    assert seen == [(fp, True)]
    assert redis_client.get(f"lock:git_fetch:{fp}") is None


def test_waits_while_the_deleted_source_is_still_syncing(db, repos, origin):
    fp = fingerprint()
    checkout(repos, origin, fp, 474747)
    lock = sync_lock.SyncLock(474747)
    assert lock.acquire()
    try:
        with pytest.raises(SourceStillSyncing):
            run(remove_git_checkout(db, 474747, fp, repos))
    finally:
        lock.release()
    assert os.path.isdir(git_utils.worktree_path(repos, 474747))


def test_sweep_removes_only_orphans(db, repos, origin, tmp_path):
    used_fp, orphan_fp = fingerprint(), fingerprint()
    live = add_source(db, origin, used_fp)
    used_bare = checkout(repos, origin, used_fp, live.id)
    checkout(repos, origin, used_fp, live.id + 200_000)
    orphan_bare = checkout(repos, origin, orphan_fp, live.id + 300_000)
    stale = os.path.join(repos, "trash", "abgebrochen")
    os.makedirs(stale)
    os.utime(stale, (0, 0))

    assert run(sweep_orphaned_git_checkouts(db, repos)) == {"worktrees": 2, "mirrors": 1}

    assert sorted(os.listdir(os.path.join(repos, "wt"))) == [f"ks_{live.id}"]
    assert worktree_names(used_bare) == sorted([os.path.basename(used_bare), f"ks_{live.id}"])
    assert not os.path.exists(orphan_bare)
    assert os.listdir(os.path.join(repos, "trash")) == []


def test_recent_trash_of_a_running_cleanup_is_left_alone(repos):
    running = os.path.join(repos, "trash", "läuft")
    os.makedirs(running)
    git_cleanup._empty_trash(repos, [])
    assert os.path.isdir(running)
