"""Git-Quellen aus einem Ordner auf dem Server (O-411): Adressen und Pfadregeln für Backend und Parser.

Ein Repository, das auf einem anderen Rechner geklont und auf den Server kopiert wurde, liegt unterhalb des
überwachten Ordners (Mount ``WATCHED_FOLDER`` → ``/watched``). Gespeichert wird es als ``file://``-Adresse; daraus
klont der Parser wie aus jeder anderen Adresse in seinen Bare-Mirror. Ein Verzeichnis (Klon, ``--mirror`` oder
bare) geht über den ``file://``-Transport, eine ``.bundle``-Datei nur über den nackten Pfad.

Nur Pfade unterhalb des überwachten Ordners: Sonst könnte eine Quelle die Git-Spiegel anderer Teams unter
``/repos`` oder andere Container-Dateien einlesen.
"""

from __future__ import annotations

import os
import re

LOCAL_PREFIX = "file://"
BUNDLE_SUFFIX = ".bundle"
WATCHED_ROOT = os.getenv("WATCHED_ROOT", "/watched")
# Entfernte Adressen, die eine Git-Quelle haben darf; alles andere (``file:``, ``ext::`` usw.) nur als lokaler
# Pfad unterhalb des überwachten Ordners.
_REMOTE = re.compile(r"^(https?|ssh|git)://[^/\s]+|^[\w.-]+@[\w.-]+:[^\s]")


def is_local_git_url(url: str | None) -> bool:
    return (url or "").lower().startswith(LOCAL_PREFIX)


def is_remote_git_url(url: str | None) -> bool:
    return bool(_REMOTE.match((url or "").strip()))


def local_git_path(url: str) -> str:
    return url[len(LOCAL_PREFIX) :]


def local_git_url(path: str) -> str:
    return f"{LOCAL_PREFIX}{path}"


def git_remote_arg(url: str) -> str:
    """Was ``git clone``/``fetch``/``ls-remote`` als Quelle bekommen."""
    if is_local_git_url(url) and url.lower().endswith(BUNDLE_SUFFIX):
        return local_git_path(url)
    return url


def within_watched_root(path: str, root: str | None = None) -> str | None:
    """Aufgelöster Pfad, wenn er (auch nach Symlinks) unterhalb des überwachten Ordners liegt, sonst None."""
    base = os.path.realpath(root or WATCHED_ROOT)
    resolved = os.path.realpath(path)
    if resolved == base or not resolved.startswith(base.rstrip(os.sep) + os.sep):
        return None
    return resolved


def local_repository_kind(path: str) -> str | None:
    """``bundle``, ``repository`` (Klon mit ``.git``) oder ``bare``; None, wenn dort kein Repository liegt."""
    if os.path.isfile(path):
        return "bundle" if path.lower().endswith(BUNDLE_SUFFIX) else None
    if os.path.exists(os.path.join(path, ".git")):
        return "repository"
    if os.path.isfile(os.path.join(path, "HEAD")) and os.path.isdir(os.path.join(path, "objects")):
        return "bare"
    return None


_USUAL_DEFAULTS = ("main", "master", "develop", "trunk")


def guess_default_branch(head_sha: str | None, branch_shas: dict[str, str]) -> str | None:
    """Standard-Branch eines Bundles, das HEAD nur als Commit nennt: der Branch auf demselben Commit.

    Zeigen mehrere darauf (frisch abgezweigter Release-Branch), gewinnt ein üblicher Name."""
    matches = [name for name, sha in branch_shas.items() if sha == head_sha]
    for name in _USUAL_DEFAULTS:
        if name in matches:
            return name
    return matches[0] if matches else None
