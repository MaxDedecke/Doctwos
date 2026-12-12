"""
backend/api/entity_links.py
============================
Link Manager: Verwaltung von Verknüpfungen zwischen Code-Entities und Wissens-Dokumenten.

Endpunkte:
    GET  /projects/{project_id}/link-recommendations   — Alle Links mit Zähler-Zusammenfassung
    POST /projects/{project_id}/link-recommendations   — Manuellen Link anlegen (sofort "approved")
    POST /projects/{project_id}/link-recommendations/compute — Link-Berechnung starten (Celery)
    PATCH /entity-doc-links/{id}                        — Status auf "approved" / "rejected" setzen
    POST /entity-doc-links/{id}/llm-review              — Einzelnen Link erneut vom LLM bewerten lassen
    DELETE /entity-doc-links/{id}                       — Link löschen
    GET  /projects/{project_id}/entities/{id}/links    — Alle approved Links einer Entity
    GET  /projects/{project_id}/doc-chunks/search      — Dokument-Chunks durchsuchen (für Titel-Picker)
    GET  /projects/{project_id}/doc-chunks/{id}/sections — Abschnitte desselben Dokuments (Stelle wählen)
"""

from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import or_
from sqlalchemy.orm import Session

import core.config as cfg
from api.schemas import LinkStatusUpdate, LlmReviewRequest, ManualLinkCreate
from api.serializers import doc_location, doc_path, serialize_link
from core.db_setup import get_db
from codena_models.database import (
    CodeEntity,
    DocumentChunk,
    EntityDocLink,
    KnowledgeSource,
    LinkBuilderDirtyItem,
    LinkBuilderRun,
    Project,
    User,
)
from core.auth_dependency import get_current_user
from core.teams import assert_team_visible
from core.projects import assert_project_visible
from codena_models.link_evidence import REASON_FIELDS_PROMPT, REASON_RULE_PROMPT, compose_reason
from services.ollama_client import ask_llm_json_for_profile
from services.ai_settings import get_profile
from services.link_run_start import had_full_run, queue_entity_link_run
from services.link_project_scope import assert_line_within


def _serialize_link_builder_run(run: LinkBuilderRun) -> dict:
    return {
        "id": run.id,
        "task_type": run.task_type,
        "project_id": run.project_id,
        "status": run.status,
        "progress_message": run.progress_message,
        "error_message": run.error_message,
        "created_at": run.created_at.isoformat() if run.created_at else None,
        "finished_at": run.finished_at.isoformat() if run.finished_at else None,
        "links_created": run.links_created,
        "embedding_model": run.embedding_model,
        "scope": run.scope_json,
        "progress": round(
            100
            * (run.scope_json or {}).get("processed_items", 0)
            / max(1, (run.scope_json or {}).get("total_items", 1))
        )
        if (run.scope_json or {}).get("total_items")
        else None,
    }


router = APIRouter(tags=["entity_links"])


def _visible_project(project_id: int, user: User, db: Session) -> Project:
    proj = db.query(Project).filter(Project.id == project_id).first()
    if not proj:
        raise HTTPException(status_code=404, detail="Projekt nicht gefunden")
    assert_team_visible(proj.team_id, user, db, "Projekt nicht gefunden")
    assert_project_visible(project_id, user, db)
    return proj


