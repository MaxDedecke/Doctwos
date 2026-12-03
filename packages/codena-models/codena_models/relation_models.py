"""Beziehungsstand je Projekt und seine Änderungen von Import zu Import (DRV-Abgleich S6).

``relation_pairs`` hält den zuletzt importierten Stand der Code-Beziehungen auf Dateiebene (alle Dateikanten, nicht
nur das Grundgerüst). ``relation_diffs`` hält je Import, was sich daran geändert hat: neue, entfallene und
geänderte Beziehungen samt Arten und Anzahl. Beides sind abgeleitete Daten (``codena_models.relation_diff``).
"""

from sqlalchemy import JSON, Column, DateTime, ForeignKey, Index, Integer, String, func
from sqlalchemy.dialects.postgresql import ARRAY

from .model_base import Base


class RelationPair(Base):
    __tablename__ = "relation_pairs"
    id = Column(Integer, primary_key=True)
    # Projekt-ID oder 0 für projektlose Bestände; IDs ohne Wert sind 0 wie in code_file_edges.
    project_key = Column(Integer, nullable=False)
    sp = Column(Integer, nullable=False)
    ss = Column(Integer, nullable=False)
    sf = Column(String, nullable=False)
    dp = Column(Integer, nullable=False)
    ds = Column(Integer, nullable=False)
    df = Column(String, nullable=False)
    edge_count = Column(Integer, nullable=False)
    # SQLite-Variante nur für Tests, die das Schema ohne Postgres anlegen.
    types = Column(ARRAY(String).with_variant(JSON, "sqlite"), nullable=False)

    __table_args__ = (Index("ix_relation_pairs_project", "project_key"),)


class RelationDiff(Base):
    __tablename__ = "relation_diffs"
    id = Column(Integer, primary_key=True)
    project_id = Column(
        Integer, ForeignKey("projects.id", ondelete="CASCADE"), nullable=True, index=True
    )
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    # {"pairs_before", "pairs_after", "added", "removed", "changed", "baseline": bool, "listed_per_kind"}
    summary = Column(JSON, nullable=False)
    # [{"kind": "added"|"removed"|"changed", "src": {...}, "dst": {...}, "before": {...}|None, "after": {...}|None}]
    changes = Column(JSON, nullable=False)
