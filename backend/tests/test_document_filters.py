"""Filter einer Wissensquelle im Chat-Abruf (Status, Bearbeiter, Labels, Confluence-Bereich …)."""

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
    assert document_filters.active_filters(jira, {"state": "open", "x": "y"}) == {
        "state": ("open",)
    }
    assert (
        document_filters.active_filters(SimpleNamespace(type="Confluence"), {"state": "open"}) == {}
    )
    assert document_filters.filter_clause("Jira", {}) is None

    source = KnowledgeSource(id=1, name="Jira", type="Jira")
    announced = serialize_source(source)["document_filters"]
    assert announced["state"] == ["open", "closed"]
    assert announced["assignee"] == [] and announced["priority"] == []
    assert (
        "space"
        in serialize_source(KnowledgeSource(id=2, name="Wiki", type="Confluence"))[
            "document_filters"
        ]
    )
    assert (
        serialize_source(KnowledgeSource(id=3, name="Docs", type="Folder"))["document_filters"]
        == {}
    )


def test_the_model_is_told_about_the_filter_and_an_empty_result():
    note = document_filters.prompt_note("Syncope Jira", {"state": "open"}, 0)
    assert "„offen“" in note and "Neuindizierung" in note
    assert document_filters.prompt_note("Syncope Jira", {}, 3) == ""


def test_assignee_priority_and_labels_combine_with_the_state(db_session, test_project, test_team):
    jira = _chunks(
        db_session,
        test_project,
        test_team,
        "Jira",
        [
            {"doc_state": "open", "assignee": "Anna Berg", "priority": "High", "labels": ["ui"]},
            {"doc_state": "closed", "assignee": "Anna Berg", "priority": "High"},
            {"doc_state": "open", "assignee": "Ben Ott", "labels": ["ui", "backend"]},
            {"doc_state": "open", "labels": "kein-array"},
        ],
    )

    assert _paths(db_session, jira, {"assignee": "Anna Berg"}) == ["ISSUE-0", "ISSUE-1"]
    assert _paths(db_session, jira, {"state": "open", "assignee": "Anna Berg"}) == ["ISSUE-0"]
    assert _paths(db_session, jira, {"label": "ui"}) == ["ISSUE-0", "ISSUE-2"]
    assert _paths(db_session, jira, {"label": "backend", "priority": "High"}) == []
    assert document_filters.chunk_matches(
        SimpleNamespace(metadata_json={"labels": ["ui"], "doc_state": "open"}),
        "Jira",
        {"label": "ui", "state": "open"},
    )
    assert not document_filters.chunk_matches(
        SimpleNamespace(metadata_json={"assignee": "Ben Ott"}), "Jira", {"assignee": "Anna Berg"}
    )


def test_values_come_from_the_index_most_frequent_first(db_session, test_project, test_team):
    jira = _chunks(
        db_session,
        test_project,
        test_team,
        "Jira",
        [
            {"assignee": "Anna Berg", "labels": ["ui"]},
            {"assignee": "Anna Berg", "labels": ["ui", "backend"]},
            {"assignee": "Ben Ott", "labels": "kein-array"},
            {},
        ],
    )
    # Ein zweiter Abschnitt desselben Tickets zählt nicht doppelt.
    db_session.add(
        DocumentChunk(
            project_id=test_project,
            source_id=jira.id,
            file_path="ISSUE-2",
            content="Ticket, Teil 2",
            start_line=2,
            end_line=2,
            metadata_json={"assignee": "Ben Ott"},
        )
    )
    db_session.flush()

    assert document_filters.filter_values(db_session, jira, "assignee") == [
        {"value": document_filters.NONE_VALUE, "count": 1},
        {"value": "Anna Berg", "count": 2},
        {"value": "Ben Ott", "count": 1},
    ]
    assert document_filters.filter_values(db_session, jira, "assignee", "ott") == [
        {"value": "Ben Ott", "count": 1}
    ]
    assert document_filters.filter_values(db_session, jira, "label") == [
        {"value": "ui", "count": 2},
        {"value": "backend", "count": 1},
    ]
    assert document_filters.filter_values(db_session, jira, "state") == [
        {"value": "open", "count": None},
        {"value": "closed", "count": None},
    ]
    assert document_filters.filter_values(db_session, jira, "space") is None


