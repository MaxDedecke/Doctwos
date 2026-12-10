"""Angaben an den Quellen einer Antwort: Analysezustand, Herkunft und lesbarer Titel."""

from sqlalchemy.orm import Session

from core.analysis_status import load_analysis_status
from codena_models.database import DocumentChunk, KnowledgeSource
from services.provenance import build_provenance


def attach_document_titles(db: Session, sources: list[dict], code_source_ids: set) -> None:
    """Dokumentquellen (Confluence, Jira, GitLab Issues, ...) sind im Index unter einem technischen
    Schlüssel abgelegt, etwa `SPACE/Seiten-ID`. Der Titel der Seite steht in den Metadaten ihrer
    Abschnitte; er kommt als `title` an die Quelle, damit die Oberfläche ihn statt der ID zeigt."""
    wanted = {
        (source.get("source_id"), source.get("file"))
        for source in sources
        if isinstance(source.get("source_id"), int)
        and source.get("source_id") not in code_source_ids
        and source.get("file")
        and not source.get("kind")
        and not source.get("title")
    }
    if not wanted:
        return
    rows = (
        db.query(DocumentChunk.source_id, DocumentChunk.file_path, DocumentChunk.metadata_json)
        .filter(
            DocumentChunk.source_id.in_({source_id for source_id, _ in wanted}),
            DocumentChunk.file_path.in_({path for _, path in wanted}),
        )
        .all()
    )
    titles: dict = {}
    for source_id, file_path, meta in rows:
        title = (meta or {}).get("title") if isinstance(meta, dict) else None
        if title and (source_id, file_path) in wanted:
            titles.setdefault((source_id, file_path), str(title))
    for source in sources:
        title = titles.get((source.get("source_id"), source.get("file")))
        if title and title != source.get("file"):
            source["title"] = title


def attach_analysis_status(db: Session, sources: list[dict]) -> list[dict]:
    """O-120: eine zitierte Datei kann strukturell nur teilweise/gar nicht
    analysiert worden sein (COBOL-Diagnosen, F-029-Textfallback) oder beim
    Import ganz übersprungen worden sein — ein Zitat allein sagt darüber
    nichts. Ergänzt `analysis_status`/`analysis_reasons` nur dort, wo das der
    Fall ist (siehe core.analysis_status.load_analysis_status); die meisten
    Quellen bleiben unverändert. MarkdownContent.tsx rendert daraus eine
    Warnmarkierung am Zitat statt es unkommentiert wie eine uneingeschränkt
    verlässliche Quelle darzustellen (O-120-Abnahme)."""
    status_by_key = load_analysis_status(
        db, {(source.get("source_id"), source.get("file")) for source in sources}
    )
    source_ids = {
        source.get("source_id") for source in sources if isinstance(source.get("source_id"), int)
    }
    source_by_id = (
        {
            source.id: source
            for source in db.query(KnowledgeSource).filter(KnowledgeSource.id.in_(source_ids)).all()
        }
        if source_ids
        else {}
    )
    code_source_ids = {
        source_id
        for source_id, source in source_by_id.items()
        if (source.type or "").casefold() == "git"
    }
    attach_document_titles(db, sources, code_source_ids)
    for source in sources:
        info = status_by_key.get((source.get("source_id"), source.get("file")))
        if info:
            source["analysis_status"] = info["status"]
            source["analysis_reasons"] = info["reasons"]
        knowledge_source = source_by_id.get(source.get("source_id"))
        is_code_source = bool(
            knowledge_source and (knowledge_source.type or "").casefold() == "git"
        )
        source["provenance"] = build_provenance(
            knowledge_source,
            kind="code_fact"
            if is_code_source
            else "document_claim"
            if knowledge_source
            else "unknown",
            verification_status="indexed_unreviewed"
            if is_code_source
            else "unverified"
            if knowledge_source
            else "unavailable",
            detail=(
                "Die Verknüpfung belegt die Fundstelle, nicht die fachliche Richtigkeit der Aussage."
                if knowledge_source and not is_code_source
                else "Code wurde automatisch aus dem Index gelesen; eine fachliche Freigabe ist nicht hinterlegt."
                if is_code_source
                else "Quellenmetadaten sind für diese Fundstelle nicht verfügbar."
            ),
            locator={"file": source.get("file"), "lines": source.get("lines")},
            analysis_status=info.get("status") if info else None,
            analysis_reasons=info.get("reasons", []) if info else [],
        )
    return sources
