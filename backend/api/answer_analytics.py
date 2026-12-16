"""Auswertung der Antworten (E-30): Kennzahlen, Lücken-Arbeitsliste, Einstellungen und Recht „Auswertung“."""

from datetime import timedelta
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from codena_models.answer_analytics import MIN_GROUP_SIZE_FLOOR, AnalyticsViewer
from codena_models.database import User
from core.auth_dependency import get_current_user
from core.db_setup import get_db
from core.teams import require_admin
from services import answer_analytics_report as report
from services import answer_analytics_themes as themes
from services.answer_signals import delete_all_signals, get_settings

router = APIRouter(prefix="/analytics", tags=["analytics"])


def require_viewer(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> User:
    if not report.can_view_analytics(db, user):
        raise HTTPException(status_code=403, detail="Kein Zugriff auf die Auswertung")
    return user


class SettingsUpdate(BaseModel):
    enabled: bool
    retention_days: int = Field(ge=7, le=730)
    min_group_size: int = Field(ge=MIN_GROUP_SIZE_FLOOR, le=50)
    minutes_per_answer: int = Field(ge=0, le=240)


class GapUpdate(BaseModel):
    status: Optional[Literal["open", "in_progress", "dismissed"]] = None
    note: Optional[str] = Field(default=None, max_length=2000)
    insight_id: Optional[int] = None


def _settings_payload(settings) -> dict:
    return {
        "enabled": settings.enabled,
        "retention_days": settings.retention_days,
        "min_group_size": settings.min_group_size,
        "minutes_per_answer": settings.minutes_per_answer,
        "updated_at": settings.updated_at.isoformat() if settings.updated_at else None,
    }


def _scope(days, start, end, project_id, channel, topic_id) -> report.Scope:
    try:
        first, last = report.parse_day(start), report.parse_day(end)
    except ValueError:
        raise HTTPException(status_code=400, detail="Datum im Format JJJJ-MM-TT erwartet")
    if first and last:
        if last < first:
            raise HTTPException(status_code=400, detail="Ende liegt vor dem Anfang")
        first_end = (first, last + timedelta(days=1))
    else:
        first_end = report.default_scope(days)
    return report.Scope(
        start=first_end[0],
        end=first_end[1],
        project_id=project_id,
        channel=channel,
        topic_id=topic_id,
    )


def _summary(db, user, scope) -> dict:
    try:
        return report.summary(db, user, scope)
    except report.AnalyticsNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.get("/summary")
def read_summary(
    days: int = Query(default=90, ge=7, le=730),
    start: Optional[str] = None,
    end: Optional[str] = None,
    project_id: Optional[int] = None,
    channel: Optional[str] = None,
    topic_id: Optional[int] = None,
    db: Session = Depends(get_db),
    user: User = Depends(require_viewer),
):
    return _summary(db, user, _scope(days, start, end, project_id, channel, topic_id))


@router.get("/themes")
def read_themes(
    days: int = Query(default=90, ge=7, le=730),
    start: Optional[str] = None,
    end: Optional[str] = None,
    project_id: Optional[int] = None,
    channel: Optional[str] = None,
    limit: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
    user: User = Depends(require_viewer),
):
    try:
        return themes.list_themes(
            db, user, _scope(days, start, end, project_id, channel, None), limit=limit
        )
    except report.AnalyticsNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc))


class ThemeUpdate(BaseModel):
    topic_id: Optional[int] = None


@router.patch("/themes/{theme_id}")
def patch_theme(
    theme_id: int,
    body: ThemeUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(require_viewer),
):
    try:
        return themes.set_theme_topic(db, user, theme_id, body.topic_id)
    except report.AnalyticsNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.get("/summary.csv")
def export_summary(
    days: int = Query(default=90, ge=7, le=730),
    start: Optional[str] = None,
    end: Optional[str] = None,
    project_id: Optional[int] = None,
    channel: Optional[str] = None,
    topic_id: Optional[int] = None,
    db: Session = Depends(get_db),
    user: User = Depends(require_viewer),
):
    data = _summary(db, user, _scope(days, start, end, project_id, channel, topic_id))
    return Response(
        content=report.summary_csv(data),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="codena-auswertung.csv"'},
    )


@router.get("/gaps")
def read_gaps(
    status: list[str] = Query(default=["open", "in_progress"]),
    project_id: Optional[int] = None,
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    user: User = Depends(require_viewer),
):
    return report.list_gaps(
        db, user, statuses=status, project_id=project_id, limit=limit, offset=offset
    )


@router.patch("/gaps/{gap_id}")
def patch_gap(
    gap_id: int,
    body: GapUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(require_viewer),
):
    try:
        return report.update_gap(
            db,
            user,
            gap_id,
            status=body.status,
            note=body.note,
            insight_id=body.insight_id,
            fields=set(body.model_fields_set),
        )
    except report.AnalyticsNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/gaps/{gap_id}/check")
def start_gap_check(
    gap_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_viewer),
):
    """Friert bis zu drei Beispielfragen ein; im Chat gestellt und belegt beantwortet, gilt die Lücke als erledigt."""
    try:
        return report.start_gap_check(db, user, gap_id)
    except report.AnalyticsNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/settings")
def read_settings(db: Session = Depends(get_db), user: User = Depends(require_viewer)):
    return _settings_payload(get_settings(db))


@router.put("/settings")
def write_settings(
    body: SettingsUpdate, db: Session = Depends(get_db), user: User = Depends(require_admin)
):
    settings = get_settings(db)
    settings.enabled = body.enabled
    settings.retention_days = body.retention_days
    settings.min_group_size = body.min_group_size
    settings.minutes_per_answer = body.minutes_per_answer
    settings.updated_by_user_id = user.id
    db.commit()
    db.refresh(settings)
    return _settings_payload(settings)


@router.delete("/signals")
def delete_signals(db: Session = Depends(get_db), user: User = Depends(require_admin)):
    return {"deleted": delete_all_signals(db)}


@router.get("/viewers")
def list_viewers(db: Session = Depends(get_db), user: User = Depends(require_admin)):
    return [row.user_id for row in db.query(AnalyticsViewer.user_id).all()]


@router.put("/viewers/{user_id}", status_code=204)
def grant_viewer(user_id: int, db: Session = Depends(get_db), user: User = Depends(require_admin)):
    if db.query(User.id).filter(User.id == user_id).first() is None:
        raise HTTPException(status_code=404, detail="Nutzer nicht gefunden")
    if db.query(AnalyticsViewer).filter(AnalyticsViewer.user_id == user_id).first() is None:
        db.add(AnalyticsViewer(user_id=user_id, granted_by_user_id=user.id))
        db.commit()
    return Response(status_code=204)


@router.delete("/viewers/{user_id}", status_code=204)
def revoke_viewer(user_id: int, db: Session = Depends(get_db), user: User = Depends(require_admin)):
    db.query(AnalyticsViewer).filter(AnalyticsViewer.user_id == user_id).delete()
    db.commit()
    return Response(status_code=204)
