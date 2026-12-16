"""
backend/api/knowledge_sources.py
==================================
Verwaltung von Wissensquellen (Git, Confluence, Jira, WebDAV, FolderWatch, Upload).

Endpoint-Übersicht:
    POST   /knowledge-sources            — Quelle anlegen + Sync triggern
    GET    /knowledge-sources            — Alle Quellen auflisten
    DELETE /knowledge-sources/{id}       — Quelle + Chunks löschen
    POST   /knowledge-sources/{id}/sync  — Manuellen Re-Sync starten
    GET    /knowledge-sources/{id}/resolve?url=… — Eintrag eines Web-Systems im gemeinsamen Format
    GET    /knowledge-sources/{id}/web-asset?token=… — Bild oder Anhang dazu (signierter Verweis)
    GET    /knowledge-sources/{id}/content — Dateiinhalt (PDF/Word/Text) extrahieren
    GET    /knowledge-sources/{id}/raw    — Datei als Binary ausliefern
    POST   /knowledge-sources/upload      — Lokale Datei hochladen + parsen

Celery-Tasks:
    "process_knowledge_source" — Universeller Task für Git/Confluence/Jira/WebDAV
    "process_local_document"   — Für lokale Datei-Uploads

Render-Logik (/resolve):
    Der Endpoint lädt den Quell-Inhalt live von der jeweiligen API
    und gibt ihn als styled HTML zurück. Das erlaubt der UI, externe Seiten
    inline anzuzeigen ohne einen Browser-Tab zu öffnen.
"""

import logging
import os
import subprocess
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, HTMLResponse
from sqlalchemy import or_
from sqlalchemy.orm import Session

from api.schemas import (
    EmbeddingReindexRequest,
    FolderWatchCreate,
    KnowledgeSourceCreate,
    KnowledgeSourceUpdate,
    GitSourceCreate,
)
from api.serializers import serialize_source
from core.config import UPLOADS_DIR, REPOS_ROOT
import core.config as cfg
from core.config import celery_app
from core.db_setup import get_db
from services.source_tree import scan_summary
from codena_models.local_git import (
    git_remote_arg,
    guess_default_branch,
    is_local_git_url,
    is_remote_git_url,
    local_git_path,
    local_git_url,
    local_repository_kind,
)
from codena_models.database import (
    DocumentChunk,
    EntityDocLink,
    JobCenterDismissal,
    KnowledgeSource,
    Project,
    SourceScanFile,
    Team,
    User,
)
from core.auth_dependency import get_current_user
from core.teams import (
    get_visible_team_ids,
    assert_team_visible,
    is_admin,
    require_admin,
    DEFAULT_TEAM_NAME,
)
from core.projects import (
    assert_knowledge_source_visible,
    assert_project_visible,
    get_visible_project_ids,
)
from core.tracing import get_trace_id
from services import document_filters
from services.job_control import send_tracked_task
from services.raw_media import raw_inline_headers, raw_media_type
from services.source_file_text import indexed_text, read_source_text
from services.web_documents import is_web_source

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/knowledge-sources", tags=["knowledge_sources"])


MAX_KNOWLEDGE_SOURCES_PER_REPO = 2

# Erlaubte Auto-Sync-Intervalle (Minuten), passend zu den UI-Optionen
# 1h / 6h / 24h / manuell. 0 = nur manuell (kein automatischer Sync).
ALLOWED_SYNC_INTERVALS = {0, 60, 360, 1440}
# Default für neu angelegte Quellen: nur manuell. Auto-Sync gegen externe
# CDEs/Wikis ohne explizites Opt-in würde sonst unbemerkt wiederkehrend
# Requests gegen Kunden-APIs auslösen (Rate-Limits, Kosten) und Re-Index-Läufe
# anstoßen, bevor der Nutzer das erste Ergebnis überhaupt gesehen hat.
DEFAULT_SYNC_INTERVAL = 0

# Harte Zeichengrenze pro Notiz — die Notiz landet bei jeder Chat-Anfrage
# ungekürzt im System-Prompt (siehe services/source_context.py), muss also
# bewusst kurz/kuratiert bleiben statt zum Ablageort für ganze Glossare zu
# werden (dafür sind reguläre Wissensquellen mit RAG-Retrieval da).
SOURCE_CONTEXT_NOTE_MAX_CHARS = 2000


def _validate_sync_interval(value: Optional[int]) -> int:
    """Gibt ein gültiges Intervall zurück; None → Default. Wirft 400 bei ungültigem Wert."""
    if value is None:
        return DEFAULT_SYNC_INTERVAL
    if value not in ALLOWED_SYNC_INTERVALS:
        raise HTTPException(
            status_code=400,
            detail=f"Ungültiges Sync-Intervall {value}. Erlaubt: {sorted(ALLOWED_SYNC_INTERVALS)} (0 = nur manuell).",
        )
    return value


def _validate_context_note(value: Optional[str]) -> Optional[str]:
    """Trimmt die Notiz; eine leere Notiz wird als NULL gespeichert. Wirft 400 bei Überlänge."""
    if value is None:
        return None
    stripped = value.strip()
    if not stripped:
        return None
    if len(stripped) > SOURCE_CONTEXT_NOTE_MAX_CHARS:
        raise HTTPException(
            status_code=400,
            detail=f"Kontext-Notiz zu lang ({len(stripped)} Zeichen, erlaubt: {SOURCE_CONTEXT_NOTE_MAX_CHARS}).",
        )
    return stripped


