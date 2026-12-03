"""Webansicht einer Wissensquelle: Eintrag im gemeinsamen Format und eingebettete Bilder/Anhänge.

GET /knowledge-sources/{id}/resolve?url=…[&line=…] — Eintrag eines Web-Systems, optional mit Fundstelle
GET /knowledge-sources/{id}/web-asset?token=…      — Bild oder Anhang dazu (signierter Verweis)
"""

from typing import Optional
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from api.connectors import source_http_verify
from codena_models.database import KnowledgeSource, User
from core.auth_dependency import get_current_user
from core.db_setup import get_db
from core.projects import assert_knowledge_source_visible
from services.web_documents.resolve import (
    ASSET_MAX_AGE_SECONDS,
    ASSET_MAX_BYTES,
    open_asset,
    read_asset_token,
    resolve_web_document,
)

router = APIRouter(prefix="/knowledge-sources", tags=["knowledge_sources"])
# Ohne Anmeldung eingebunden: Das abgeschottete iframe sendet kein Cookie, der signierte Verweis berechtigt.
web_asset_router = APIRouter(prefix="/knowledge-sources", tags=["knowledge_sources"])


@router.get("/{source_id}/resolve")
def resolve_knowledge_source_url(
    source_id: int,
    url: str,
    line: Optional[int] = None,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Ein Eintrag eines Web-Systems im gemeinsamen Format; ``url`` ist seine URL oder sein Index-Schlüssel.

    ``line`` (Indexzeile eines Zitats) liefert unter ``locator`` Überschrift und Text dieser Stelle."""
    db_source = db.query(KnowledgeSource).filter(KnowledgeSource.id == source_id).first()
    if not db_source:
        raise HTTPException(status_code=404, detail="Wissensquelle nicht gefunden")
    assert_knowledge_source_visible(db_source, user, db)
    return resolve_web_document(
        db, user, db_source, url, source_http_verify(db_source.spaces), line
    )


@web_asset_router.get("/{source_id}/web-asset")
def get_web_asset(source_id: int, token: str, db: Session = Depends(get_db)):
    """Bild oder Anhang einer Webansicht. Berechtigt ist, wer den signierten Verweis aus ``resolve`` hat."""
    url, download_name = read_asset_token(source_id, token)
    db_source = db.query(KnowledgeSource).filter(KnowledgeSource.id == source_id).first()
    if not db_source:
        raise HTTPException(status_code=404, detail="Wissensquelle nicht gefunden")
    client, response = open_asset(db_source, url, source_http_verify(db_source.spaces))
    media_type = response.headers.get("content-type", "application/octet-stream")
    if not download_name and not media_type.lower().startswith("image/"):
        response.close()
        client.close()
        raise HTTPException(status_code=415, detail="Nur Bilder werden eingebettet")

    def stream():
        sent = 0
        try:
            for chunk in response.iter_bytes():
                sent += len(chunk)
                if sent > ASSET_MAX_BYTES:
                    break
                yield chunk
        finally:
            response.close()
            client.close()

    headers = {
        "Cache-Control": f"private, max-age={ASSET_MAX_AGE_SECONDS}",
        "X-Content-Type-Options": "nosniff",
        # Fremde Dateien (etwa SVG) dürfen beim direkten Öffnen nichts ausführen.
        "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; sandbox",
    }
    if download_name:
        headers["Content-Disposition"] = f"attachment; filename*=UTF-8''{quote(download_name)}"
    return StreamingResponse(stream(), media_type=media_type, headers=headers)
