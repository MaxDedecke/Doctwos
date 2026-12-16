"""
parser/tasks/sync.py
====================
Generischer Sync-Task für alle Wissensquellen-Typen (Confluence, Notion, Jira, ...).

Dieser Task ersetzt die früheren einzelnen Task-Funktionen process_confluence_source_async,
process_notion_source_async und process_jira_source_async. Statt einer Funktion pro
Connector-Typ gibt es jetzt eine einzige Funktion, die über die ConnectorRegistry den
passenden Connector instanziiert und dessen sync()-Methode aufruft.

Neuen Connector-Typ unterstützen:
    → connectors/registry.py: Eintrag hinzufügen
    Kein Anpassen dieser Datei nötig.
"""

import logging
from datetime import datetime, timezone

from connectors.errors import classify_exception, record_outcome
from connectors.instance_icon import refresh_instance_icon
from connectors.registry import get_connector
from db import SessionLocal
from codena_models.database import KnowledgeSource, SourceScanFile

logger = logging.getLogger(__name__)


async def process_knowledge_source_async(source_id: int, force_reindex: bool = False) -> None:
    """
    Instanziiert den passenden Connector für die gegebene KnowledgeSource
    und führt den vollständigen Sync-Ablauf durch.

    Die Connector-Klasse wird anhand des KnowledgeSource.type-Felds aus der
    Registry geladen — dieser Task muss bei neuen Connector-Typen nicht
    geändert werden.

    Args:
        source_id: Primärschlüssel der KnowledgeSource in der DB
        force_reindex: Git: alle Dateien neu parsen, auch bei unverändertem Commit. Andere Quellen: alles neu
            einlesen (der Endpunkt hat Abschnitte und Sync-Stand bereits zurückgesetzt).
    """
    db = SessionLocal()
    source = None
    attempted_at = datetime.now(timezone.utc)
    try:
        source = db.query(KnowledgeSource).filter(KnowledgeSource.id == source_id).first()
        if not source:
            logger.warning(f"[Sync] KnowledgeSource {source_id} nicht gefunden.")
            return
        if source.sync_status == "cancelled":
            logger.info(f"[Sync] KnowledgeSource {source_id} wurde vor dem Start abgebrochen.")
            return

        source_type = source.type
        await refresh_instance_icon(db, source)
        connector_cls = get_connector(source_type)
        connector = connector_cls(source_id)
        if force_reindex and source_type.lower() == "git":
            await connector.sync(force_reindex=True)
        else:
            if force_reindex:
                # Der Reindex-Endpunkt hat Abschnitte und Sync-Stand schon gelöscht. Ordner- und WebDAV-Quellen
                # merken sich zusätzlich gelesene Dateien und würden unveränderte überspringen; ohne diesen
                # Bestand liest ein normaler Sync alles neu (Jira, Confluence, GitLab Issues: ab Anfang).
                db.query(SourceScanFile).filter(SourceScanFile.source_id == source_id).delete(
                    synchronize_session=False
                )
                db.commit()
            await connector.sync()
        # Der Connector schreibt über eine eigene Session; hier zählt der Ausgang des Laufs.
        db.refresh(source)
        if (source.sync_status or "") in ("completed", "error"):
            record_outcome(source, attempted_at)
            db.commit()

        # O-315: Automatischen Link-Builder vom normalen Quellenimport entkoppeln.
        # Nach einem erfolgreichen Import startet kein automatischer, kostenintensiver
        # Entity-Link-Lauf. Statische Parserkanten, Chunks und Quellenbelege sind
        # bereits persistiert und vollständig nutzbar. Dirty Items verbleiben in
        # link_builder_dirty_items und werden erst auf expliziten Nutzerauftrag verarbeitet.
        if source.project_id and getattr(connector, "has_changes", False):
            logger.info(
                f"[Sync] Import für Quelle {source.id} (Projekt {source.project_id}) abgeschlossen. "
                "Entity-Link-Berechnung erfordert expliziten Nutzerauftrag (O-315)."
            )

    except Exception as e:
        error_msg = str(e)
        logger.error(f"[Sync] Kritischer Fehler für Source {source_id}: {error_msg}")

        # Falls der Fehler VOR connector.sync() passiert ist (z.B. get_connector failed),
        # müssen wir hier manuell in die DB loggen, damit der User es im Frontend sieht.
        if source:
            timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
            db.rollback()
            source.sync_status = "error"
            source.last_error = error_msg
            source.error_kind = classify_exception(e)
            record_outcome(source, attempted_at)
            source.sync_log = (
                source.sync_log or ""
            ) + f"[{timestamp}] Initialisierungs-Fehler: {error_msg}\n"
            db.commit()
    finally:
        db.close()