def _validate_embedding_model(value: Optional[str]) -> Optional[str]:
    """Normalize an optional profile model and reject an unusable value early."""
    if value is None:
        return None
    model = value.strip()
    if not model or model == "disabled":
        raise HTTPException(
            status_code=400, detail="Embedding-Modell darf nicht leer oder deaktiviert sein"
        )
    if len(model) > 255:
        raise HTTPException(status_code=400, detail="Embedding-Modellname ist zu lang")
    return model


def _source_embedding_model(
    db: Session, project_id: Optional[int], requested: Optional[str]
) -> Optional[str]:
    """Modell einer neuen Quelle: ausdrücklich gewählt, sonst das des Projekts, sonst das des aktiven Profils.

    Ohne den Projektrückfall bekäme eine neue Quelle in einem bestehenden Projekt nach einem Profilwechsel das neue
    Modell; das Projekt läge dann in zwei Vektorräumen, und die Suche fände nur einen davon.
    """
    model = _validate_embedding_model(requested)
    if model:
        return model
    from services.ai_settings import get_active_embedding_profile
    from services.answer_context import _embedding_profile_for_project

    try:
        if project_id is not None:
            return _embedding_profile_for_project(db, project_id).model
        return get_active_embedding_profile(db).model
    except LookupError:
        # Noch kein Embedding-Profil: Der Sync meldet das verständlich (parser/ollama_client.py).
        return None


def _check_knowledge_source_cap(project_id: Optional[int], db: Session):
    pass


def _resolve_team_id(
    project_id: Optional[int], db: Session, user: User, client_team_id: Optional[int] = None
) -> int:
    if project_id is not None:
        proj = db.query(Project).filter(Project.id == project_id).first()
        if not proj:
            raise HTTPException(status_code=404, detail="Projekt nicht gefunden")
        assert_team_visible(proj.team_id, user, db, "Projekt nicht gefunden")
        assert_project_visible(project_id, user, db)
        return proj.team_id

    team_ids = get_visible_team_ids(user, db)
    if client_team_id is not None:
        if team_ids is not None and client_team_id not in team_ids:
            raise HTTPException(status_code=403, detail="Kein Zugriff auf dieses Team")
        return client_team_id
    else:
        if is_admin(user):
            default_team = db.query(Team.id).filter(Team.name == DEFAULT_TEAM_NAME).scalar()
            if default_team:
                return default_team
            raise HTTPException(status_code=403, detail="Standard-Team nicht gefunden")
        else:
            if team_ids and len(team_ids) == 1:
                return team_ids[0]
            else:
                raise HTTPException(status_code=403, detail="Team-Auswahl erforderlich")


@router.post("")
def create_knowledge_source(
    source: KnowledgeSourceCreate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    from api.source_create import create_web_source

    return create_web_source(source, db, user)


@router.get("")
def get_knowledge_sources(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    team_ids = get_visible_team_ids(user, db)
    project_ids = get_visible_project_ids(user, db)
    q = db.query(KnowledgeSource)
    if team_ids is not None:
        q = q.filter(KnowledgeSource.team_id.in_(team_ids))
    if project_ids is not None:
        q = q.filter(
            or_(KnowledgeSource.project_id.in_(project_ids), KnowledgeSource.project_id.is_(None))
        )
    return [serialize_source(s) for s in q.all()]


@router.delete("/{source_id}")
def delete_knowledge_source(
    source_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)
):
    db_source = db.query(KnowledgeSource).filter(KnowledgeSource.id == source_id).first()
    if not db_source:
        raise HTTPException(status_code=404, detail="Wissensquelle nicht gefunden")
    assert_knowledge_source_visible(db_source, user, db)

    db.query(DocumentChunk).filter(DocumentChunk.source_id == source_id).delete()

    if db_source.type == "Local" and isinstance(db_source.spaces, dict):
        file_path = db_source.spaces.get("path")
        if file_path:
            full_path = os.path.join(UPLOADS_DIR, file_path)
            if os.path.exists(full_path):
                try:
                    os.remove(full_path)
                except Exception as e:
                    logger.error(f"Fehler beim Löschen von {full_path}: {e}")

    project_id = db_source.project_id
    db.delete(db_source)
    db.commit()
    # Die Dateikanten zur Quelle sind per Fremdschlüssel weg; Grad und Grundgerüst der übrigen
    # berechnet der Parser neu, außerhalb des Requests.
    try:
        celery_app.send_task("rebuild_code_file_edges", args=[project_id])
    except Exception:
        logger.exception("Neuberechnung der Dateikanten nach Löschen von Quelle %s", source_id)
    return {"message": "Wissensquelle erfolgreich gelöscht"}


@router.post("/{source_id}/sync")
def sync_knowledge_source(
    source_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)
):
    db_source = db.query(KnowledgeSource).filter(KnowledgeSource.id == source_id).first()
    if not db_source:
        raise HTTPException(status_code=404, detail="Wissensquelle nicht gefunden")
    assert_knowledge_source_visible(db_source, user, db)

    if db_source.type and db_source.type.lower() in (
        "confluence",
        "jira",
        "gitlabissues",
        "asana",
        "folderwatch",
        "webdav",
        "git",
    ):
        send_tracked_task(
            db, db_source, "process_knowledge_source", [db_source.id], {"trace_id": get_trace_id()}
        )
    else:
        raise HTTPException(
            status_code=400, detail="Synchronisierung wird für diesen Quelltyp nicht unterstützt"
        )

    return {"message": "Synchronisierung der Wissensquelle gestartet", "source_id": source_id}


