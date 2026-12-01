"""Statusfilter einer Wissensquelle im Chat-Abruf (nur offene bzw. geschlossene Tickets)."""

from types import SimpleNamespace

from api.serializers import serialize_source
from codena_models.database import DocumentChunk, KnowledgeSource
from services import document_filters


def _chunks(db_session, project_id, team_id, source_type, metas):
    source = KnowledgeSource(
        name=source_type, type=source_type, project_id=project_id, team_id=team_id
    )
    db_session.add(source)
    db_session.flush()
    for index, meta in enumerate(metas):
        db_session.add(
            DocumentChunk(
                project_id=project_id,
                source_id=source.id,
                file_path=f"ISSUE-{index}",
                content="Ticket",
                start_line=1,
                end_line=1,
                metadata_json=meta,
            )
        )
    db_session.flush()
    return source


def _paths(db_session, source, filters):
    clause = document_filters.filter_clause(source.type, filters)
    query = db_session.query(DocumentChunk).filter(DocumentChunk.source_id == source.id)
    return sorted(chunk.file_path for chunk in query.filter(clause))


def test_the_state_filter_selects_only_matching_tickets_in_the_query(
    db_session, test_project, test_team
):
    jira = _chunks(
        db_session,
        test_project,
        test_team,
        "Jira",
        [
            {"doc_state": "open"},
            {"doc_state": "closed"},
            {},
        ],  # das letzte: vor dem Filter indiziert
    )

    assert _paths(db_session, jira, {"state": "open"}) == ["ISSUE-0"]
    assert _paths(db_session, jira, {"state": "closed"}) == ["ISSUE-1"]


def test_gitlab_entries_indexed_before_the_unified_state_still_filter(
    db_session, test_project, test_team
):
    gitlab = _chunks(
        db_session,
        test_project,
        test_team,
        "GitLabIssues",
        [{"state": "opened"}, {"state": "closed"}, {"state": "opened", "doc_state": "open"}],
    )

    assert _paths(db_session, gitlab, {"state": "open"}) == ["ISSUE-0", "ISSUE-2"]
    assert _paths(db_session, gitlab, {"state": "closed"}) == ["ISSUE-1"]
    assert document_filters.chunk_matches(
        SimpleNamespace(metadata_json={"state": "opened"}), "GitLabIssues", {"state": "open"}
    )


def test_unknown_filters_are_dropped_and_sources_announce_theirs():
    jira = SimpleNamespace(type="Jira")
    assert document_filters.active_filters(jira, {"state": "open", "x": "y"}) == {"state": "open"}
    assert (
        document_filters.active_filters(SimpleNamespace(type="Confluence"), {"state": "open"}) == {}
    )
    assert document_filters.filter_clause("Jira", {}) is None

    source = KnowledgeSource(id=1, name="Jira", type="Jira")
    assert serialize_source(source)["document_filters"] == {"state": ["open", "closed"]}
    assert (
        serialize_source(KnowledgeSource(id=2, name="Wiki", type="Confluence"))["document_filters"]
        == {}
    )


def test_the_model_is_told_about_the_filter_and_an_empty_result():
    note = document_filters.prompt_note("Syncope Jira", {"state": "open"}, 0)
    assert "„offen“" in note and "Neuindizierung" in note
    assert document_filters.prompt_note("Syncope Jira", {}, 3) == ""