def test_the_model_is_told_about_every_filter():
    note = document_filters.prompt_note(
        "Syncope Jira", {"state": "closed", "assignee": "Anna Berg"}, 2
    )
    assert "Status „geschlossen/erledigt“" in note and "Bearbeiter „Anna Berg“" in note


def test_the_menu_asks_the_api_for_the_values(client, db_session, test_project, test_team):
    jira = _chunks(db_session, test_project, test_team, "Jira", [{"priority": "High"}])
    db_session.commit()

    response = client.get(f"/knowledge-sources/{jira.id}/filter-values/priority")
    assert response.status_code == 200
    assert response.json() == {"name": "priority", "values": [{"value": "High", "count": 1}]}
    assert client.get(f"/knowledge-sources/{jira.id}/filter-values/space").status_code == 404


def test_several_values_of_one_filter_are_alternatives(db_session, test_project, test_team):
    jira = _chunks(
        db_session,
        test_project,
        test_team,
        "Jira",
        [
            {"doc_state": "open", "assignee": "Anna Berg", "priority": "Major", "labels": ["ui"]},
            {"doc_state": "open", "assignee": "Ben Ott", "priority": "Critical", "labels": ["db"]},
            {"doc_state": "closed", "assignee": "Ben Ott", "priority": "Major"},
            {"doc_state": "open", "assignee": "Cem Aydin", "priority": "Minor", "labels": ["api"]},
        ],
    )
    filters = document_filters.active_filters(jira, {"assignee": ["Anna Berg", "Ben Ott"]})

    assert _paths(db_session, jira, filters) == ["ISSUE-0", "ISSUE-1", "ISSUE-2"]
    both = document_filters.active_filters(
        jira, {"state": "open", "priority": ["Major", "Critical"]}
    )
    assert _paths(db_session, jira, both) == ["ISSUE-0", "ISSUE-1"]
    labels = document_filters.active_filters(jira, {"label": ["db", "api"]})
    assert _paths(db_session, jira, labels) == ["ISSUE-1", "ISSUE-3"]
    assert document_filters.chunk_matches(
        SimpleNamespace(metadata_json={"assignee": "Ben Ott"}), "Jira", filters
    )
    assert not document_filters.chunk_matches(
        SimpleNamespace(metadata_json={"assignee": "Cem Aydin"}), "Jira", filters
    )
    note = document_filters.prompt_note("Syncope Jira", both, 2)
    assert "Priorität „Major“ oder „Critical“" in note and "Status „offen“" in note


def test_the_model_learns_that_open_includes_in_progress():
    note = document_filters.prompt_note("Syncope Jira", {"state": ("open",)}, 4)
    assert "In Progress" in note


def test_unassigned_tickets_can_be_chosen_alone_or_with_people(db_session, test_project, test_team):
    jira = _chunks(
        db_session,
        test_project,
        test_team,
        "Jira",
        [
            {"doc_state": "open", "assignee": "Anna Berg"},
            {"doc_state": "open"},
            {"doc_state": "closed", "assignee": ""},
        ],
    )
    none = document_filters.NONE_VALUE
    alone = document_filters.active_filters(jira, {"assignee": none})
    assert _paths(db_session, jira, alone) == ["ISSUE-1", "ISSUE-2"]
    mixed = document_filters.active_filters(
        jira, {"assignee": [none, "Anna Berg"], "state": "open"}
    )
    assert _paths(db_session, jira, mixed) == ["ISSUE-0", "ISSUE-1"]
    assert document_filters.chunk_matches(SimpleNamespace(metadata_json={}), "Jira", alone)
    assert not document_filters.chunk_matches(
        SimpleNamespace(metadata_json={"assignee": "Anna Berg"}), "Jira", alone
    )
    values = document_filters.filter_values(db_session, jira, "assignee")
    assert values[0] == {"value": none, "count": 2}
    assert none not in [
        v["value"] for v in document_filters.filter_values(db_session, jira, "assignee", "Anna")
    ]
    assert "Bearbeiter „nicht zugewiesen“" in document_filters.prompt_note("Syncope Jira", alone, 2)