@router.post("/{source_id}/reindex")
def reindex_knowledge_source(
    source_id: int,
    body: EmbeddingReindexRequest | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(require_admin),
):
    """Queue an admin-only full reindex without recreating the source.

    The old vectors are removed as one explicit operation and the source is
    reprocessed with the selected model. This makes a model switch visible in
    progress/status instead of silently mixing vector spaces.
    """
    db_source = db.query(KnowledgeSource).filter(KnowledgeSource.id == source_id).first()
    if not db_source:
        raise HTTPException(status_code=404, detail="Wissensquelle nicht gefunden")
    if db_source.sync_status in {"pending", "syncing"}:
        raise HTTPException(
            status_code=409, detail="Für diese Wissensquelle läuft bereits eine Analyse"
        )

    local_file_path = None
    if (db_source.type or "").lower() == "local":
        file_name = (
            (db_source.spaces or {}).get("path") if isinstance(db_source.spaces, dict) else None
        )
        if not file_name:
            raise HTTPException(status_code=400, detail="Lokale Datei ist nicht mehr verfügbar")
        local_file_path = os.path.join(UPLOADS_DIR, file_name)

    requested_model = _validate_embedding_model(body.embedding_model if body else None)
    db_source.embedding_model = (
        requested_model or db_source.embedding_model or cfg.OLLAMA_EMBED_MODEL
    )
    # The direct source-level reset cannot fingerprint individual replacement
    # chunks. Approved entity links therefore need an explicit human review
    # after the model switch instead of silently retaining a dead chunk_id.
    affected_links = (
        db.query(EntityDocLink)
        .join(DocumentChunk, EntityDocLink.chunk_id == DocumentChunk.id)
        .filter(DocumentChunk.source_id == source_id, EntityDocLink.status == "approved")
        .all()
    )
    for link in affected_links:
        link.status = "pending"
        link.score = None
        link.reviewed_at = None
        note = "[Embedding-Modell/Reindex geändert – erneute Prüfung nötig] "
        if not (link.context or "").startswith(note):
            link.context = note + (link.context or "")
    db.query(DocumentChunk).filter(DocumentChunk.source_id == source_id).delete(
        synchronize_session=False
    )
    db_source.last_synced_at = None
    db_source.sync_status = "pending"
    db_source.progress = 0
    db_source.parsed_files = 0
    db_source.total_files = 0
    db_source.progress_message = "Vollständige Neu-Analyse in Warteschlange…"
    db_source.last_error = None
    db_source.sync_log = ""
    db.query(JobCenterDismissal).filter(
        JobCenterDismissal.kind == "source",
        JobCenterDismissal.job_id == db_source.id,
    ).delete(synchronize_session=False)
    db.commit()
    if local_file_path:
        task_name = "process_local_document"
        task_args = [db_source.id, local_file_path]
        task_kwargs = {"trace_id": get_trace_id()}
    else:
        task_name = "process_knowledge_source"
        task_args = [db_source.id]
        task_kwargs = {"force_reindex": True, "trace_id": get_trace_id()}
    send_tracked_task(db, db_source, task_name, task_args, task_kwargs)
    return {"message": "Vollständige Neu-Analyse gestartet", "source_id": source_id}


