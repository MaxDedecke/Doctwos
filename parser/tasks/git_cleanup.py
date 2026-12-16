"""Plattenplatz gelöschter Git-Quellen freigeben: Worktree und nicht mehr geteilter Bare-Mirror.

Das Backend löscht nur die Zeilen und schickt danach ``cleanup_git_source`` mit Quelle und ``repo_fingerprint``.
Unter dem Fetch-Lock des Spiegels (derselbe wie beim Sync) werden die Verzeichnisse nur nach ``<repos>/trash``
umbenannt; gelöscht wird danach ohne Lock, denn bei großen Beständen dauert das Minuten und ein Sync derselben URL
soll so lange nicht warten. ``sweep_orphaned_git_checkouts`` räumt nachts ab, was dabei liegen blieb: Aufgabe nicht
zugestellt, Quelle zu lange noch im Sync, oder Reste von vor dieser Bereinigung.
"""

from __future__ import annotations

import logging
import os
import re
import shutil
import time
import uuid

from sqlalchemy import func
from sqlalchemy.orm import Session

import git_utils
from codena_models.database import KnowledgeSource
from connectors.git import _git_fetch_lock
from core import sync_lock
from db import REPOS_ROOT

logger = logging.getLogger(__name__)

# Einträge im Papierkorb, die so lange liegen, stammen aus einem abgebrochenen Lauf.
TRASH_GRACE_SECONDS = 3600
_WORKTREE_NAME = re.compile(r"ks_(\d+)")


class SourceStillSyncing(RuntimeError):
    """Die gelöschte Quelle hält noch ihre Sync-Sperre; ein laufender Sync legte den Worktree sonst wieder an."""


def worktree_fingerprint(repos_root: str, source_id: int) -> str | None:
    """Fingerprint des Spiegels, an dem der Worktree hängt, aus dessen ``.git``-Datei.

    Für Quellen ohne gespeicherten ``repo_fingerprint``: Ist ihr Worktree trotzdem da, nennt er den Spiegel."""
    git_file = os.path.join(git_utils.worktree_path(repos_root, source_id), ".git")
    try:
        with open(git_file, encoding="utf-8") as handle:
            content = handle.read().strip()
    except OSError:
        return None
    if not content.startswith("gitdir:"):
        return None
    gitdir = os.path.normpath(content.removeprefix("gitdir:").strip())
    bare = os.path.dirname(os.path.dirname(gitdir))
    name = os.path.basename(bare)
    if os.path.dirname(bare) != os.path.normpath(os.path.join(repos_root, "bare")):
        return None
    return name.removesuffix(".git") if name.endswith(".git") else None


def fingerprint_in_use(db: Session, fingerprint: str) -> bool:
    """Nutzt noch eine Quelle diesen Spiegel? Auch eine noch nie synchronisierte mit derselben URL zählt."""
    if db.query(KnowledgeSource.id).filter(KnowledgeSource.repo_fingerprint == fingerprint).first():
        return True
    unsynced = db.query(KnowledgeSource.url).filter(
        KnowledgeSource.repo_fingerprint.is_(None), func.lower(KnowledgeSource.type) == "git"
    )
    return any(
        url and git_utils.compute_repo_fingerprint(url) == fingerprint for (url,) in unsynced
    )


def _trash_dir(repos_root: str) -> str:
    return os.path.join(repos_root, "trash")


def _move_to_trash(path: str, repos_root: str, moved: list[str]) -> bool:
    """Nimmt ``path`` aus dem Layout. Liegt der Papierkorb auf einem anderen Dateisystem, wird sofort gelöscht."""
    if not os.path.lexists(path):
        return False
    trash = _trash_dir(repos_root)
    os.makedirs(trash, exist_ok=True)
    target = os.path.join(trash, f"{uuid.uuid4().hex}-{os.path.basename(path)}")
    try:
        os.rename(path, target)
    except OSError:
        shutil.rmtree(path, ignore_errors=True)
        return True
    moved.append(target)
    return True


