"""Änderungspaket gegen eine echte DB: betroffener Code, freigegebene Belege, Tests und Zuständigkeit."""

import uuid

import pytest

import core.config as cfg
from codena_models.database import (
    CodeEdge,
    CodeEntity,
    DocumentChunk,
    EntityDocLink,
    KnowledgeLink,
    KnowledgeSource,
    Project,
    Team,
)
from services import change_package
from services.change_package import inspect_change_package


@pytest.fixture
def package(db_session, test_project, test_team, tmp_path, monkeypatch):
    monkeypatch.setattr(cfg, "REPOS_ROOT", str(tmp_path), raising=False)
    git = KnowledgeSource(name="repo", type="Git", project_id=test_project, team_id=test_team)
    jira = KnowledgeSource(name="jira", type="Jira", project_id=test_project, team_id=test_team)
    wiki = KnowledgeSource(
        name="wiki", type="Confluence", project_id=test_project, team_id=test_team
    )
    other_team = Team(name=f"pkg-other-{uuid.uuid4().hex[:8]}")
    db_session.add_all([git, jira, wiki, other_team])
    db_session.flush()
    other_project = Project(name="pkg-other", team_id=other_team.id)
    db_session.add(other_project)
    db_session.flush()
    worktree = tmp_path / "wt" / f"ks_{git.id}"
    (worktree / ".github").mkdir(parents=True)
    (worktree / ".github" / "CODEOWNERS").write_text(
        "# Zuständigkeit\n*.java @team-java\nsrc/main/** @team-pay\n[abc] @unsupported\n"
    )

    def entity(name, path, start=1, end=10):
        row = CodeEntity(
            project_id=test_project,
            source_id=git.id,
            name=name,
            qualified_name=name,
            type="method",
            file_path=path,
            start_line=start,
            end_line=end,
        )
        db_session.add(row)
        db_session.flush()
        return row

    service = entity("PayService.pay", "src/main/PayService.java")
    caller = entity("Checkout.run", "src/main/Checkout.java")
    test = entity("PayServiceTest.pays", "src/test/PayServiceTest.java")

    def edge(src, dst, kind="CALL", resolution="resolved", name=None):
        db_session.add(
            CodeEdge(
                project_id=test_project,
                source_id=git.id,
                src_entity_id=src.id,
                dst_entity_id=dst.id if dst else None,
                dst_name=name or dst.name,
                type=kind,
                resolution=resolution,
                src_start_line=3,
                src_end_line=3,
            )
        )

    edge(caller, service)
    edge(test, service)
    edge(service, None, resolution="dynamic", name="handler")

    def chunk(source, path, content, project=test_project, **meta):
        row = DocumentChunk(
            project_id=project,
            source_id=source.id if source else None,
            file_path=path,
            content=content,
            start_line=1,
            end_line=2,
            metadata_json=meta,
        )
        db_session.add(row)
        db_session.flush()
        return row

    issue = chunk(jira, "PAY-12", "Regression beim Bezahlen", issue_key="PAY-12")
    rule = chunk(wiki, "ENG/7", "Die Fachregel verlangt eine Prüfung", url="https://wiki/7")
    foreign = chunk(None, "fremd.md", "Fremdes Projekt", project=other_project.id)
    db_session.add_all(
        [
            EntityDocLink(
                project_id=test_project,
                entity_id=service.id,
                chunk_id=issue.id,
                doc_title="PAY-12 Fehler beim Bezahlen",
                source_type="Jira",
                status="approved",
            ),
            EntityDocLink(
                project_id=test_project,
                entity_id=service.id,
                chunk_id=rule.id,
                doc_title="Vorschlag",
                status="pending",
            ),
        ]
    )

    def knowledge_link(chunk_row, title, status="approved"):
        db_session.add(
            KnowledgeLink(
                project_id=test_project,
                source_a_type="entity",
                source_a_entity_id=service.id,
                source_a_title="PayService.pay",
                source_b_type="document",
                source_b_chunk_id=chunk_row.id,
                source_b_title=title,
                status=status,
            )
        )

    knowledge_link(rule, "Zahlungsregel")
    knowledge_link(foreign, "Fremd")
    db_session.commit()
    yield {"project": test_project, "service": service, "caller": caller, "test": test, "git": git}

    db_session.rollback()
    for model in (
        KnowledgeLink,
        EntityDocLink,
        CodeEdge,
        CodeEntity,
        DocumentChunk,
        KnowledgeSource,
    ):
        db_session.query(model).filter(
            model.project_id.in_([test_project, other_project.id])
        ).delete(synchronize_session=False)
    db_session.query(Project).filter(Project.id == other_project.id).delete()
    db_session.query(Team).filter(Team.id == other_team.id).delete()
    db_session.commit()