@router.patch("/{source_id}")
def update_knowledge_source(
    source_id: int,
    update: KnowledgeSourceUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Aktualisiert Auto-Sync-Intervall und/oder Kontext-Notiz einer Wissensquelle.

    Nur Felder aktualisieren, die der Client tatsächlich mitgeschickt hat
    (exclude_unset) — sonst würde z.B. ein reines Notiz-Update das nicht
    mitgesendete sync_interval_minutes über _validate_sync_interval(None)
    unbeabsichtigt auf den Default (nur manuell) zurücksetzen.
    """
    db_source = db.query(KnowledgeSource).filter(KnowledgeSource.id == source_id).first()
    if not db_source:
        raise HTTPException(status_code=404, detail="Wissensquelle nicht gefunden")
    assert_knowledge_source_visible(db_source, user, db)

    fields = update.model_dump(exclude_unset=True)
    if "sync_interval_minutes" in fields:
        db_source.sync_interval_minutes = _validate_sync_interval(fields["sync_interval_minutes"])
    if "context_note" in fields:
        db_source.context_note = _validate_context_note(fields["context_note"])
    if "embedding_model" in fields:
        requested_model = _validate_embedding_model(fields["embedding_model"])
        current_model = db_source.embedding_model or cfg.OLLAMA_EMBED_MODEL
        if requested_model != current_model:
            has_vectors = (
                db.query(DocumentChunk.id)
                .filter(
                    DocumentChunk.source_id == source_id,
                    DocumentChunk.embedding.isnot(None),
                )
                .first()
            )
            if has_vectors:
                raise HTTPException(
                    status_code=409,
                    detail="Embedding-Modell geändert. Bitte anschließend einen expliziten Reindex starten.",
                )
            db_source.embedding_model = requested_model
    db.commit()
    db.refresh(db_source)
    return serialize_source(db_source)


@router.get("/{source_id}/filter-values/{name}")
def get_document_filter_values(
    source_id: int,
    name: str,
    q: str = "",
    limit: int = document_filters.MAX_LISTED_VALUES,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Werte eines Chat-Filters der Quelle (z. B. Bearbeiter), häufigste zuerst; ``q`` sucht darin."""
    db_source = db.query(KnowledgeSource).filter(KnowledgeSource.id == source_id).first()
    if not db_source:
        raise HTTPException(status_code=404, detail="Wissensquelle nicht gefunden")
    assert_knowledge_source_visible(db_source, user, db)
    values = document_filters.filter_values(db, db_source, name, q, limit)
    if values is None:
        raise HTTPException(status_code=404, detail="Filter für diese Quelle unbekannt")
    return {"name": name, "values": values}


@router.get("/{source_id}/files")
def get_knowledge_source_files(
    source_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)
):
    """Gibt eine Liste aller eindeutigen Dateipfade der Wissensquelle zurück."""
    db_source = db.query(KnowledgeSource).filter(KnowledgeSource.id == source_id).first()
    if not db_source:
        raise HTTPException(status_code=404, detail="Wissensquelle nicht gefunden")
    assert_knowledge_source_visible(db_source, user, db)

    chunks = (
        db.query(DocumentChunk.file_path)
        .filter(DocumentChunk.source_id == source_id)
        .distinct()
        .all()
    )
    # Eine Datei kann mehrere Chunks unter "<Dateipfad>#<suffix>" ablegen. Für den
    # Datei-Browser interessiert nur die zugrunde liegende Datei, nicht die einzelnen
    # Chunks — sonst erscheint eine Datei als Dutzende nicht öffenbare Einträge.
    files = {c[0].split("#", 1)[0] for c in chunks if c[0]}

    # O-120: eine Datei, die der GitConnector übersprungen hat (Binärformat,
    # Größenlimit, kein UTF-8), hat NIE einen DocumentChunk — ohne diesen
    # zweiten Blick auf SourceScanFile fehlt sie im Baum komplett, ununterscheidbar
    # von einer Datei, die nie synchronisiert wurde. scan_rows liefert außerdem
    # gleich den Status für jede nicht uneingeschränkt analysierte Datei mit.
    scan_rows = (
        db.query(
            SourceScanFile.file_path,
            SourceScanFile.parse_status,
            SourceScanFile.parse_error,
            SourceScanFile.language,
            SourceScanFile.encoding,
        )
        .filter(SourceScanFile.source_id == source_id)
        .all()
    )
    file_status: dict[str, dict] = {}
    for path, status, error, language, encoding in scan_rows:
        files.add(path)
        if status and status != "complete":
            details = {"status": status, "reasons": error.split("; ") if error else []}
            if language:
                details["language"] = language
            if encoding:
                details["encoding"] = encoding
            file_status[path] = details

    return {
        "files": sorted(files),
        "file_status": file_status,
        "scan_summary": scan_summary(db, source_id),
    }


def _within(root: str, path: str) -> str:
    """Pfad unterhalb von ``root``; ``..`` und Symlinks aus der Wurzel heraus enden als „nicht gefunden“."""
    base = os.path.realpath(root)
    resolved = os.path.realpath(os.path.join(base, path))
    if resolved != base and not resolved.startswith(base.rstrip(os.sep) + os.sep):
        raise HTTPException(status_code=404, detail="Datei existiert nicht auf dem Server")
    return resolved


def _source_file_path(db_source: KnowledgeSource, path: Optional[str]) -> str:
    """Datei einer Quelle auf dem Server. Ein übergebener Pfad bleibt in der Wurzel seiner Quelle.

    Früher galt er bei Quellen ohne hinterlegten Pfad als beliebiger Serverpfad: Wer eine Web-Quelle sehen
    durfte, konnte so jede lesbare Datei des Containers abrufen.
    """
    kind = (db_source.type or "").lower()
    spaces = db_source.spaces if isinstance(db_source.spaces, dict) else {}
    if kind == "git" and path:
        # AP-3: Git-Quellen liegen als Worktree unter wt/ks_<id> (Bare-Mirror + Worktree, parser/git_utils.py).
        return _within(os.path.join(REPOS_ROOT, "wt", f"ks_{db_source.id}"), path)
    if spaces.get("path"):
        # "local"-Quelle: Die Datei liegt unter dem hinterlegten Pfad, unabhängig vom angeklickten
        # Dateibaum-Eintrag (dessen Name für lokale Quellen nur der Anzeigename ist).
        return os.path.join(UPLOADS_DIR, spaces["path"])
    if kind == "folderwatch" and path:
        return _within(WATCHED_ROOT, "/" + path if path.startswith("watched/") else path)
    if is_web_source(db_source.type):
        raise HTTPException(
            status_code=400, detail="Einträge dieser Quelle öffnen sich in der Webansicht"
        )
    raise HTTPException(status_code=404, detail="Datei-Pfad nicht in Metadaten gefunden")


