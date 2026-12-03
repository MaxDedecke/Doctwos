"""Prüffragen und Prüfläufe (DRV-Abgleich M6, M10).

Eine Prüffrage hält eine Fachfrage samt maschinenprüfbarer Erwartung (gleiches Format wie
``backend/tests/fixtures/eval_chat_cases.json``). Ein Prüflauf stellt die Fragen eines Projekts an ein KI-Profil
und hält je Frage Antwort, Prüfpunkte und die fachliche Bewertung durch Menschen fest; Läufe verschiedener
Profile lassen sich vergleichen (Auswahltest).
"""

from sqlalchemy import JSON, Column, DateTime, ForeignKey, Integer, String, Text, func

from .model_base import Base


class EvalQuestion(Base):
    __tablename__ = "eval_questions"
    id = Column(Integer, primary_key=True, index=True)
    project_id = Column(
        Integer, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    label = Column(String(200), nullable=False)
    question = Column(Text, nullable=False)
    # {"answer_all": [regex], "answer_any": [regex], "no_claim": regex, "cites": [{"file", "lines": [von, bis]}]}
    checks = Column(JSON, nullable=False, default=dict)
    # Fachliche Musterantwort für die menschliche Bewertung (optional).
    reference_answer = Column(Text, nullable=True)
    created_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class EvalRun(Base):
    __tablename__ = "eval_runs"
    id = Column(Integer, primary_key=True, index=True)
    project_id = Column(
        Integer, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    profile_id = Column(Integer, ForeignKey("ai_profiles.id", ondelete="SET NULL"), nullable=True)
    # Stand des Profils beim Lauf; das Profil kann sich später ändern oder verschwinden.
    profile_name = Column(String(120), nullable=False)
    model = Column(String, nullable=False)
    started_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    # Je Frage: question_id, label, question, answer, sources, items [{label, ok}], passed, seconds,
    # tool_calls, error, rating ("correct" | "partial" | "wrong"), rating_note, rated_by
    results = Column(JSON, nullable=False, default=list)
    status = Column(String(20), nullable=False, server_default="running")  # running | finished
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    finished_at = Column(DateTime(timezone=True), nullable=True)
