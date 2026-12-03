"""Prüffragen und Prüfläufe je KI-Profil (DRV-Abgleich M6 Auswahltest, M10 fachliche Korrektheit).

    GET    /eval/questions?project_id=…            — Prüffragen des Projekts
    POST   /eval/questions                          — anlegen (Admin)
    PATCH  /eval/questions/{id}                     — ändern (Admin)
    DELETE /eval/questions/{id}                     — löschen (Admin)
    POST   /eval/questions/import?project_id=…      — {"cases": [...]} im Format von eval_chat_cases.json (Admin)
    GET    /eval/questions/export?project_id=…      — dasselbe Format zurück
    GET    /eval/runs?project_id=…                  — Läufe mit Kennzahlen, neueste zuerst
    POST   /eval/runs                               — Lauf für ein KI-Profil beginnen (Admin)
    GET    /eval/runs/{id}                          — Lauf mit allen Antworten
    POST   /eval/runs/{id}/results                  — Antwort einer Frage abgeben; der Server prüft sie (Admin)
    POST   /eval/runs/{id}/finish                   — Lauf abschließen (Admin)
    PATCH  /eval/runs/{id}/results/{question_id}    — fachliche Bewertung: richtig, teilweise, falsch
    DELETE /eval/runs/{id}                          — löschen (Admin)

Die Oberfläche stellt jede Frage als gewöhnliche Chat-Anfrage mit ``llm_profile_id`` und gibt Antwort und
Quellen hier ab; so läuft kein langer Vorgang in einem Request. Die maschinelle Prüfung
(``services/eval_scoring.py``) ist dieselbe wie in ``scripts/eval_chat.py``; die fachliche Bewertung durch
Projektmitglieder misst, was sich nicht als Muster ausdrücken lässt.
"""

import re
from datetime import datetime, timezone
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from codena_models.database import AIProfile, EvalQuestion, EvalRun, User
from core.auth_dependency import get_current_user
from core.db_setup import get_db
from core.projects import assert_project_visible
from core.teams import require_admin
from services.eval_scoring import score

router = APIRouter(prefix="/eval", tags=["eval"])

_MAX_ANSWER = 40_000
_MAX_SOURCES = 60


class Cite(BaseModel):
    file: str = Field(min_length=1, max_length=1000)
    lines: tuple[int, int]


class Checks(BaseModel):
    answer_all: list[str] = Field(default_factory=list, max_length=30)
    answer_any: list[str] = Field(default_factory=list, max_length=30)
    no_claim: Optional[str] = None
    cites: list[Cite] = Field(default_factory=list, max_length=20)

    @field_validator("answer_all", "answer_any")
    @classmethod
    def _patterns(cls, values: list[str]) -> list[str]:
        for value in values:
            _compile(value)
        return values

    @field_validator("no_claim")
    @classmethod
    def _claim(cls, value: Optional[str]) -> Optional[str]:
        if value:
            _compile(value)
        return value or None


def _compile(pattern: str) -> None:
    try:
        re.compile(pattern)
    except re.error as exc:
        raise ValueError(f"Ungültiger regulärer Ausdruck /{pattern}/: {exc}") from exc


class QuestionIn(BaseModel):
    label: str = Field(min_length=1, max_length=200)
    question: str = Field(min_length=1, max_length=8000)
    checks: Checks = Field(default_factory=Checks)
    reference_answer: Optional[str] = Field(default=None, max_length=20000)


class QuestionCreate(QuestionIn):
    project_id: int


class QuestionUpdate(BaseModel):
    label: Optional[str] = Field(default=None, min_length=1, max_length=200)
    question: Optional[str] = Field(default=None, min_length=1, max_length=8000)
    checks: Optional[Checks] = None
    reference_answer: Optional[str] = Field(default=None, max_length=20000)


class ImportCase(BaseModel):
    id: Optional[str] = None
    label: Optional[str] = None
    question: str = Field(min_length=1, max_length=8000)
    checks: Checks = Field(default_factory=Checks)
    reference_answer: Optional[str] = None


class ImportBody(BaseModel):
    cases: list[ImportCase] = Field(max_length=500)


class RunCreate(BaseModel):
    project_id: int
    profile_id: int


class ResultIn(BaseModel):
    question_id: int
    answer: str = ""
    sources: list[dict] = Field(default_factory=list)
    tool_calls: int = 0
    seconds: float = 0
    error: Optional[str] = Field(default=None, max_length=2000)


class RatingIn(BaseModel):
    rating: Optional[Literal["correct", "partial", "wrong"]] = None
    note: Optional[str] = Field(default=None, max_length=4000)


