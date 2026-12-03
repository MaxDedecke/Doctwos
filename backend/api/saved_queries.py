"""Gespeicherte Abfragen: Frage samt Filtern anlegen, bearbeiten, löschen und erneut ausführen (DRV-Abgleich M4, A3).

    GET    /saved-queries?project_id=…&topic_id=… — eigene und geteilte Abfragen (Thema schließt Unterthemen ein)
    POST   /saved-queries                         — anlegen
    PATCH  /saved-queries/{id}                    — ändern (Ersteller oder Admin)
    DELETE /saved-queries/{id}                    — löschen (Ersteller oder Admin)

Ausgeführt wird im Chat: Die Oberfläche übernimmt Frage und Filter in eine neue Anfrage. Eine Abfrage liegt optional
in einem Thema (Paket); so bündeln Pakete wiederkehrende Fragen und vermeiden doppelte Arbeit.
"""

from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import or_
from sqlalchemy.orm import Session

from codena_models.database import SavedQuery, Topic, User
from core.auth_dependency import get_current_user
from core.db_setup import get_db
from core.projects import assert_project_visible
from core.teams import is_admin
from services.topic_scope import visible_topics, with_descendants

router = APIRouter(prefix="/saved-queries", tags=["saved_queries"])


class SavedQueryFilters(BaseModel):
    topic_ids: list[int] = Field(default_factory=list, max_length=20)
    source_id: Optional[int] = None
    source_filters: Optional[dict[str, str | list[str]]] = None
    chat_mode: Optional[Literal["normal", "evidence"]] = None


class SavedQueryCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    question: str = Field(min_length=1, max_length=8000)
    project_id: Optional[int] = None
    topic_id: Optional[int] = None
    filters: SavedQueryFilters = Field(default_factory=SavedQueryFilters)
    is_shared: bool = False


class SavedQueryUpdate(BaseModel):
    title: Optional[str] = Field(default=None, min_length=1, max_length=200)
    question: Optional[str] = Field(default=None, min_length=1, max_length=8000)
    topic_id: Optional[int] = None
    filters: Optional[SavedQueryFilters] = None
    is_shared: Optional[bool] = None


def _serialize(row: SavedQuery, user: User) -> dict:
    return {
        "id": row.id,
        "title": row.title,
        "question": row.question,
        "project_id": row.project_id,
        "topic_id": row.topic_id,
        "filters": row.filters or {},
        "is_shared": bool(row.is_shared),
        "is_own": row.owner_id == user.id,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


def _check_topic(db: Session, topic_id: Optional[int], project_id: Optional[int]) -> None:
    if topic_id is None:
        return
    topic = db.get(Topic, topic_id)
    if topic is None or topic.project_id not in (None, project_id):
        raise HTTPException(status_code=422, detail="Thema gehört nicht zum Projekt der Abfrage")


def _editable(db: Session, user: User, query_id: int) -> SavedQuery:
    row = db.get(SavedQuery, query_id)
    if row is None or (row.owner_id != user.id and not row.is_shared and not is_admin(user)):
        raise HTTPException(status_code=404, detail="Abfrage nicht gefunden")
    if row.project_id is not None:
        assert_project_visible(row.project_id, user, db)
    if row.owner_id != user.id and not is_admin(user):
        raise HTTPException(status_code=403, detail="Nur der Ersteller ändert eine Abfrage")
    return row


@router.get("")
def list_saved_queries(
    project_id: Optional[int] = Query(None, ge=1),
    topic_id: Optional[int] = Query(None, ge=1),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    if project_id is not None:
        assert_project_visible(project_id, user, db)
    query = db.query(SavedQuery).filter(
        SavedQuery.project_id == project_id
        if project_id is not None
        else SavedQuery.project_id.is_(None),
        or_(SavedQuery.owner_id == user.id, SavedQuery.is_shared.is_(True)),
    )
    if topic_id is not None:
        ids = with_descendants(visible_topics(db, project_id), [topic_id]) or {topic_id}
        query = query.filter(SavedQuery.topic_id.in_(ids))
    rows = query.order_by(SavedQuery.title, SavedQuery.id).all()
    return [_serialize(row, user) for row in rows]


@router.post("", status_code=201)
def create_saved_query(
    data: SavedQueryCreate, db: Session = Depends(get_db), user: User = Depends(get_current_user)
):
    if data.project_id is not None:
        assert_project_visible(data.project_id, user, db)
    _check_topic(db, data.topic_id, data.project_id)
    row = SavedQuery(
        project_id=data.project_id,
        topic_id=data.topic_id,
        owner_id=user.id,
        title=data.title.strip(),
        question=data.question.strip(),
        filters=data.filters.model_dump(exclude_none=True),
        is_shared=data.is_shared,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return _serialize(row, user)


@router.patch("/{query_id}")
def update_saved_query(
    query_id: int,
    data: SavedQueryUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    row = _editable(db, user, query_id)
    if data.title is not None:
        row.title = data.title.strip()
    if data.question is not None:
        row.question = data.question.strip()
    if "topic_id" in data.model_fields_set:
        _check_topic(db, data.topic_id, row.project_id)
        row.topic_id = data.topic_id
    if data.filters is not None:
        row.filters = data.filters.model_dump(exclude_none=True)
    if data.is_shared is not None:
        row.is_shared = data.is_shared
    db.commit()
    db.refresh(row)
    return _serialize(row, user)


@router.delete("/{query_id}")
def delete_saved_query(
    query_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)
):
    row = _editable(db, user, query_id)
    db.delete(row)
    db.commit()
    return {"message": "Abfrage gelöscht"}