def _prune(bare: str) -> None:
    if not os.path.isdir(bare):
        return
    try:
        git_utils.prune_worktrees(bare)
    except git_utils.GitCommandError:
        logger.warning("Worktree-Verweise in %s nicht bereinigt", bare, exc_info=True)


def _empty_trash(repos_root: str, moved: list[str]) -> None:
    for path in moved:
        shutil.rmtree(path, ignore_errors=True)
    trash = _trash_dir(repos_root)
    if not os.path.isdir(trash):
        return
    cutoff = time.time() - TRASH_GRACE_SECONDS
    for entry in os.scandir(trash):
        try:
            stale = entry.stat(follow_symlinks=False).st_mtime < cutoff
        except OSError:
            continue
        if stale:
            shutil.rmtree(entry.path, ignore_errors=True)


def _discard_mirror_if_unused(
    db: Session, fingerprint: str, repos_root: str, moved: list[str]
) -> bool:
    """Erwartet den Fetch-Lock des Spiegels."""
    bare = git_utils.bare_path(repos_root, fingerprint)
    _prune(bare)
    if not os.path.isdir(bare) or fingerprint_in_use(db, fingerprint):
        return False
    return _move_to_trash(bare, repos_root, moved)


async def remove_git_checkout(
    db: Session,
    source_id: int,
    repo_fingerprint: str | None,
    repos_root: str = REPOS_ROOT,
    lock=_git_fetch_lock,
) -> dict:
    """Worktree einer gelöschten Quelle entfernen, ihren Spiegel nur, wenn keine andere Quelle ihn mehr nutzt."""
    if sync_lock.is_held(source_id):
        raise SourceStillSyncing(f"Quelle {source_id} synchronisiert noch.")
    fingerprint = repo_fingerprint or worktree_fingerprint(repos_root, source_id)
    worktree = git_utils.worktree_path(repos_root, source_id)
    moved: list[str] = []
    try:
        if fingerprint is None:
            return {
                "source_id": source_id,
                "worktree": _move_to_trash(worktree, repos_root, moved),
                "mirror": False,
            }
        async with lock(fingerprint):
            removed_worktree = _move_to_trash(worktree, repos_root, moved)
            removed_mirror = _discard_mirror_if_unused(db, fingerprint, repos_root, moved)
        return {"source_id": source_id, "worktree": removed_worktree, "mirror": removed_mirror}
    finally:
        _empty_trash(repos_root, moved)


async def sweep_orphaned_git_checkouts(
    db: Session, repos_root: str = REPOS_ROOT, lock=_git_fetch_lock
) -> dict:
    """Worktrees ohne Quelle und Spiegel ohne nutzende Quelle entfernen."""
    worktrees = mirrors = 0
    wt_root = os.path.join(repos_root, "wt")
    entries = sorted(os.listdir(wt_root)) if os.path.isdir(wt_root) else []
    for name in entries:
        match = _WORKTREE_NAME.fullmatch(name)
        if not match:
            continue
        source_id = int(match.group(1))
        if db.query(KnowledgeSource.id).filter(KnowledgeSource.id == source_id).first():
            continue
        try:
            result = await remove_git_checkout(db, source_id, None, repos_root, lock)
        except SourceStillSyncing:
            continue
        worktrees += int(result["worktree"])
        mirrors += int(result["mirror"])

    bare_root = os.path.join(repos_root, "bare")
    names = sorted(os.listdir(bare_root)) if os.path.isdir(bare_root) else []
    for name in names:
        if not name.endswith(".git"):
            continue
        fingerprint = name.removesuffix(".git")
        if fingerprint_in_use(db, fingerprint):
            continue
        moved: list[str] = []
        try:
            async with lock(fingerprint):
                mirrors += int(_discard_mirror_if_unused(db, fingerprint, repos_root, moved))
        finally:
            _empty_trash(repos_root, moved)
    _empty_trash(repos_root, [])
    return {"worktrees": worktrees, "mirrors": mirrors}