def _question(row: EvalQuestion) -> dict:
    return {
        "id": row.id,
        "project_id": row.project_id,
        "label": row.label,
        "question": row.question,
        "checks": row.checks or {},
        "reference_answer": row.reference_answer,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


def _checks(checks: Checks) -> dict:
    return checks.model_dump(exclude_none=True, exclude_defaults=True)


def summary(results: list[dict]) -> dict:
    """Kennzahlen eines Laufs: maschinell bestanden, Prüfpunkte, fachliche Bewertung, Dauer."""
    answered = [item for item in results if not item.get("error")]
    items = [ok for item in answered for _, ok in item.get("items") or []]
    ratings = [item.get("rating") for item in results if item.get("rating")]
    seconds = [item.get("seconds") or 0 for item in answered]
    return {
        "answered": len(answered),
        "errors": len(results) - len(answered),
        "passed": sum(1 for item in answered if item.get("passed")),
        "checks_ok": sum(1 for ok in items if ok),
        "checks_total": len(items),
        "rated": len(ratings),
        "correct": ratings.count("correct"),
        "partial": ratings.count("partial"),
        "wrong": ratings.count("wrong"),
        "avg_seconds": round(sum(seconds) / len(seconds), 1) if seconds else None,
    }


def _run(row: EvalRun, full: bool = False) -> dict:
    data = {
        "id": row.id,
        "project_id": row.project_id,
        "profile_id": row.profile_id,
        "profile_name": row.profile_name,
        "model": row.model,
        "status": row.status,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "finished_at": row.finished_at.isoformat() if row.finished_at else None,
        "summary": summary(row.results or []),
    }
    if full:
        data["results"] = row.results or []
    return data


def _visible_question(db: Session, user: User, question_id: int) -> EvalQuestion:
    row = db.get(EvalQuestion, question_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Prüffrage nicht gefunden")
    assert_project_visible(row.project_id, user, db)
    return row


def _visible_run(db: Session, user: User, run_id: int) -> EvalRun:
    row = db.get(EvalRun, run_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Prüflauf nicht gefunden")
    assert_project_visible(row.project_id, user, db)
    return row


# ── Prüffragen ───────────────────────────────────────────────────────────────


@router.get("/questions")
def list_questions(
    project_id: int = Query(..., ge=1),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    assert_project_visible(project_id, user, db)
    rows = (
        db.query(EvalQuestion)
        .filter(EvalQuestion.project_id == project_id)
        .order_by(EvalQuestion.label, EvalQuestion.id)
        .all()
    )
    return [_question(row) for row in rows]


@router.post("/questions", status_code=201)
def create_question(
    data: QuestionCreate, db: Session = Depends(get_db), user: User = Depends(require_admin)
):
    assert_project_visible(data.project_id, user, db)
    row = EvalQuestion(
        project_id=data.project_id,
        label=data.label.strip(),
        question=data.question.strip(),
        checks=_checks(data.checks),
        reference_answer=(data.reference_answer or "").strip() or None,
        created_by=user.id,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return _question(row)


@router.patch("/questions/{question_id}")
def update_question(
    question_id: int,
    data: QuestionUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(require_admin),
):
    row = _visible_question(db, user, question_id)
    if data.label is not None:
        row.label = data.label.strip()
    if data.question is not None:
        row.question = data.question.strip()
    if data.checks is not None:
        row.checks = _checks(data.checks)
    if "reference_answer" in data.model_fields_set:
        row.reference_answer = (data.reference_answer or "").strip() or None
    db.commit()
    db.refresh(row)
    return _question(row)


@router.delete("/questions/{question_id}")
def delete_question(
    question_id: int, db: Session = Depends(get_db), user: User = Depends(require_admin)
):
    db.delete(_visible_question(db, user, question_id))
    db.commit()
    return {"message": "Prüffrage gelöscht"}


@router.post("/questions/import")
def import_questions(
    body: ImportBody,
    project_id: int = Query(..., ge=1),
    db: Session = Depends(get_db),
    user: User = Depends(require_admin),
):
    """Übernimmt Fälle im Format von eval_chat_cases.json; gleiche Bezeichnung ersetzt die vorhandene Frage."""
    assert_project_visible(project_id, user, db)
    existing = {
        row.label: row
        for row in db.query(EvalQuestion).filter(EvalQuestion.project_id == project_id)
    }
    created = updated = 0
    for case in body.cases:
        label = (case.label or case.id or case.question[:80]).strip()[:200]
        if case.id and case.label and not case.label.startswith(case.id):
            label = f"{case.id} {case.label}"[:200]
        row = existing.get(label)
        if row is None:
            row = EvalQuestion(project_id=project_id, label=label, created_by=user.id)
            db.add(row)
            existing[label] = row
            created += 1
        else:
            updated += 1
        row.question = case.question.strip()
        row.checks = _checks(case.checks)
        row.reference_answer = (case.reference_answer or "").strip() or None
    db.commit()
    return {"created": created, "updated": updated}


@router.get("/questions/export")
def export_questions(
    project_id: int = Query(..., ge=1),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    return {
        "version": 1,
        "cases": [
            {
                "label": item["label"],
                "question": item["question"],
                "checks": item["checks"],
                **(
                    {"reference_answer": item["reference_answer"]}
                    if item["reference_answer"]
                    else {}
                ),
            }
            for item in list_questions(project_id, db, user)
        ],
    }


# ── Prüfläufe ────────────────────────────────────────────────────────────────


@router.get("/runs")
def list_runs(
    project_id: int = Query(..., ge=1),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    assert_project_visible(project_id, user, db)
    rows = (
        db.query(EvalRun)
        .filter(EvalRun.project_id == project_id)
        .order_by(EvalRun.created_at.desc(), EvalRun.id.desc())
        .limit(100)
        .all()
    )
    return [_run(row) for row in rows]


@router.post("/runs", status_code=201)
def create_run(data: RunCreate, db: Session = Depends(get_db), user: User = Depends(require_admin)):
    assert_project_visible(data.project_id, user, db)
    profile = db.get(AIProfile, data.profile_id)
    if profile is None:
        raise HTTPException(status_code=404, detail="KI-Profil nicht gefunden")
    row = EvalRun(
        project_id=data.project_id,
        profile_id=profile.id,
        profile_name=profile.name,
        model=profile.llm_model,
        started_by=user.id,
        results=[],
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return _run(row, full=True)


@router.get("/runs/{run_id}")
def get_run(run_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return _run(_visible_run(db, user, run_id), full=True)


@router.post("/runs/{run_id}/results")
def add_result(
    run_id: int, data: ResultIn, db: Session = Depends(get_db), user: User = Depends(require_admin)
):
    run = _visible_run(db, user, run_id)
    if run.status != "running":
        raise HTTPException(status_code=409, detail="Der Prüflauf ist abgeschlossen")
    question = _visible_question(db, user, data.question_id)
    if question.project_id != run.project_id:
        raise HTTPException(status_code=422, detail="Prüffrage gehört nicht zum Projekt des Laufs")
    answer = data.answer[:_MAX_ANSWER]
    sources = data.sources[:_MAX_SOURCES]
    items = [] if data.error else score(question.checks or {}, answer, sources)
    result = {
        "question_id": question.id,
        "label": question.label,
        "question": question.question,
        "answer": answer,
        "sources": sources,
        "items": [{"label": label, "ok": ok} for label, ok in items],
        "passed": bool(items) and all(ok for _, ok in items),
        "seconds": round(max(data.seconds, 0), 1),
        "tool_calls": max(data.tool_calls, 0),
        "error": data.error,
        "rating": None,
        "rating_note": None,
    }
    run.results = [item for item in run.results or [] if item.get("question_id") != question.id]
    run.results.append(result)
    flag_modified(run, "results")
    db.commit()
    return result


@router.post("/runs/{run_id}/finish")
def finish_run(run_id: int, db: Session = Depends(get_db), user: User = Depends(require_admin)):
    run = _visible_run(db, user, run_id)
    run.status = "finished"
    run.finished_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(run)
    return _run(run)


@router.patch("/runs/{run_id}/results/{question_id}")
def rate_result(
    run_id: int,
    question_id: int,
    data: RatingIn,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    run = _visible_run(db, user, run_id)
    for item in run.results or []:
        if item.get("question_id") == question_id:
            item["rating"] = data.rating
            item["rating_note"] = (data.note or "").strip() or None
            item["rated_by"] = user.username if data.rating else None
            flag_modified(run, "results")
            db.commit()
            return item
    raise HTTPException(status_code=404, detail="Keine Antwort zu dieser Frage im Lauf")


@router.delete("/runs/{run_id}")
def delete_run(run_id: int, db: Session = Depends(get_db), user: User = Depends(require_admin)):
    db.delete(_visible_run(db, user, run_id))
    db.commit()
    return {"message": "Prüflauf gelöscht"}