@router.get("/{source_id}/content")
def get_knowledge_source_content(
    source_id: int,
    path: Optional[str] = None,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Liest den Inhalt einer Datei und gibt ihn als Text/HTML/SVG zurück.

    `path` wählt eine einzelne Datei innerhalb einer Mehrdatei-Quelle (Git,
    FolderWatch, WebDAV) aus; ohne `path` wird die in den Metadaten hinterlegte
    Einzeldatei einer "local"-Quelle verwendet.
    """
    db_source = db.query(KnowledgeSource).filter(KnowledgeSource.id == source_id).first()
    if not db_source:
        raise HTTPException(status_code=404, detail="Wissensquelle nicht gefunden")
    assert_knowledge_source_visible(db_source, user, db)

    file_path = _source_file_path(db_source, path)

    if not os.path.exists(file_path):
        raise HTTPException(status_code=404, detail="Datei existiert nicht auf dem Server")

    ext = os.path.splitext(file_path)[1].lower()
    kind = (db_source.type or "").lower()
    try:
        if ext == ".pdf":
            try:
                from pypdf import PdfReader

                reader = PdfReader(file_path)
                content = "\n".join(p.extract_text() or "" for p in reader.pages)
                return {"content": content, "format": "text"}
            except Exception as e:
                # Fallback to plain text if the PDF is actually a text/mock file
                try:
                    with open(file_path, "r", errors="ignore") as f:
                        content = f.read()
                        if content.strip().startswith("##") or len(content) < 5000:
                            return {"content": content, "format": "text"}
                except Exception:
                    pass
                raise HTTPException(
                    status_code=500, detail=f"Fehler beim Lesen der PDF-Datei: {str(e)}"
                )

        if ext == ".docx" or (ext == ".doc" and _is_zip(file_path)):
            document = _docx_content(file_path)
            if document is not None:
                return document

        if kind != "git" and (ext in _INDEXED_TEXT_EXTENSIONS or ext == ".docx"):
            return _indexed_content(db, db_source, path)

        content = read_source_text(db, db_source, path, file_path)
        fmt = "markdown" if ext == ".md" else "text"
        return {"content": content, "format": fmt}

    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Fehler beim Lesen der Datei: {str(e)}")


# Formate, die nur der Parser liest (Word 97 und älter, RTF, Office/OpenDocument, HTML- und CSV-Dokumente): Gezeigt
# wird der beim Import extrahierte Text. In Git-Quellen sind .html/.csv/.rtf Quelltext und bleiben roh.
_INDEXED_TEXT_EXTENSIONS = {
    ".doc",
    ".rtf",
    ".xlsx",
    ".pptx",
    ".odt",
    ".ods",
    ".odp",
    ".html",
    ".htm",
    ".csv",
}


def _is_zip(file_path: str) -> bool:
    """Am Dateikopf, wie der Parser: Word ab 2007 bettet in .doc ein gezipptes Design ein, das ``is_zipfile`` täuscht."""
    with open(file_path, "rb") as f:
        return f.read(4) == b"PK\x03\x04"


def _docx_content(file_path: str) -> Optional[dict]:
    try:
        import mammoth

        with open(file_path, "rb") as f:
            result = mammoth.convert_to_html(f)
        return {"content": result.value, "format": "html"}
    except Exception as e:
        logger.warning(f"Mammoth HTML-Konvertierung fehlgeschlagen, Fallback auf Textmodus: {e}")
    try:
        import docx

        doc = docx.Document(file_path)
    except Exception as e:
        logger.warning(f"python-docx kann die Datei nicht lesen, Rückfall auf den Index: {e}")
        return None
    parts = [p.text for p in doc.paragraphs]
    for table in doc.tables:
        for row in table.rows:
            parts.append(" | ".join(c.text for c in row.cells))
    return {"content": "\n".join(parts), "format": "text"}


def _indexed_content(db: Session, db_source: KnowledgeSource, path: Optional[str]) -> dict:
    spaces = db_source.spaces if isinstance(db_source.spaces, dict) else {}
    if spaces.get("path") or not path:
        # Hochgeladene Einzeldatei: Der Parser legt ihre Chunks unter dem Quellennamen ab (tasks/document.py).
        keys = [db_source.name]
    else:
        keys = [path, "/" + path.lstrip("/")]
    content = indexed_text(db, db_source, keys)
    if content is None:
        raise HTTPException(
            status_code=404,
            detail="Für diese Datei liegt kein indexierter Text vor. Sie wird angezeigt, "
            "sobald der Import sie gelesen hat; das Synchronisationsprotokoll nennt den Grund, falls er scheiterte.",
        )
    return {"content": content, "format": "text", "origin": "index"}


@router.get("/{source_id}/raw")
def get_knowledge_source_raw(
    source_id: int,
    path: Optional[str] = None,
    download: bool = False,
    theme: Optional[str] = None,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Liefert eine Datei als Binary-Stream (für PDF-Viewer o.ä.)."""
    db_source = db.query(KnowledgeSource).filter(KnowledgeSource.id == source_id).first()
    if not db_source:
        raise HTTPException(status_code=404, detail="Wissensquelle nicht gefunden")
    assert_knowledge_source_visible(db_source, user, db)

    file_path = _source_file_path(db_source, path)

    if not os.path.exists(file_path):
        raise HTTPException(status_code=404, detail="Datei existiert nicht auf dem Server")

    ext = os.path.splitext(file_path)[1].lower()
    media_type = raw_media_type(ext)

    if ext == ".pdf" and not download:
        try:
            with open(file_path, "rb") as f:
                header = f.read(4)
            if header != b"%PDF":
                # Mock PDF detected. Convert and serve as styled HTML.
                with open(file_path, "r", errors="ignore") as f:
                    content = f.read()
                import markdown

                html_body = markdown.markdown(content, extensions=["tables", "fenced_code"])

                is_light = theme == "light"
                bg_color = "#ffffff" if is_light else "#09090b"
                text_color = "#18181b" if is_light else "#d4d4d8"
                heading_color = "#09090b" if is_light else "#f4f4f5"
                border_color = "#e4e4e7" if is_light else "#27272a"
                th_bg = "#f4f4f5" if is_light else "#18181b"
                th_color = "#71717a" if is_light else "#a1a1aa"
                td_border = "#f4f4f5" if is_light else "#18181b"
                row_hover = "rgba(244, 244, 245, 0.5)" if is_light else "rgba(39, 39, 42, 0.2)"
                code_bg = "#f4f4f5" if is_light else "#18181b"
                code_color = "#e11d48" if is_light else "#f43f5e"
                scrollbar_thumb = (
                    "rgba(161, 161, 170, 0.4)" if is_light else "rgba(82, 82, 91, 0.5)"
                )
                scrollbar_thumb_hover = (
                    "rgba(113, 113, 122, 0.65)" if is_light else "rgba(113, 113, 122, 0.75)"
                )

                html_content = f"""
                <!DOCTYPE html>
                <html>
                <head>
                    <meta charset="utf-8">
                    <title>{os.path.basename(file_path)}</title>
                    <style>
                        body {{
                            font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
                            background-color: {bg_color};
                            color: {text_color};
                            padding: 2.5rem;
                            line-height: 1.6;
                            margin: 0;
                        }}
                        h1, h2, h3, h4 {{
                            color: {heading_color};
                            font-weight: 600;
                            margin-top: 1.5rem;
                            margin-bottom: 0.75rem;
                        }}
                        h1 {{
                            font-size: 1.75rem;
                            border-bottom: 1px solid {border_color};
                            padding-bottom: 0.5rem;
                            margin-top: 0;
                        }}
                        h2 {{ font-size: 1.4rem; }}
                        h3 {{ font-size: 1.15rem; }}
                        table {{
                            width: 100%;
                            border-collapse: collapse;
                            margin: 1.5rem 0;
                            font-size: 0.875rem;
                        }}
                        th {{
                            background-color: {th_bg};
                            color: {th_color};
                            font-weight: 500;
                            text-align: left;
                            padding: 0.75rem 1rem;
                            border-bottom: 2px solid {border_color};
                        }}
                        td {{
                            padding: 0.75rem 1rem;
                            border-bottom: 1px solid {td_border};
                        }}
                        tr:hover td {{
                            background-color: {row_hover};
                        }}
                        code {{
                            font-family: monospace;
                            background-color: {code_bg};
                            padding: 0.2rem 0.4rem;
                            border-radius: 0.25rem;
                            color: {code_color};
                        }}
                        p {{
                            margin-bottom: 1.25rem;
                        }}
                        ul, ol {{
                            padding-left: 1.5rem;
                            margin-bottom: 1.25rem;
                        }}
                        li {{
                            margin-bottom: 0.5rem;
                        }}
                        html {{
                            scrollbar-width: thin;
                            scrollbar-color: {scrollbar_thumb} transparent;
                        }}
                        ::-webkit-scrollbar {{
                            width: 10px;
                            height: 10px;
                        }}
                        ::-webkit-scrollbar-track {{
                            background: transparent;
                        }}
                        ::-webkit-scrollbar-thumb {{
                            background-color: {scrollbar_thumb};
                            border-radius: 9999px;
                            border: 2px solid transparent;
                            background-clip: padding-box;
                        }}
                        ::-webkit-scrollbar-thumb:hover {{
                            background-color: {scrollbar_thumb_hover};
                        }}
                        ::-webkit-scrollbar-corner {{
                            background: transparent;
                        }}
                    </style>
                </head>
                <body>
                    {html_body}
                </body>
                </html>
                """
                return HTMLResponse(content=html_content)
        except Exception as e:
            print("Failed to convert mock PDF to HTML:", e)

    if download:
        filename_to_use = os.path.basename(file_path) if path else db_source.name
        return FileResponse(file_path, media_type=media_type, filename=filename_to_use)
    return FileResponse(file_path, media_type=media_type, headers=raw_inline_headers(ext))


# Wurzel, unterhalb der Ordnerquellen liegen dürfen (Mount WATCHED_FOLDER, siehe docker-compose.yml).
WATCHED_ROOT = os.getenv("WATCHED_ROOT", "/watched")


def _resolve_watched_path(path: str | None) -> str:
    """Normalisiert einen Pfad und stellt sicher, dass er unterhalb von WATCHED_ROOT liegt.

    Ohne diese Prüfung könnte jeder angemeldete Nutzer beliebige Verzeichnisse des Containers
    (Quellcode, andere Repositories, Konfiguration) als "Ordner" einbinden und einlesen lassen.
    Symlinks werden aufgelöst, damit ein Link aus dem Mount heraus nicht durchrutscht.
    """
    root = os.path.realpath(WATCHED_ROOT)
    resolved = os.path.realpath(path or root)
    if resolved != root and not resolved.startswith(root.rstrip(os.sep) + os.sep):
        raise HTTPException(
            status_code=400,
            detail=f"Der Ordner muss unterhalb von {WATCHED_ROOT} liegen (Mount WATCHED_FOLDER).",
        )
    return resolved


@router.get("/folders")
def list_watched_folders(
    path: str | None = None, git: bool = False, user: User = Depends(get_current_user)
):
    """Unterordner eines Verzeichnisses unterhalb von WATCHED_ROOT für die Ordnerauswahl im Dialog.

    Mit ``git`` trägt jeder Eintrag die Art des Repositorys (``git``: repository/bare/bundle oder None), und
    ``.bundle``-Dateien erscheinen mit: Der Git-Dialog wählt ein Repository aus, statt hineinzuwechseln."""
    current = _resolve_watched_path(path)
    if not os.path.isdir(current):
        raise HTTPException(status_code=404, detail="Ordner nicht gefunden.")
    root = os.path.realpath(WATCHED_ROOT)
    try:
        entries = sorted(os.scandir(current), key=lambda entry: entry.name.lower())
    except OSError as exc:
        raise HTTPException(
            status_code=403, detail=f"Ordner nicht lesbar: {exc.strerror or exc}"
        ) from exc
    folders = []
    for entry in entries:
        if entry.name.startswith("."):
            continue
        entry_path = os.path.join(current, entry.name)
        if entry.is_dir(follow_symlinks=False):
            item = {"name": entry.name, "path": entry_path}
            if git:
                item["git"] = local_repository_kind(entry_path)
            folders.append(item)
        elif (
            git and entry.is_file(follow_symlinks=False) and entry.name.lower().endswith(".bundle")
        ):
            folders.append({"name": entry.name, "path": entry_path, "git": "bundle"})
    parent = None if current == root else os.path.dirname(current)
    return {"root": root, "path": current, "parent": parent, "folders": folders}


@router.post("/folder")
def create_folder_watch_source(
    source: FolderWatchCreate, db: Session = Depends(get_db), user: User = Depends(get_current_user)
):
    """Registriert einen Ordner als Wissensquelle und startet den ersten Scan."""
    team_id = _resolve_team_id(source.project_id, db, user, source.team_id)
    _check_knowledge_source_cap(source.project_id, db)
    db_source = KnowledgeSource(
        name=source.name,
        type="FolderWatch",
        url=_resolve_watched_path(source.folder_path),
        project_id=source.project_id,
        sync_interval_minutes=_validate_sync_interval(source.sync_interval_minutes),
        embedding_model=_source_embedding_model(db, source.project_id, source.embedding_model),
        team_id=team_id,
    )
    db.add(db_source)
    db.commit()
    db.refresh(db_source)
    send_tracked_task(
        db, db_source, "process_knowledge_source", [db_source.id], {"trace_id": get_trace_id()}
    )
    return serialize_source(db_source)


def _local_repository(path: str | None) -> tuple[str, str]:
    """(aufgelöster Pfad, Art) eines kopierten Repositorys unterhalb von WATCHED_ROOT, sonst 400."""
    resolved = _resolve_watched_path(path)
    kind = local_repository_kind(resolved)
    if resolved == os.path.realpath(WATCHED_ROOT) or kind is None:
        raise HTTPException(
            status_code=400,
            detail="Dort liegt kein Git-Repository: erwartet wird ein Klon (mit .git), ein Bare-/Mirror-Repository "
            "oder eine .bundle-Datei.",
        )
    return resolved, kind


def _validated_git_url(url: str) -> str:
    """Entfernte Adresse unverändert; ``file://`` nur unterhalb des überwachten Ordners (O-411).

    Ohne diese Prüfung könnte eine Quelle mit ``file:///repos/bare/…`` den Git-Spiegel eines anderen Teams einlesen.
    """
    url = (url or "").strip()
    if is_local_git_url(url):
        resolved, _kind = _local_repository(local_git_path(url))
        return local_git_url(resolved)
    if not is_remote_git_url(url):
        raise HTTPException(
            status_code=400,
            detail="Ungültige Git-Adresse: erlaubt sind https://, http://, ssh://, git@host:pfad oder ein Pfad "
            f"unterhalb von {WATCHED_ROOT}.",
        )
    return url


def _git_lines(args: list[str]) -> list[str]:
    result = subprocess.run(["git", *args], capture_output=True, text=True, timeout=60)
    if result.returncode != 0:
        raise HTTPException(
            status_code=400,
            detail=f"Git kann das Repository nicht lesen: {result.stderr.strip()[:300]}",
        )
    return result.stdout.splitlines()


@router.get("/local-git")
def inspect_local_git(path: str, user: User = Depends(get_current_user)):
    """Prüft ein auf den Server kopiertes Repository und nennt seine Branches (Standard-Branch zuerst)."""
    resolved, kind = _local_repository(path)
    url = local_git_url(resolved)
    remote = git_remote_arg(url)
    heads: list[str] = []
    head_ref = head_sha = None
    shas: dict[str, str] = {}
    for line in _git_lines(["ls-remote", "--symref", remote]):
        sha, _, ref = line.partition("\t")
        if sha.startswith("ref: refs/heads/") and ref == "HEAD":
            head_ref = sha[len("ref: refs/heads/") :]
        elif ref == "HEAD":
            head_sha = sha
        else:
            for prefix in ("refs/heads/", "refs/remotes/origin/"):
                name = ref[len(prefix) :] if ref.startswith(prefix) else None
                if name and name != "HEAD" and name not in heads:
                    heads.append(name)
                    shas[name] = sha
    default = head_ref or guess_default_branch(head_sha, shas)
    if default in heads:
        heads.remove(default)
        heads.insert(0, default)
    return {"url": url, "kind": kind, "branches": heads, "default_branch": default}


@router.post("/git")
def create_git_source(
    source: GitSourceCreate, db: Session = Depends(get_db), user: User = Depends(get_current_user)
):
    """Registriert ein Git-Repository als Wissensquelle und startet den ersten Scan."""
    source.url = _validated_git_url(source.url)
    if is_local_git_url(source.url):
        source.username = source.token = None
    team_id = _resolve_team_id(source.project_id, db, user, source.team_id)
    _check_knowledge_source_cap(source.project_id, db)
    db_source = KnowledgeSource(
        name=source.name,
        type="Git",
        url=source.url,
        username=source.username,
        token=source.token,
        project_id=source.project_id,
        # F-019: branch ist eine eigene Spalte (nicht mehr in spaces versteckt),
        # damit zwei Quellen auf dasselbe Repo mit verschiedenen Branches über
        # UNIQUE(project_id, url, branch) unterscheidbar bleiben. repo_fingerprint
        # setzt der Git-Konnektor beim ersten Sync (parser/connectors/git.py).
        branch=source.branch,
        spaces={"sparse_paths": source.sparse_paths},
        sync_interval_minutes=_validate_sync_interval(source.sync_interval_minutes),
        embedding_model=_source_embedding_model(db, source.project_id, source.embedding_model),
        team_id=team_id,
    )
    db.add(db_source)
    db.commit()
    db.refresh(db_source)
    send_tracked_task(
        db, db_source, "process_knowledge_source", [db_source.id], {"trace_id": get_trace_id()}
    )
    return serialize_source(db_source)


# Muss mit der `accept`-Liste in frontend/components/settings/tabs/SourcesSetupTab.tsx
# synchron bleiben — die UI begrenzt nur die Auswahl, hier wird sie durchgesetzt.
# O-044: an die vom Folder-/WebDAV-Connector unterstützten Formate angeglichen
# (parser/connectors/folder.py::SUPPORTED_EXTENSIONS) -- vorher konnte ein
# Kunde .docx nur über den Ordner-Watch-Connector einbinden, obwohl der lokale
# Upload-Pfad (parser/tasks/document.py) .docx längst extrahieren konnte.
# Obergrenze je hochgeladener Datei; je Betrieb über UPLOAD_MAX_MB einstellbar.
UPLOAD_MAX_BYTES = int(os.getenv("UPLOAD_MAX_MB", "100")) * 1024 * 1024

_ALLOWED_UPLOAD_EXTENSIONS = {
    ".pdf",
    ".md",
    ".txt",
    ".docx",
    ".doc",
    ".xlsx",
    ".pptx",
    ".odt",
    ".ods",
    ".odp",
    ".html",
    ".htm",
    ".csv",
    ".rtf",
}


@router.post("/upload")
async def upload_local_document(
    file: UploadFile = File(...),
    name: str = Form(...),
    project_id: Optional[int] = Form(None),
    team_id: Optional[int] = Form(None),
    embedding_model: Optional[str] = Form(None),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    safe_filename = os.path.basename((file.filename or "upload").replace("\\", "/"))
    extension = os.path.splitext(safe_filename)[1].lower()
    if extension not in _ALLOWED_UPLOAD_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=f"Dateityp '{extension or '(ohne Endung)'}' ist nicht erlaubt. "
            f"Erlaubt: {', '.join(sorted(_ALLOWED_UPLOAD_EXTENSIONS))}",
        )

    resolved_team_id = _resolve_team_id(project_id, db, user, team_id)
    _check_knowledge_source_cap(project_id, db)
    db_source = KnowledgeSource(
        name=name,
        type="Local",
        project_id=project_id,
        team_id=resolved_team_id,
        embedding_model=_source_embedding_model(db, project_id, embedding_model),
    )
    db.add(db_source)
    db.commit()
    db.refresh(db_source)

    os.makedirs(UPLOADS_DIR, exist_ok=True)
    db_source.spaces = {"filename": safe_filename, "path": f"{db_source.id}_{safe_filename}"}
    db.commit()

    file_dest = os.path.join(UPLOADS_DIR, f"{db_source.id}_{safe_filename}")
    written = 0
    with open(file_dest, "wb") as buffer:
        while chunk := file.file.read(1024 * 1024):
            written += len(chunk)
            if written > UPLOAD_MAX_BYTES:
                break
            buffer.write(chunk)
    if written > UPLOAD_MAX_BYTES:
        # Keine halbe Datei und keine leere Quelle zurücklassen.
        os.remove(file_dest)
        db.delete(db_source)
        db.commit()
        raise HTTPException(
            status_code=413,
            detail=f"Die Datei ist größer als {UPLOAD_MAX_BYTES // (1024 * 1024)} MB (UPLOAD_MAX_MB).",
        )

    send_tracked_task(
        db,
        db_source,
        "process_local_document",
        [db_source.id, file_dest],
        {"trace_id": get_trace_id()},
    )
    return serialize_source(db_source)
