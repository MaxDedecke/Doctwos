"""Der Agent liest indizierte Dokumente (angeheftete Jira-Issues) statt an „Datei lesen“ zu scheitern."""

import asyncio
import json

from codena_models.database import DocumentChunk, KnowledgeSource, User
from services.agent_tool_executor import AgentToolExecutor
from services.chat_sources import extract_tool_sources
from tests.conftest import TEST_USERNAME


def _issue(db_session, project_id, team_id):
    source = KnowledgeSource(name="jira", type="Jira", project_id=project_id, team_id=team_id)
    db_session.add(source)
    db_session.flush()
    for start, end, text in (
        (1, 12, "SYNCOPE-2013: Attributes set as uidOnCreate are not correctly filled"),
        (13, 31, "Kommentar: tritt nur bei gleichzeitigen Propagationen auf"),
    ):
        db_session.add(
            DocumentChunk(
                project_id=project_id,
                source_id=source.id,
                file_path="SYNCOPE-2013",
                content=text,
                start_line=start,
                end_line=end,
                metadata_json={"title": "SYNCOPE-2013", "source_type": "Jira"},
            )
        )
    db_session.flush()
    return source


def _executor(db_session, project_id, user_id):
    return AgentToolExecutor(
        repo_id=987654,
        repo_available=True,
        project_id=project_id,
        db_session=db_session,
        audit_user_id=user_id,
        audit_chat_session_id=None,
        audit_chat_message_id=None,
        walkthrough_documents=[],
        mcp_tool_map={},
        prompt="Was muss hier gemacht werden?",
    )


def test_read_file_on_a_pinned_issue_key_returns_the_indexed_issue(
    client, db_session, test_project, test_team
):
    source = _issue(db_session, test_project, test_team)
    user = db_session.query(User).filter(User.username == TEST_USERNAME).one()
    executor = _executor(db_session, test_project, user.id)

    result = json.loads(
        asyncio.run(
            executor.execute(
                "view_repo_file", {"file_path": "SYNCOPE-2013", "start_line": 1, "end_line": 31}
            )
        )
    )

    assert "error" not in result
    assert result["document_path"] == "SYNCOPE-2013" and result["source_id"] == source.id
    assert [section["start_line"] for section in result["sections"]] == [1, 13]
    assert "file_path" not in result  # keine Code-Ansicht für ein Ticket anbieten

    sources: list = []
    extract_tool_sources(
        {"type": "tool_result", "name": "view_repo_file", "result": json.dumps(result)},
        sources,
        987654,
    )
    assert sources == [{"file": "SYNCOPE-2013", "lines": [1, 31], "source_id": source.id}]


def test_read_document_narrows_to_the_requested_lines_and_names_unknown_keys(
    client, db_session, test_project, test_team
):
    _issue(db_session, test_project, test_team)
    user = db_session.query(User).filter(User.username == TEST_USERNAME).one()
    executor = _executor(db_session, test_project, user.id)

    later = json.loads(
        asyncio.run(executor.execute("read_document", {"path": "syncope-2013", "start_line": 20}))
    )
    assert [section["start_line"] for section in later["sections"]] == [13]

    missing = json.loads(asyncio.run(executor.execute("read_document", {"path": "SYNCOPE-9999"})))
    assert "search_knowledge" in missing["error"]


def test_documents_of_another_project_stay_hidden(client, db_session, test_project, test_team):
    _issue(db_session, test_project, test_team)
    user = db_session.query(User).filter(User.username == TEST_USERNAME).one()
    executor = _executor(db_session, test_project + 100000, user.id)

    result = json.loads(asyncio.run(executor.execute("read_document", {"path": "SYNCOPE-2013"})))

    assert "error" in result