@router.get("/projects/{project_id}/link-recommendations")
def get_link_recommendations(
    project_id: int,
    status: Optional[str] = None,
    min_score: Optional[float] = None,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _visible_project(project_id, user, db)

    q = db.query(EntityDocLink).filter(EntityDocLink.project_id == project_id)
    if status:
        q = q.filter(EntityDocLink.status == status)
    if min_score is not None:
        q = q.filter((EntityDocLink.score >= min_score) | EntityDocLink.score.is_(None))
    links = q.order_by(
        EntityDocLink.score.desc().nullslast(), EntityDocLink.created_at.desc()
    ).all()

    # Preload entities for serialization to avoid N+1 queries
    entity_ids = {lnk.entity_id for lnk in links}
    entities = {e.id: e for e in db.query(CodeEntity).filter(CodeEntity.id.in_(entity_ids)).all()}
    # O-114: dito für die Chunks, aus denen serialize_link die Wissensquelle der
    # Doku-Seite liest (für "Doku-Seite öffnen" im Link-Manager).
    chunk_ids = {lnk.chunk_id for lnk in links if lnk.chunk_id}
    chunks = (
        {c.id: c for c in db.query(DocumentChunk).filter(DocumentChunk.id.in_(chunk_ids)).all()}
        if chunk_ids
        else {}
    )

    # Calculate counts for UI badges
    counts = {
        "pending": db.query(EntityDocLink)
        .filter(EntityDocLink.project_id == project_id, EntityDocLink.status == "pending")
        .count(),
        "approved": db.query(EntityDocLink)
        .filter(EntityDocLink.project_id == project_id, EntityDocLink.status == "approved")
        .count(),
        "rejected": db.query(EntityDocLink)
        .filter(EntityDocLink.project_id == project_id, EntityDocLink.status == "rejected")
        .count(),
    }

    return {
        "counts": counts,
        "links": [
            serialize_link(lnk, entities.get(lnk.entity_id), chunks.get(lnk.chunk_id))
            for lnk in links
        ],
    }


@router.post("/projects/{project_id}/link-recommendations")
def create_manual_link(
    project_id: int,
    body: ManualLinkCreate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Manueller Code→Doku-Link, sofort bestätigt; optional auf einen Abschnitt und eine Zeile darin bzw. in der Entity
    verengt. Ein bereits vorgeschlagener Link für dieselbe Entity und denselben Abschnitt wird übernommen."""
    _visible_project(project_id, user, db)

    entity = (
        db.query(CodeEntity)
        .filter(CodeEntity.id == body.entity_id, CodeEntity.project_id == project_id)
        .first()
    )
    if not entity:
        raise HTTPException(status_code=404, detail="Code entity not found")
    chunk = _project_chunk(db, project_id, body.chunk_id) if body.chunk_id is not None else None
    if body.chunk_id is not None and chunk is None:
        raise HTTPException(status_code=404, detail="Dokumentabschnitt nicht gefunden")
    assert_line_within(entity, body.entity_line, "der Code-Einheit")
    assert_line_within(chunk, body.doc_line, "dem Dokumentabschnitt")

    if chunk is not None:
        link = (
            db.query(EntityDocLink)
            .filter(EntityDocLink.entity_id == entity.id, EntityDocLink.chunk_id == chunk.id)
            .first()
        )
        same_place = link is not None and (link.entity_line, link.doc_line) == (
            body.entity_line,
            body.doc_line,
        )
        if link is not None and link.status == "approved" and same_place:
            raise HTTPException(status_code=409, detail="This link already exists")
    else:
        link = None
        if (
            db.query(EntityDocLink)
            .filter(
                EntityDocLink.entity_id == body.entity_id,
                EntityDocLink.doc_title == body.doc_title,
                EntityDocLink.chunk_id.is_(None),
                EntityDocLink.status == "approved",
            )
            .first()
        ):
            raise HTTPException(status_code=409, detail="This link already exists")

    if link is None:
        link = EntityDocLink(
            project_id=project_id, entity_id=entity.id, chunk_id=chunk.id if chunk else None
        )
        db.add(link)
    link.doc_title = body.doc_title
    link.doc_url = body.doc_url
    link.source_type = body.source_type
    link.entity_line = body.entity_line
    link.doc_line = body.doc_line
    link.score = None
    link.link_type = "manual"
    link.context = body.context
    link.status = "approved"
    link.created_by = "user"
    link.reviewed_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(link)
    return serialize_link(link, entity, chunk)


def _project_chunk(db: Session, project_id: int, chunk_id: int) -> Optional[DocumentChunk]:
    """Ein Dokument-Chunk aus einer Wissensquelle des Projekts, sonst None."""
    return (
        db.query(DocumentChunk)
        .join(KnowledgeSource, KnowledgeSource.id == DocumentChunk.source_id)
        .filter(DocumentChunk.id == chunk_id, KnowledgeSource.project_id == project_id)
        .first()
    )


@router.get("/projects/{project_id}/link-recommendations/estimate")
def estimate_link_computation_scope(
    project_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """
    O-315: Liefert Kosten- und Umfangshinweise für den nächsten Entity-Link-Lauf
    (Code-Entities ↔ Dokument-Chunks). Prüft dirty items, Bootstrap-Bedarf
    und ob bereits ein Lauf aktiv ist. Eingeschränkte Läufe schätzt ``POST /link-runs/estimate``.
    """
    _visible_project(project_id, user, db)
    active_run = (
        db.query(LinkBuilderRun)
        .filter(
            LinkBuilderRun.project_id == project_id,
            LinkBuilderRun.task_type == "entity_links",
            LinkBuilderRun.status.in_(["pending", "running"]),
        )
        .order_by(LinkBuilderRun.created_at.desc())
        .first()
    )
    active = {
        "has_active_run": active_run is not None,
        "active_run_id": active_run.id if active_run else None,
    }
    entity_count = db.query(CodeEntity).filter(CodeEntity.project_id == project_id).count()
    chunk_count = (
        db.query(DocumentChunk)
        .filter(DocumentChunk.project_id == project_id, DocumentChunk.source_id.isnot(None))
        .count()
    )

    dirty_entities = (
        db.query(LinkBuilderDirtyItem.entity_id)
        .filter(
            LinkBuilderDirtyItem.project_id == project_id,
            LinkBuilderDirtyItem.status == "pending",
            LinkBuilderDirtyItem.entity_id.isnot(None),
        )
        .distinct()
        .count()
    )
    dirty_chunks = (
        db.query(LinkBuilderDirtyItem.chunk_id)
        .filter(
            LinkBuilderDirtyItem.project_id == project_id,
            LinkBuilderDirtyItem.status == "pending",
            LinkBuilderDirtyItem.chunk_id.isnot(None),
        )
        .distinct()
        .count()
    )

    is_bootstrap = (not had_full_run(db, project_id)) and (
        dirty_entities == 0 and dirty_chunks == 0
    )
    entities_to_scan = entity_count if (is_bootstrap or dirty_chunks > 0) else dirty_entities

    if entity_count == 0 or chunk_count == 0:
        cost_notice = "Keine Verknüpfung möglich: Projekt benötigt sowohl Code-Entities als auch Dokument-Chunks."
    elif is_bootstrap:
        cost_notice = (
            f"Vollständiger Erstlauf für {entity_count} Code-Entitäten und {chunk_count} Dokument-Abschnitte. "
            "Dieser Batch-Lauf führt Vektor-Embeddings und LLM-Prüfungen durch."
        )
    elif entities_to_scan > 0:
        cost_notice = (
            f"Inkrementeller Lauf: {entities_to_scan} Entitäten zu prüfen "
            f"({dirty_entities} geänderte Entitäten, {dirty_chunks} geänderte Dokumente)."
        )
    else:
        cost_notice = (
            "Keine neuen Änderungen ausstehend. Ein erneuter Lauf prüft bestehende Kandidaten."
        )

    return {
        "project_id": project_id,
        "entity_count": entity_count,
        "chunk_count": chunk_count,
        "dirty_entity_count": dirty_entities,
        "dirty_chunk_count": dirty_chunks,
        "is_bootstrap": is_bootstrap,
        "entities_to_scan": entities_to_scan,
        **active,
        "cost_notice": cost_notice,
        "estimated_llm_reviews_max": entities_to_scan,
        "estimated_embedding_calls_max": entities_to_scan,
        "estimate_kind": "upper_bound",
    }


@router.post("/projects/{project_id}/link-recommendations/compute")
def trigger_link_computation(
    project_id: int,
    min_confidence: Optional[int] = Query(
        None,
        ge=0,
        le=100,
        description="Vom Nutzer eingestellte Mindest-Wahrscheinlichkeit (%) für die LLM-Bewertung, ab der ein Kandidat als Vorschlag gespeichert wird.",
    ),
    embedding_model: Optional[str] = Query(
        None,
        min_length=1,
        max_length=255,
        description="Embedding-Modell des aktiven AI-Profils.",
    ),
    max_items: int = Query(
        200,
        ge=1,
        le=5000,
        description="Maximale Zahl Code-Entitäten pro Lauf; ein begrenzter Lauf kann fortgesetzt werden.",
    ),
    top_k_semantic: Optional[int] = Query(
        None, ge=1, le=200, description="Semantische Kandidaten je Entität (Standard 20)."
    ),
    top_k_keyword: Optional[int] = Query(
        None, ge=1, le=500, description="Stichwort-Kandidaten je Entität (Standard 50)."
    ),
    min_score_semantic: Optional[float] = Query(
        None,
        ge=0.0,
        le=1.0,
        description="Mindest-Ähnlichkeit der semantischen Suche (Standard 0,45).",
    ),
    min_score_keyword: Optional[float] = Query(
        None,
        ge=0.0,
        le=1.0,
        description="Mindest-Trefferanteil der Stichwortsuche (Standard 0,30).",
    ),
    merge_threshold: Optional[float] = Query(
        None,
        ge=0.0,
        le=1.0,
        description="Mindest-Score eines zusammengeführten Kandidaten vor der Modellbewertung (Standard 0,90).",
    ),
    dedupe_by_chunk: Optional[bool] = Query(
        None,
        description="true: jeder Abschnitt ist ein eigener Kandidat; false: eine Seite oder Datei ist ein Kandidat (Standard).",
    ),
    review_batch_size: Optional[int] = Query(
        None,
        ge=0,
        le=50,
        description="Kandidaten je Modellaufruf; 0 = alle einer Entität in einem Aufruf (Standard).",
    ),
    review_concurrency: Optional[int] = Query(
        None, ge=1, le=8, description="Entitäten, deren Bewertung gleichzeitig läuft (Standard 1)."
    ),
    embed_window: Optional[int] = Query(
        None, ge=1, le=20, description="Kontexte je gebündeltem Embedding-Aufruf (Standard 16)."
    ),
    max_review_candidates: Optional[int] = Query(
        None,
        ge=0,
        le=100,
        description="Obergrenze der Kandidaten je Entität vor der Modellbewertung, nach Score absteigend; 0 = keine. Ohne Angabe: 8 bei lokalem KI-Profil, sonst keine.",
    ),
    keyword_selection: Optional[str] = Query(
        None,
        pattern="^(best|first)$",
        description="Stichwortsuche bei mehr Treffern als `top_k_keyword`: `best` = höchster Trefferanteil zuerst (Standard), `first` = die ersten Treffer nach Chunk-ID (früheres Verhalten).",
    ),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _visible_project(project_id, user, db)

    # O-180: Der Worker verarbeitet nur die persistente Dirty-Queue. Pending-
    # Vorschläge werden dort nur für tatsächlich geänderte Entity-/Chunk-
    # Endpunkte invalidiert; ein unveränderter Folgelauf bleibt dadurch billig.

    # O-183: Nur gesetzte Parameter werden festgehalten; der Worker ergänzt die Standardwerte und schreibt
    # die wirksamen Werte in den Lauf zurück.
    run_params = {
        name: value
        for name, value in {
            "top_k_semantic": top_k_semantic,
            "top_k_keyword": top_k_keyword,
            "min_score_semantic": min_score_semantic,
            "min_score_keyword": min_score_keyword,
            "merge_threshold": merge_threshold,
            "dedupe_by_chunk": dedupe_by_chunk,
            "review_batch_size": review_batch_size,
            "review_concurrency": review_concurrency,
            "embed_window": embed_window,
            "max_review_candidates": max_review_candidates,
            "keyword_selection": keyword_selection,
        }.items()
        if value is not None
    }
    return queue_entity_link_run(
        db,
        user,
        project_id,
        min_confidence=min_confidence,
        embedding_model=embedding_model,
        max_items=max_items,
        params=run_params,
    )


@router.get("/projects/{project_id}/link-builder-runs")
def list_link_builder_runs(
    project_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)
):
    """
    History of /link-recommendations/compute invocations for a project (most
    recent first) — including runs that crashed or found 0 new links, so a
    silent failure stays distinguishable from a clean run that found nothing.
    """
    _visible_project(project_id, user, db)

    runs = (
        db.query(LinkBuilderRun)
        .filter(LinkBuilderRun.task_type == "entity_links", LinkBuilderRun.project_id == project_id)
        .order_by(LinkBuilderRun.created_at.desc())
        .all()
    )
    return [_serialize_link_builder_run(r) for r in runs]


@router.patch("/entity-doc-links/{link_id}")
def update_link_status(
    link_id: int,
    body: LinkStatusUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    link = db.query(EntityDocLink).filter(EntityDocLink.id == link_id).first()
    if not link:
        raise HTTPException(status_code=404, detail="Link nicht gefunden")

    proj = db.query(Project).filter(Project.id == link.project_id).first()
    if not proj:
        raise HTTPException(status_code=404, detail="Projekt nicht gefunden")
    assert_team_visible(proj.team_id, user, db, "Link nicht gefunden")
    assert_project_visible(link.project_id, user, db)

    if body.status is not None:
        if body.status not in ("approved", "rejected"):
            raise HTTPException(status_code=400, detail="Status must be 'approved' or 'rejected'")
        link.status = body.status
        link.reviewed_at = datetime.now(timezone.utc)
    # Beschreibung ist unabhängig vom Status editierbar (leerer String löscht sie
    # wieder) — erlaubt Nutzern, präziser festzuhalten, wie Code und Dokument
    # inhaltlich zusammenhängen, statt sich auf die automatische LLM-Begründung
    # zu verlassen.
    if body.context is not None:
        link.context = body.context.strip() or None
    db.commit()
    return serialize_link(link)


@router.post("/entity-doc-links/{link_id}/llm-review")
async def llm_review_link(
    link_id: int,
    body: LlmReviewRequest = LlmReviewRequest(),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """
    Bewertet einen einzelnen Link erneut per LLM (auf Nutzer-Klick im Link Manager,
    nicht Teil des Batch-Scans in parser/tasks/link_builder.py). Ersetzt score/context
    durch das LLM-Urteil, ändert aber bewusst NICHT den Status — der Nutzer entscheidet
    danach selbst per Bestätigen/Ablehnen. Nutzt das im Link-Manager-Header aktive
    LLM-Profil (body.llm_*, vom Frontend mitgeschickt) statt fix das lokale Ollama —
    für Cloud-Provider greift dasselbe Opt-in-Gate wie beim normalen Chat (services/chat_turn.py).
    """
    try:
        selected_profile = get_profile(db, body.llm_profile_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    requested_provider = selected_profile.provider.lower()
    if selected_profile.kind == "cloud" and not cfg.cloud_llm_allowed():
        raise HTTPException(
            status_code=403,
            detail=(
                f"Cloud-LLM-Provider '{requested_provider}' ist für dieses Deployment deaktiviert "
                "(config/features.json: llm.allowCloudProviders). Bitte ein lokales Ollama-Profil verwenden."
            ),
        )

    link = db.query(EntityDocLink).filter(EntityDocLink.id == link_id).first()
    if not link:
        raise HTTPException(status_code=404, detail="Link nicht gefunden")

    proj = db.query(Project).filter(Project.id == link.project_id).first()
    if not proj:
        raise HTTPException(status_code=404, detail="Projekt nicht gefunden")
    assert_team_visible(proj.team_id, user, db, "Link nicht gefunden")
    assert_project_visible(link.project_id, user, db)

    entity = db.query(CodeEntity).filter(CodeEntity.id == link.entity_id).first()
    if not entity:
        raise HTTPException(status_code=404, detail="Code-Entity nicht gefunden")

    chunk = (
        db.query(DocumentChunk).filter(DocumentChunk.id == link.chunk_id).first()
        if link.chunk_id
        else None
    )
    if not chunk:
        raise HTTPException(
            status_code=400,
            detail="Kein Dokument-Inhalt zu diesem Link vorhanden — manuell angelegte Links können nicht geprüft werden",
        )

    code_chunk = (
        db.query(DocumentChunk)
        .filter(
            DocumentChunk.project_id == link.project_id,
            DocumentChunk.file_path == entity.file_path,
            DocumentChunk.start_line <= entity.start_line,
            DocumentChunk.end_line >= entity.start_line,
        )
        .order_by(DocumentChunk.start_line.desc())
        .first()
    )
    code_excerpt = (
        (code_chunk.content or "")[:900]
        if code_chunk
        else "(kein indexierter Codeauszug verfügbar)"
    )

    prompt = (
        "Du bist ein Programmier- und Code-Dokumentations-Experte.\n"
        "Bewerte, wie relevant der folgende Dokumentationsabschnitt für diese Code-Entity ist:\n"
        f"Entity: [{entity.type}] {entity.name} in Datei '{entity.file_path}'\n\n"
        f"Codeauszug: {code_excerpt}\n\n"
        f"Dokument [{link.source_type or '—'}] '{link.doc_title}':\n{(chunk.content or '')[:900]}\n\n"
        "Nenne die konkrete Verbindung zwischen Code und Dokument, je ein belegendes Detail aus beiden Seiten sowie offene Unsicherheit. "
        f"{REASON_RULE_PROMPT}\n"
        "Antworte NUR mit einem JSON-Objekt der Form "
        '{"confidence": <Ganzzahl 0-100, wie sicher du bezüglich der Relevanz bist>, '
        f"{REASON_FIELDS_PROMPT}}}."
    )

    try:
        data = await ask_llm_json_for_profile(
            prompt,
            provider=requested_provider,
            model=selected_profile.llm_model,
            api_key=selected_profile.llm_api_key,
            base_url=selected_profile.llm_base_url,
            protocol=selected_profile.protocol,
            path=selected_profile.llm_path,
        )
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"LLM-Prüfung fehlgeschlagen: {e}")

    confidence = data.get("confidence")
    if not isinstance(confidence, (int, float)):
        raise HTTPException(status_code=502, detail="LLM lieferte keine gültige Konfidenz")
    reason = compose_reason(
        data,
        (chunk.content, link.doc_title, chunk.file_path),
        (
            code_chunk.content if code_chunk else None,
            entity.name,
            entity.qualified_name,
            entity.file_path,
        ),
    )
    if len(reason) < 40:
        raise HTTPException(status_code=502, detail="LLM lieferte keine ausreichende Begründung")

    link.score = round(max(0.0, min(100.0, float(confidence))) / 100.0, 4)
    link.context = reason
    db.commit()
    db.refresh(link)
    return serialize_link(link, entity, chunk)


@router.delete("/entity-doc-links/{link_id}")
def delete_link(
    link_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)
):
    link = db.query(EntityDocLink).filter(EntityDocLink.id == link_id).first()
    if not link:
        raise HTTPException(status_code=404, detail="Link nicht gefunden")

    proj = db.query(Project).filter(Project.id == link.project_id).first()
    if not proj:
        raise HTTPException(status_code=404, detail="Projekt nicht gefunden")
    assert_team_visible(proj.team_id, user, db, "Link nicht gefunden")
    assert_project_visible(link.project_id, user, db)

    db.delete(link)
    db.commit()
    return {"message": "Link deleted"}


@router.get("/projects/{project_id}/entities/{entity_id}/links")
def get_entity_links(
    project_id: int,
    entity_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _visible_project(project_id, user, db)

    links = (
        db.query(EntityDocLink)
        .filter(
            EntityDocLink.project_id == project_id,
            EntityDocLink.entity_id == entity_id,
            EntityDocLink.status == "approved",
        )
        .order_by(EntityDocLink.score.desc().nullslast())
        .all()
    )
    return [serialize_link(lnk) for lnk in links]


@router.get("/projects/{project_id}/doc-chunks/search")
def search_doc_chunks(
    project_id: int,
    q: str = "",
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _visible_project(project_id, user, db)

    # Dokumente sind Inhalte nicht-Git-Quellen sowie Dokumentationsdateien in Git-Quellen (AsciiDoc,
    # Markdown/Text). Quellcode-Dateien einer Git-Quelle sind keine Dokumente und gehören in die
    # Code-Objekte des Pickers.
    query = (
        db.query(
            DocumentChunk.file_path,
            DocumentChunk.metadata_json,
            DocumentChunk.source_id,
            DocumentChunk.id,
        )
        .join(KnowledgeSource, KnowledgeSource.id == DocumentChunk.source_id)
        .filter(
            KnowledgeSource.project_id == project_id,
            or_(
                KnowledgeSource.type != "Git",
                DocumentChunk.metadata_json["language"]
                .as_string()
                .in_(("asciidoc", "markdown", "text")),
            ),
        )
    )
    if q:
        query = query.filter(
            or_(
                DocumentChunk.file_path.ilike(f"%{q}%"),
                DocumentChunk.metadata_json["title"].as_string().ilike(f"%{q}%"),
            )
        )
    # Je Dokument der erste Abschnitt: „ganzes Dokument“ springt damit an den Anfang.
    rows = (
        query.order_by(
            DocumentChunk.file_path, DocumentChunk.start_line.asc().nullslast(), DocumentChunk.id
        )
        .distinct(DocumentChunk.file_path)
        .limit(20)
        .all()
    )

    results = []
    seen: set[str] = set()
    for file_path, meta, source_id, chunk_id in rows:
        title = (meta or {}).get("title") or file_path
        if title not in seen:
            seen.add(title)
            results.append(
                {
                    "title": title,
                    "chunk_id": chunk_id,
                    "source_id": source_id,
                    "url": (meta or {}).get("url"),
                    "source_type": (meta or {}).get("source_type"),
                    "path": file_path.split("#", 1)[0] if file_path else None,
                }
            )
    return results


MAX_DOC_SECTIONS = 300


def _escape_like(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


_PREVIEW_CHARS = 160


@router.get("/projects/{project_id}/doc-chunks/{chunk_id}/sections")
def list_doc_sections(
    project_id: int,
    chunk_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Abschnitte des Dokuments, zu dem der Chunk gehört, in Lesereihenfolge: Damit verweist ein manueller Link
    auf eine bestimmte Stelle statt auf das ganze Dokument."""
    _visible_project(project_id, user, db)
    anchor = _project_chunk(db, project_id, chunk_id)
    if anchor is None:
        raise HTTPException(status_code=404, detail="Dokumentabschnitt nicht gefunden")
    path = doc_path(anchor)
    chunks = (
        db.query(DocumentChunk)
        .filter(
            DocumentChunk.source_id == anchor.source_id,
            or_(
                DocumentChunk.file_path == path,
                DocumentChunk.file_path.like(f"{_escape_like(path)}#%", escape="\\"),
            ),
        )
        .order_by(DocumentChunk.start_line.asc().nullslast(), DocumentChunk.id)
        .limit(MAX_DOC_SECTIONS + 1)
        .all()
    )
    return {
        "path": path,
        "truncated": len(chunks) > MAX_DOC_SECTIONS,
        "sections": [
            {
                "chunk_id": chunk.id,
                "location": doc_location(chunk),
                "preview": " ".join((chunk.content or "").split())[:_PREVIEW_CHARS],
            }
            for chunk in chunks[:MAX_DOC_SECTIONS]
        ],
    }
