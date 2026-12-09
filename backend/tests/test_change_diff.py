"""Diff-Analyse gegen ein echtes Git-Arbeitsverzeichnis: nur der indizierte Stand, nur geänderte Routinen."""

import subprocess

import pytest

import core.config as cfg
from codena_models.database import CodeEdge, CodeEntity, KnowledgeSource
from services import change_diff

PAY_BASE = "".join(f"       LINE-{number}.\n" for number in range(1, 11))


@pytest.fixture
def repo(db_session, test_project, test_team, tmp_path, monkeypatch):
    """Git-Quelle mit zwei Ständen: PAY.cbl Zeile 6 geändert, Zeile 3 gelöscht, README neu."""
    source = KnowledgeSource(
        name="diff", type="Git", project_id=test_project, team_id=test_team, sync_status="completed"
    )
    db_session.add(source)
    db_session.flush()
    worktree = tmp_path / "wt" / f"ks_{source.id}"
    worktree.mkdir(parents=True)
    monkeypatch.setattr(cfg, "REPOS_ROOT", str(tmp_path), raising=False)

    def git(*args):
        return subprocess.check_output(["git", "-C", str(worktree), *args], text=True).strip()

    git("init", "-q")
    git("config", "user.email", "fixture@example.com")
    git("config", "user.name", "Fixture")
    pay = worktree / "app" / "PAY.cbl"
    pay.parent.mkdir()
    pay.write_text(PAY_BASE)
    (worktree / "app" / "CALLER.cbl").write_text("       CALL 'PAY'.\n")
    git("add", ".")
    git("commit", "-q", "-m", "base")
    base = git("rev-parse", "HEAD")
    lines = PAY_BASE.splitlines(keepends=True)
    lines[5] = "       CHANGED-6.\n"
    del lines[2]
    pay.write_text("".join(lines))
    (worktree / "README.md").write_text("neu\n")
    git("add", ".")
    git("commit", "-q", "-m", "head")
    head = git("rev-parse", "HEAD")
    source.sync_cursor = {"last_commit": head}

    def entity(name, kind, path, start, end):
        row = CodeEntity(
            project_id=test_project,
            source_id=source.id,
            name=name,
            type=kind,
            file_path=path,
            qualified_name=name,
            start_line=start,
            end_line=end,
        )
        db_session.add(row)
        db_session.flush()
        return row

    program = entity("PAY", "program", "app/PAY.cbl", 1, 9)
    first = entity("PAY.FIRST", "paragraph", "app/PAY.cbl", 1, 3)
    second = entity("PAY.SECOND", "paragraph", "app/PAY.cbl", 4, 9)
    caller = entity("CALLER", "program", "app/CALLER.cbl", 1, 1)
    db_session.add(
        CodeEdge(
            project_id=test_project,
            source_id=source.id,
            src_entity_id=caller.id,
            dst_entity_id=second.id,
            dst_name="PAY.SECOND",
            type="CALL",
            resolution="resolved",
            src_start_line=1,
            src_end_line=1,
        )
    )
    db_session.commit()
    yield {
        "source": source,
        "base": base,
        "head": head,
        "git": git,
        "program": program,
        "first": first,
        "second": second,
        "caller": caller,
        "project": test_project,
        "team": test_team,
    }
    db_session.rollback()
    for model in (CodeEdge, CodeEntity):
        db_session.query(model).filter(model.source_id == source.id).delete()
    db_session.query(KnowledgeSource).filter(KnowledgeSource.project_id == test_project).delete()
    db_session.commit()


def _targets(db_session, repo, **overrides):
    args = {"source_id": None, "base_ref": repo["base"], "head_ref": repo["head"]}
    args.update(overrides)
    return change_diff._diff_targets(db_session, repo["project"], **args)


def test_diff_lists_changed_files_and_keeps_unindexed_ones_apart(db_session, repo):
    target = _targets(db_session, repo, base_ref="HEAD~1", head_ref="HEAD")
    assert target["base_commit"] == repo["base"] and target["head_commit"] == repo["head"]
    assert target["changed_files"] == ["README.md", "app/PAY.cbl"]
    assert target["indexed_files"] == ["app/PAY.cbl"]
    assert target["unindexed_files"] == ["README.md"]
    assert target["changed_file_count"] == 2 and not target["truncated"]


def test_changed_head_lines_select_the_innermost_routine(db_session, repo):
    target = _targets(db_session, repo)
    changed, ranges = change_diff._changed_entities(db_session, repo["project"], target)
    assert changed == [repo["second"].id], "Programm und unveränderter Nachbar bleiben draußen"
    anchors = [hunk["deletion_anchor"] for hunk in ranges["app/PAY.cbl"]]
    assert anchors == [True, False], "gelöschte Zeile 3 ist nur ein Anker"


def test_diff_impact_reaches_the_callers_of_the_changed_routine(db_session, repo):
    impact = change_diff._diff_impact(
        db_session,
        project_id=repo["project"],
        source_id=repo["source"].id,
        base_ref=repo["base"],
        head_ref=repo["head"],
        direction="incoming",
        hops=2,
        limit=40,
    )
    assert impact["status"] == "ok"
    assert impact["target"]["changed_entity_ids"] == [repo["second"].id]
    assert {node["id"] for node in impact["nodes"]} >= {repo["second"].id, repo["caller"].id}
    assert impact["target"]["unindexed_files"] == ["README.md"]
    assert impact["impact_summary"]["limitations"]


@pytest.mark.parametrize(
    "revision, error",
    [
        ("", "non-empty ref"),
        ("x" * 257, "non-empty ref"),
        ("gibt-es-nicht", "is not available"),
        ("--output=/tmp/x", "is not available"),
    ],
)
def test_revisions_are_verified_and_never_passed_as_options(db_session, repo, revision, error):
    assert error in _targets(db_session, repo, base_ref=revision)["error"]


def test_only_the_indexed_and_checked_out_head_can_be_analyzed(db_session, repo):
    assert "differs from the indexed" in _targets(db_session, repo, head_ref=repo["base"])["error"]
    repo["git"]("checkout", "-q", repo["base"])
    assert "worktree differs" in _targets(db_session, repo)["error"]
    repo["git"]("checkout", "-q", repo["head"])
    repo["source"].sync_status = "syncing"
    db_session.commit()
    assert "completed Git source sync" in _targets(db_session, repo)["error"]


def test_source_must_be_unambiguous_and_synced_locally(db_session, repo, tmp_path, monkeypatch):
    assert "No matching Git source" in _targets(db_session, repo, source_id=10**9)["error"]
    second = KnowledgeSource(
        name="zweite", type="git", project_id=repo["project"], team_id=repo["team"]
    )
    db_session.add(second)
    db_session.commit()
    assert "source_id is required" in _targets(db_session, repo)["error"]
    assert (
        "worktree for this source is unavailable"
        in _targets(db_session, repo, source_id=second.id)["error"]
    )


@pytest.mark.parametrize(
    "path, safe",
    [("app/PAY.cbl", True), ("", False), ("/etc/passwd", False), ("a/../b", False), (".", False)],
)
def test_diff_paths_stay_inside_the_repository(path, safe):
    assert change_diff._safe_diff_path(path) is safe


def test_a_worktree_outside_the_repository_root_is_refused(tmp_path):
    assert change_diff._git_worktree(tmp_path, 5) is None  # existiert nicht
    (tmp_path / "wt" / "ks_5").mkdir(parents=True)
    assert change_diff._git_worktree(tmp_path.resolve(), 5) == (tmp_path / "wt" / "ks_5").resolve()
