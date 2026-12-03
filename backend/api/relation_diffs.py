"""Beziehungsänderungen von Import zu Import (DRV-Abgleich S6).

    GET /relation-diffs?project_id=… | source_id=…  — Vergleiche, neueste zuerst (ohne Einzelheiten)
    GET /relation-diffs/{id}                          — ein Vergleich mit den gelisteten Änderungen

Berechnet werden die Vergleiche am Sync-Ende im Parser (``codena_models.relation_diff``).
"""

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from codena_models.database import KnowledgeSource, RelationDiff, User
from core.auth_dependency import get_current_user
from core.db_setup import get_db
from core.projects import assert_project_visible
from core.teams import is_admin

router = APIRouter(prefix="/relation-diffs", tags=["relation_diffs"])


def _assert_visible(db: Session, user: User, project_id: Optional[int]) -> None:
    if project_id is None:
        if not is_admin(user):
            raise HTTPException(status_code=404, detail="Vergleich nicht gefunden")
        return
    assert_project_visible(project_id, user, db)


def _serialize(row: RelationDiff, full: bool = False) -> dict:
    data = {
        "id": row.id,
        "project_id": row.project_id,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "summary": row.summary or {},
    }
    if full:
        data["changes"] = row.changes or []
    return data


@router.get("")
def list_relation_diffs(
    project_id: Optional[int] = Query(None, ge=1),
    source_id: Optional[int] = Query(None, ge=1),
    limit: int = Query(20, ge=1, le=50),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    if source_id is not None:
        source = db.get(KnowledgeSource, source_id)
        if source is None:
            raise HTTPException(status_code=404, detail="Quelle nicht gefunden")
        project_id = source.project_id
    _assert_visible(db, user, project_id)
    rows = (
        db.query(RelationDiff)
        .filter(
            RelationDiff.project_id == project_id
            if project_id is not None
            else RelationDiff.project_id.is_(None)
        )
        .order_by(RelationDiff.id.desc())
        .limit(limit)
        .all()
    )
    return [_serialize(row) for row in rows]


@router.get("/{diff_id}")
def get_relation_diff(
    diff_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)
):
    row = db.get(RelationDiff, diff_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Vergleich nicht gefunden")
    _assert_visible(db, user, row.project_id)
    return _serialize(row, full=True)