def test_package_collects_impact_documents_tests_and_owners(db_session, package):
    result = inspect_change_package(
        db_session, project_id=package["project"], entity_id=package["service"].id
    )
    assert result["status"] == "ok" and result["scope"]["input_mode"] == "entity_or_file"
    affected = {node["id"]: node for node in result["affected_code"]}
    caller_path = affected[package["caller"].id]["relationship_path"]
    assert caller_path["hops"] == 1 and caller_path["edges"][0]["relationship"] == "CALL"
    assert caller_path["edges"][0]["traversed_against_relationship"] is True

    titles = {record["title"]: record for record in result["linked_knowledge"]}
    assert set(titles) == {"PAY-12 Fehler beim Bezahlen", "Zahlungsregel"}, (
        "kein Vorschlag, kein Fremdprojekt"
    )
    assert titles["Zahlungsregel"]["classification"] == "possible_domain_rule"
    assert titles["Zahlungsregel"]["evidence"]["provenance"]["verification_status"] == "unverified"
    history = result["historical_issues"]
    assert [(item["issue_key"], item["bug_candidate"]) for item in history] == [("PAY-12", True)]

    tests = result["tests"]
    assert tests["status"] == "found" and tests["coverage_claim"] == "none"
    assert tests["items"][0]["entity"]["id"] == package["test"].id

    owners = {tuple(item["owners"]): item["files"] for item in result["responsibility"]["items"]}
    # Wie bei GitHub gewinnt die letzte passende Regel.
    assert owners == {
        ("@team-java",): ["src/test/PayServiceTest.java"],
        ("@team-pay",): ["src/main/Checkout.java", "src/main/PayService.java"],
    }
    assert result["responsibility"]["partial"], "die nicht unterstützte Zeile wird gemeldet"
    gaps = " ".join(result["evidence_gaps"])
    assert "Some CODEOWNERS patterns" in gaps and "Test mapping is unknown" not in gaps


def test_package_names_its_gaps_when_nothing_is_linked(db_session, package, tmp_path):
    (tmp_path / "wt" / f"ks_{package['git'].id}" / ".github" / "CODEOWNERS").unlink()
    result = inspect_change_package(
        db_session,
        project_id=package["project"],
        entity_id=package["caller"].id,
        direction="outgoing",
    )
    gaps = " ".join(result["evidence_gaps"])
    assert "No approved code-to-document links" not in gaps  # der aufgerufene Dienst hat Belege
    assert "No CODEOWNERS assignment" in gaps
    lonely = inspect_change_package(
        db_session, project_id=package["project"], entity_id=package["test"].id, hops=0
    )
    assert any("Test mapping is unknown" in gap for gap in lonely["evidence_gaps"])


@pytest.mark.parametrize(
    "kwargs, error",
    [
        ({"base_ref": "a", "entity_id": 1}, "cannot be combined"),
        ({"base_ref": "a"}, "requires both"),
        ({"source_id": 3, "entity_id": 1}, "only valid together"),
        ({}, "Provide entity_id"),
    ],
)
def test_package_arguments_are_checked_before_any_query(db_session, kwargs, error):
    assert error in inspect_change_package(db_session, project_id=1, **kwargs)["error"]


@pytest.mark.parametrize(
    "pattern, path, matches",
    [
        ("*.java", "src/main/A.java", True),
        ("/build.xml", "build.xml", True),
        ("/build.xml", "sub/build.xml", False),
        ("docs/", "docs/a/b.md", True),
        ("src/**/test/*", "src/a/b/test/X.java", True),
        ("src/*.cbl", "src/a/X.cbl", False),
        ("PAY?.cbl", "app/PAY1.cbl", True),
    ],
)
def test_codeowners_globs(pattern, path, matches):
    assert bool(change_package._codeowners_regex(pattern).fullmatch(path)) is matches


def test_unsupported_codeowners_patterns_are_skipped():
    for pattern in ("", "!negation", "[abc]"):
        assert change_package._codeowners_regex(pattern) is None


def test_oversized_codeowners_is_reported_not_parsed(tmp_path, monkeypatch):
    monkeypatch.setattr(change_package, "MAX_CODEOWNERS_BYTES", 10)
    (tmp_path / "CODEOWNERS").write_text("* @everyone-with-a-long-name\n")
    assert change_package._load_codeowners(tmp_path) == ([], "CODEOWNERS", True)
    assert change_package._load_codeowners(tmp_path / "leer") == ([], None, False)


def test_relationship_paths_follow_both_directions_from_the_changed_entity():
    impact = {
        "direction": "both",
        "target": {"entity_ids": [1]},
        "nodes": [{"id": 1, "file_path": "a"}, {"id": 2, "file_path": "b"}, {"id": 3}],
        "edges": [
            {"id": 10, "source": 2, "target": 1, "type": "CALL", "resolution": "resolved"},
            {"id": 11, "source": 1, "target": 3, "type": "USES", "resolution": "resolved"},
            {"id": 12, "source": 9, "target": 1, "type": "CALL", "resolution": "resolved"},
        ],
    }
    paths = change_package._relationship_paths(impact)
    assert paths[2]["edges"][0]["traversed_against_relationship"] is True
    assert paths[3]["edges"][0]["traversed_against_relationship"] is False
    assert 9 not in paths


def test_issue_keys_come_from_the_title_start():
    assert change_package._issue_key("PAY-12 Fehler") == "PAY-12"
    assert change_package._issue_key("Siehe PAY-12") is None
