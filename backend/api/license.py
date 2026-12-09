"""Lizenzstatus und Einspielen einer Lizenzdatei.

GET /license/status ist öffentlich, damit Anmeldeseite und Sperrseite den Zustand zeigen können;
Einzelheiten und Upload nur für Administratoren. Erreichbar auch bei gesperrter Lizenz
(core/license_gate.py).
"""

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from codena_models.database import LicenseState, User
from codena_models.license_state import LICENSE_STATE_ID, install_license, load_status
from codena_models.licensing import MAX_LICENSE_BYTES, LicenseError
from core.db_setup import get_db
from core.license_gate import license_cache
from core.teams import require_admin

router = APIRouter(prefix="/license", tags=["license"])


class LicenseUpload(BaseModel):
    license: str


def _details(db: Session) -> dict:
    status = load_status(db, advance_clock=False)
    row = db.get(LicenseState, LICENSE_STATE_ID)
    lic = status.license
    return {
        **status.to_public(),
        "license_id": lic.license_id if lic else None,
        "issued_at": lic.issued_at.isoformat() if lic else None,
        "valid_from": lic.valid_from.isoformat() if lic else None,
        "grace_days": lic.grace_days if lic else None,
        "installed_at": row.installed_at.isoformat() if row and row.installed_at else None,
        "clock_witness": status.clock_witness.isoformat() if status.clock_witness else None,
    }


@router.get("/status")
def get_status():
    return license_cache.get().to_public()


@router.get("")
def get_license(db: Session = Depends(get_db), _: User = Depends(require_admin)):
    return _details(db)


@router.put("")
def put_license(
    body: LicenseUpload, db: Session = Depends(get_db), user: User = Depends(require_admin)
):
    if len(body.license.encode("utf-8")) > MAX_LICENSE_BYTES:
        raise HTTPException(status_code=413, detail="Lizenzdatei ist zu groß.")
    try:
        install_license(db, body.license, user.id)
    except LicenseError as exc:
        db.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    license_cache.invalidate()
    return _details(db)