def test_gitlab_issues_without_assignees_count_as_unassigned(db_session, test_project, test_team):
    gitlab = _chunks(
        db_session,
        test_project,
        test_team,
        "GitLabIssues",
        [{"assignees": ["anna"]}, {"assignees": []}, {}],
    )
    unassigned = document_filters.active_filters(gitlab, {"assignee": document_filters.NONE_VALUE})
    assert _paths(db_session, gitlab, unassigned) == ["ISSUE-1", "ISSUE-2"]
    assert document_filters.filter_values(db_session, gitlab, "assignee")[0]["count"] == 2


def test_only_people_filters_offer_unassigned(db_session, test_project, test_team):
    jira = _chunks(db_session, test_project, test_team, "Jira", [{"priority": "Major"}, {}])
    assert document_filters.active_filters(jira, {"priority": document_filters.NONE_VALUE}) == {}
    assert all(
        v["value"] != document_filters.NONE_VALUE
        for v in document_filters.filter_values(db_session, jira, "priority")
    )


def test_a_filter_can_exclude_people_and_keeps_unassigned_tickets(
    db_session, test_project, test_team
):
    jira = _chunks(
        db_session,
        test_project,
        test_team,
        "Jira",
        [
            {"doc_state": "open", "assignee": "Anna Berg"},
            {"doc_state": "open", "assignee": "Ben Kurz"},
            {"doc_state": "open"},
            {"doc_state": "closed", "assignee": "Carla Neu"},
        ],
    )
    not_anna = document_filters.active_filters(jira, {"!assignee": "Anna Berg"})
    assert not_anna == {"!assignee": ("Anna Berg",)}
    assert _paths(db_session, jira, not_anna) == ["ISSUE-1", "ISSUE-2", "ISSUE-3"]

    neither = document_filters.active_filters(
        jira, {"!assignee": ["Anna Berg", "Ben Kurz"], "state": "open"}
    )
    assert _paths(db_session, jira, neither) == ["ISSUE-2"]
    assert document_filters.chunk_matches(SimpleNamespace(metadata_json={}), "Jira", not_anna)
    assert not document_filters.chunk_matches(
        SimpleNamespace(metadata_json={"assignee": "Anna Berg"}), "Jira", not_anna
    )

    # Ohne die Ausgenommenen ohne Angabe: „alle außer nicht zugewiesen“.
    assigned = document_filters.active_filters(jira, {"!assignee": document_filters.NONE_VALUE})
    assert _paths(db_session, jira, assigned) == ["ISSUE-0", "ISSUE-1", "ISSUE-3"]

    note = document_filters.prompt_note("Jira", neither, 1)
    assert "Bearbeiter weder „Anna Berg“ noch „Ben Kurz“" in note
    assert "Bearbeiter nicht „Anna Berg“" in document_filters.prompt_note("Jira", not_anna, 3)


def test_labels_can_be_excluded_including_entries_without_labels(
    db_session, test_project, test_team
):
    gitlab = _chunks(
        db_session,
        test_project,
        test_team,
        "GitLabIssues",
        [{"labels": ["bug"]}, {"labels": ["feature"]}, {"labels": []}, {}],
    )
    no_bugs = document_filters.active_filters(gitlab, {"!label": ["bug"]})
    assert _paths(db_session, gitlab, no_bugs) == ["ISSUE-1", "ISSUE-2", "ISSUE-3"]
    # Unbekannte Filter fallen auch ausgeschlossen weg.
    assert document_filters.active_filters(gitlab, {"!priority": "Major"}) == {}
