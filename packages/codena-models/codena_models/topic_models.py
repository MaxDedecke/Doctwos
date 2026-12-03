"""Themen (Topics) und gespeicherte Abfragen.

Ein Thema bündelt Code, Dokumente, Wissensquellen und Projekte; Themen lassen sich schachteln (``parent_id``).
Es dient zugleich als Klassifizierung (etwa Dokumenttyp „Urteil“ oder „GRA“), als Chat-Filter und als Paket für
Anfragen (``ChatSession.topic_id``) und gespeicherte Abfragen. Wer ein Dokument einem Thema zuordnet, muss dessen
Titel nicht mehr mit einem Themenpräfix versehen.
"""

from sqlalchemy import JSON, Boolean, Column, DateTime, ForeignKey, Integer, String, Text, func
from sqlalchemy.orm import relationship

from .model_base import Base


class Topic(Base):
    __tablename__ = "topics"
    id = Column(Integer, primary_key=True, index=True)
    project_id = Column(
        Integer, ForeignKey("projects.id", ondelete="CASCADE"), nullable=True, index=True
    )
    # Übergeordnetes Thema; beim Löschen rücken die Unterthemen eine Stufe auf.
    parent_id = Column(
        Integer, ForeignKey("topics.id", ondelete="SET NULL"), nullable=True, index=True
    )
    name = Column(String(200), nullable=False, index=True)
    description = Column(Text, nullable=True)
    color = Column(String(20), default="indigo")
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    nodes = relationship(
        "TopicNode",
        back_populates="topic",
        cascade="all, delete-orphan",
        order_by="TopicNode.node_type",
    )


class TopicNode(Base):
    """Mitglied eines Themas.

    ``node_type`` 'document' verweist über ``node_meta`` stabil auf eine Seite (``source_id``, ``file_path`` als
    Index-Schlüssel, ``title``); ``node_id`` ist nur der Abschnitt, über den sie gewählt wurde, und überlebt keinen
    Sync. ``node_meta.include_children`` nimmt die Unterseiten im Seitenbaum mit.
    """

    __tablename__ = "topic_nodes"
    id = Column(Integer, primary_key=True, index=True)
    topic_id = Column(Integer, ForeignKey("topics.id", ondelete="CASCADE"), nullable=False)
    node_type = Column(
        String(30), nullable=False
    )  # 'project' | 'repository' | 'entity' | 'document' | 'knowledge_source'
    node_id = Column(Integer, nullable=False)
    node_label = Column(String(500), nullable=False)
    node_url = Column(Text, nullable=True)
    node_meta = Column(JSON, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    topic = relationship("Topic", back_populates="nodes")


class SavedQuery(Base):
    """Eine gespeicherte Abfrage: Frage samt Filtern, wiederholbar ausführbar, optional in einem Thema (Paket)."""

    __tablename__ = "saved_queries"
    id = Column(Integer, primary_key=True, index=True)
    project_id = Column(
        Integer, ForeignKey("projects.id", ondelete="CASCADE"), nullable=True, index=True
    )
    topic_id = Column(
        Integer, ForeignKey("topics.id", ondelete="SET NULL"), nullable=True, index=True
    )
    owner_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    title = Column(String(200), nullable=False)
    question = Column(Text, nullable=False)
    # Filter beim Ausführen: {"topic_ids": [...], "source_id": n, "source_filters": {...}, "chat_mode": "evidence"}
    filters = Column(JSON, nullable=True)
    # Für alle Projektmitglieder sichtbar; sonst nur für den Ersteller.
    is_shared = Column(Boolean, nullable=False, server_default="false")
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())
