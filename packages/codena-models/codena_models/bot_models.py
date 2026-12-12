"""Unterhaltungen in Chat-Werkzeugen (Teams, später weitere): Zuordnung zu Nutzer, Chat-Sitzung und Projekt."""

from sqlalchemy import Column, DateTime, ForeignKey, Integer, String, UniqueConstraint, func

from .model_base import Base


class BotConversation(Base):
    __tablename__ = "bot_conversations"
    __table_args__ = (UniqueConstraint("platform", "conversation_id"),)

    id = Column(Integer, primary_key=True)
    platform = Column(String(20), nullable=False)
    conversation_id = Column(String(512), nullable=False)
    tenant_id = Column(String(64), nullable=True)
    # Antwortadresse der Plattform; Teams nennt sie je Aktivität, sie kann wechseln.
    service_url = Column(String(500), nullable=True)
    external_user_id = Column(String(256), nullable=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=True)
    session_id = Column(Integer, ForeignKey("chat_sessions.id", ondelete="SET NULL"), nullable=True)
    project_id = Column(Integer, ForeignKey("projects.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at = Column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )
