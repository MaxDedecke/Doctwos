"""Beziehungsvergleich nach einem Re-Import (DRV-Abgleich S6)."""

import pytest

from codena_models.database import CodeEdge, CodeEntity, RelationDiff, RelationPair
from codena_models.relation_diff import record_relation_diff


@pytest.fixture
def code(db_session, test_project):
    def entity(path, name):
        row = CodeEntity(project_id=test_project, file_path=path, name=name, type="program")
        db_session.add(row)
        db_session.flush()
        return row

    def edge(src, dst, kind="CALL"):
        row = CodeEdge(
            project_id=test_project,
            src_entity_id=src.id,
            dst_entity_id=dst.id,
            dst_name=dst.name,
            type=kind,
            resolution="resolved",
        )
        db_session.add(row)
        db_session.flush()
        return row

    rente, zahlung, buchung = (
        entity("src/RENTE.cbl", "RENTE"),
        entity("src/ZAHLUNG.cbl", "ZAHLUNG"),
        entity("src/BUCHUNG.cbl", "BUCHUNG"),
    )
    yield type(
        "Code",
        (),
        {"entity": entity, "edge": edge, "rente": rente, "zahlung": zahlung, "buchung": buchung},
    )
    db_session.query(RelationDiff).filter(RelationDiff.project_id == test_project).delete()
    db_session.query(RelationPair).filter(RelationPair.project_key == test_project).delete()
    db_session.query(CodeEdge).filter(CodeEdge.project_id == test_project).delete()
    db_session.query(CodeEntity).filter(CodeEntity.project_id == test_project).delete()
    db_session.commit()


def test_first_import_is_the_baseline_then_changes_are_listed(
    client, db_session, test_project, code
):
    first = code.edge(code.rente, code.zahlung)
    code.edge(code.rente, code.buchung)
    baseline = db_session.get(RelationDiff, record_relation_diff(db_session, test_project))
    assert baseline.summary["baseline"] and baseline.summary["pairs_after"] == 2
    assert baseline.changes == []
    # Ohne Änderung entsteht kein neuer Vergleich.
    assert record_relation_diff(db_session, test_project) is None

    db_session.delete(first)
    code.edge(code.zahlung, code.buchung)
    code.edge(code.rente, code.buchung, "COPY")
    db_session.flush()
    diff = db_session.get(RelationDiff, record_relation_diff(db_session, test_project))
    db_session.commit()

    assert {k: diff.summary[k] for k in ("added", "removed", "changed")} == {
        "added": 1,
        "removed": 1,
        "changed": 1,
    }
    by_kind = {change["kind"]: change for change in diff.changes}
    assert by_kind["removed"]["dst"]["file_path"] == "src/ZAHLUNG.cbl"
    assert by_kind["removed"]["after"] is None
    assert by_kind["changed"]["before"] == {"count": 1, "types": ["CALL"]}
    assert by_kind["changed"]["after"] == {"count": 2, "types": ["CALL", "COPY"]}

    listed = client.get("/relation-diffs", params={"project_id": test_project}).json()
    assert [item["id"] for item in listed] == [diff.id, baseline.id]
    assert "changes" not in listed[0]
    full = client.get(f"/relation-diffs/{diff.id}").json()
    assert len(full["changes"]) == 3


def test_foreign_projects_stay_hidden(member_client, db_session):
    row = RelationDiff(project_id=None, summary={}, changes=[])
    db_session.add(row)
    db_session.commit()
    try:
        assert member_client.get(f"/relation-diffs/{row.id}").status_code == 404
    finally:
        db_session.delete(row)
        db_session.commit()
