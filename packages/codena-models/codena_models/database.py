from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Column,
    Integer,
    String,
    Text,
    Float,
    ForeignKey,
    DateTime,
    JSON,
    LargeBinary,
    UniqueConstraint,
    Index,
    event,
)
from sqlalchemy.orm import relationship, backref
from sqlalchemy.sql import func
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects.postgresql import UUID
import uuid

from codena_models.crypto_types import EncryptedCredential, EncryptedString
from .answer_analytics import AnswerSignal as AnswerSignal
from .bot_models import BotConversation as BotConversation
from .ci_models import CIBuildRun as CIBuildRun, CIBuildToken as CIBuildToken

from .model_base import Base
from .insight_models import (
    Insight as Insight,
    InsightNotification as InsightNotification,
    InsightEmbedding as InsightEmbedding,
)
from .topic_models import SavedQuery as SavedQuery, Topic as Topic, TopicNode as TopicNode


def _avatar_seed_default(context) -> str:
    return context.get_current_parameters()["username"]


class User(Base):
    __tablename__ = "users"
    id = Column(Integer, primary_key=True, index=True)
    username = Column(String, unique=True, index=True, nullable=False)
    email = Column(String, index=True, nullable=True)
    name = Column(String, nullable=True)
    # Schlüssel des prozeduralen Avatars (frontend/lib/avatar.ts). Beim Anlegen der Benutzername; gespeichert,
    # damit jede Ansicht dasselbe Bild zeigt und es bleibt, falls sich der Name einmal ändert (Migration 0060).
    avatar_seed = Column(String, nullable=False, default=_avatar_seed_default)
    # Bewusst String und NICHT EncryptedString: gefordert ist ein gesalzener Hash
    # (Argon2id), keine reversible Verschlüsselung. Das Feld darf in keinem
    # Serializer, Log oder Diagnose-Bundle auftauchen (CI-Job no-password-leak).
    # NULL nur für per OIDC angelegte Nutzer (core/users.py::create_oidc_user) —
    # die haben kein lokales Passwort, das gehasht werden könnte (E-12).
    password_hash = Column(String, nullable=True)
    # Feste IdP-Nutzerkennung ('sub'-Claim) für per SSO angelegte Konten. NULL bei
    # lokalen Konten. Dient als alleiniger Schlüssel für den erneuten Login über
    # OIDC — bewusst nicht die E-Mail (kann sich beim IdP ändern/wiederverwendet
    # werden), siehe E-12.
    oidc_subject = Column(String, unique=True, index=True, nullable=True)
    role = Column(String, nullable=False, server_default="user")  # 'superuser' | 'user'
    is_active = Column(Boolean, nullable=False, server_default="true")
    must_change_password = Column(Boolean, nullable=False, server_default="false")
    failed_login_count = Column(Integer, nullable=False, server_default="0")
    locked_until = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    last_login_at = Column(DateTime(timezone=True), nullable=True)


class MCPAccessToken(Base):
    __tablename__ = "mcp_access_tokens"

    id = Column(Integer, primary_key=True)
    user_id = Column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name = Column(String(100), nullable=False)
    token_hash = Column(String(64), nullable=False, unique=True)
    token_prefix = Column(String(20), nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    expires_at = Column(DateTime(timezone=True), nullable=False)
    revoked_at = Column(DateTime(timezone=True), nullable=True)


class Team(Base):
    __tablename__ = "teams"
    id = Column(Integer, primary_key=True, index=True)
    name = Column(String, nullable=False, unique=True, index=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    memberships = relationship(
        "TeamMembership", back_populates="team", cascade="all, delete-orphan"
    )


class TeamMembership(Base):
    __tablename__ = "team_memberships"
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    team_id = Column(Integer, ForeignKey("teams.id", ondelete="CASCADE"), nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    user = relationship("User", backref="team_memberships")
    team = relationship("Team", back_populates="memberships")

    __table_args__ = (UniqueConstraint("user_id", "team_id", name="uq_team_memberships_user_team"),)


class Project(Base):
    """Oberster Container. Eine Git-Anbindung ist ein optionales Kind
    (KnowledgeSource mit type='Git'), genau wie Confluence oder ein Upload."""

    __tablename__ = "projects"
    id = Column(Integer, primary_key=True, index=True)
    name = Column(String, nullable=False, index=True)
    description = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    team_id = Column(Integer, ForeignKey("teams.id"), nullable=False, index=True)
    creator_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    is_archived = Column(Boolean, default=False, nullable=False)
    color = Column(String(7), nullable=True)
    # Default-deny Opt-in: Code-Analyse-Objekte (CodeEntity/Callgraph) dieses Projekts
    # sind außerhalb des eigenen Projekt-Kontexts (Allgemein-Suche, Allgemein-Graph-View,
    # oder aus einem ANDEREN Projekt heraus) nur sichtbar, wenn dieses Flag gesetzt ist —
    # siehe core/projects.py::assert_project_code_visible_in_context. Innerhalb des
    # eigenen Projekt-Kontexts (Code-Editor, projektgebundene Panels) bleibt der Zugriff
    # von diesem Flag unberührt.
    expose_code_analysis_globally = Column(Boolean, default=False, nullable=False)

    team = relationship("Team", backref="projects")
    creator = relationship("User", backref="created_projects")
    memberships = relationship(
        "ProjectMembership", back_populates="project", cascade="all, delete-orphan"
    )
    access_requests = relationship(
        "ProjectAccessRequest", back_populates="project", cascade="all, delete-orphan"
    )


class ProjectMembership(Base):
    __tablename__ = "project_memberships"
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    project_id = Column(Integer, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False)
    role = Column(String, default="member")  # "admin" | "member"
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    user = relationship("User", backref="project_memberships")
    project = relationship("Project", back_populates="memberships")

    __table_args__ = (
        UniqueConstraint("user_id", "project_id", name="uq_project_memberships_user_project"),
    )


class ProjectAccessRequest(Base):
    __tablename__ = "project_access_requests"
    id = Column(Integer, primary_key=True, index=True)
    project_id = Column(Integer, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    status = Column(String, default="pending")  # "pending" | "approved" | "rejected"
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    project = relationship("Project", back_populates="access_requests")
    user = relationship("User", backref="project_access_requests")

    __table_args__ = (
        UniqueConstraint("project_id", "user_id", name="uq_project_access_requests_project_user"),
    )


class KnowledgeSource(Base):
    __tablename__ = "knowledge_sources"
    id = Column(Integer, primary_key=True, index=True)
    name = Column(String, index=True)
    type = Column(String)  # Git, Confluence, Jira, FolderWatch, WebDAV, Local
    url = Column(String, nullable=True)
    username = Column(String, nullable=True)
    token = Column(EncryptedCredential, nullable=True)
    project_id = Column(Integer, ForeignKey("projects.id", ondelete="CASCADE"), nullable=True)
    spaces = Column(JSON, nullable=True)
    last_synced_at = Column(DateTime(timezone=True), nullable=True)
    sync_status = Column(String, default="pending")  # pending, syncing, completed, error, cancelled
    # Letzter Lauf, der vollständig und konsistent abgeschlossen hat (Status "completed").
    # last_synced_at wird auch nach Fehlern gesetzt. Bei Git gehört dazu
    # sync_cursor["last_commit"]; beide werden im selben Commit geschrieben.
    indexed_at = Column(DateTime(timezone=True), nullable=True)
    # Dateien und Zeilen je Sprache, berechnet am Sync-Ende (codena_models/repo_stats.py).
    repo_stats = Column(JSON, nullable=True)
    celery_task_id = Column(String(255), nullable=True)
    progress = Column(Integer, default=0)
    progress_message = Column(String, nullable=True)
    last_error = Column(Text, nullable=True)
    # Fehlerart des letzten Laufs (auth, network, not_found, config, source_content, embedding, internal);
    # bestimmt Handlungshinweis und ob der automatische Sync pausiert.
    error_kind = Column(String(32), nullable=True)
    # Fehlgeschlagene Läufe in Folge; der automatische Sync wartet danach immer länger (siehe parser/worker.py).
    failure_count = Column(Integer, nullable=False, server_default="0", default=0)
    last_attempt_at = Column(DateTime(timezone=True), nullable=True)
    sync_log = Column(Text, nullable=True)
    total_files = Column(Integer, nullable=True)
    parsed_files = Column(Integer, default=0)
    parse_started_at = Column(DateTime(timezone=True), nullable=True)
    parse_finished_at = Column(DateTime(timezone=True), nullable=True)
    estimated_finish_at = Column(DateTime(timezone=True), nullable=True)
    last_error_detail = Column(Text, nullable=True)
    # Auto-Sync-Intervall in Minuten (0 = nur manuell, kein automatischer Sync).
    # Der Beat-Task scan_pull_sources stößt eine Quelle erst wieder an, wenn seit
    # last_synced_at mindestens dieses Intervall vergangen ist.
    sync_interval_minutes = Column(Integer, nullable=False, server_default="60")
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    team_id = Column(Integer, ForeignKey("teams.id"), nullable=False, index=True)
    # F-019: Branch ist ein eigenes Feld, nicht mehr in spaces-JSON versteckt. Zwei
    # Quellen auf dasselbe Repo mit verschiedenen Branches sind ausdrücklich erlaubt —
    # daher UNIQUE(project_id, url, branch) statt UNIQUE(url).
    branch = Column(String, nullable=True)
    # sha1 der normalisierten Repo-URL: mehrere Quellen teilen sich denselben
    # Bare-Mirror unter /repos/bare/<fingerprint>.git (ein 100-GB-Monorepo liegt
    # damit einmal auf Platte, egal wie viele Branches eingebunden sind).
    repo_fingerprint = Column(String, nullable=True, index=True)
    # NF-004: Wiederaufsetzpunkt eines abgebrochenen Syncs
    # {"last_commit": "...", "last_path": "...", "phase": "parse"}
    sync_cursor = Column(JSON, nullable=True)
    # Frei editierbare Fachwissen-Notiz zu dieser Quelle (z.B. Kunden-Jargon wie
    # "diese Confluence-Seiten heißen bei uns Schlüsselbeschreibungen und
    # bedeuten ..."). Fließt bei Chat-Anfragen in dieser Quelle/diesem Projekt
    # als vertrauenswürdiger Text in den System-Prompt ein (siehe
    # backend/services/source_context.py) — kein RAG-Chunk, wird nicht embeddet.
    context_note = Column(Text, nullable=True)
    # Embedding-Modell, mit dem diese Quelle indiziert wird. NULL bei alten
    # Quellen bedeutet den Deployment-Default (OLLAMA_EMBED_MODEL).
    embedding_model = Column(String, nullable=True)
    # O-177: exact project/source scope used by a cross-source run.
    scope_json = Column(JSON, nullable=True)
    # Favicon der angebundenen Instanz, beim Sync geladen (parser/connectors/instance_icon.py):
    # {"data_url": "data:image/png;base64,…" | None, "origin": "https://jira.example", "checked_at": ISO-Zeit}.
    # Codena liefert keine Herstellerlogos aus; ohne Favicon zeigt das Frontend sein eigenes Symbol.
    instance_icon = Column(JSON, nullable=True)

    # passive_deletes=True: project_id/team_id tragen bereits ondelete="CASCADE"
    # in der DB (siehe oben). Ohne dieses Flag laedt SQLAlchemy beim Loeschen
    # eines Project/Team stattdessen die abhaengigen KnowledgeSource-Zeilen und
    # setzt project_id/team_id per UPDATE auf NULL statt die DB-CASCADE greifen
    # zu lassen — project_id ist nullable, das UPDATE gelingt lautlos und
    # hinterlaesst eine verwaiste Quelle (gefunden bei AP-9, delete_project()).
    project = relationship("Project", backref=backref("knowledge_sources", passive_deletes=True))
    team = relationship("Team", backref=backref("knowledge_sources", passive_deletes=True))

    __table_args__ = (
        UniqueConstraint(
            "project_id", "url", "branch", name="uq_knowledge_sources_project_url_branch"
        ),
    )


class DocumentChunk(Base):
    __tablename__ = "document_chunks"
    id = Column(Integer, primary_key=True, index=True)
    project_id = Column(Integer, ForeignKey("projects.id", ondelete="CASCADE"), nullable=True)
    source_id = Column(
        Integer, ForeignKey("knowledge_sources.id", ondelete="CASCADE"), nullable=True
    )
    file_path = Column(String, index=True)
    content = Column(EncryptedString)
    start_line = Column(Integer)
    end_line = Column(Integer)
    metadata_json = Column(JSON)  # Store symbols, language, etc.
    # Deliberately unbounded: the serving model determines the vector length.
    # Every retrieval query filters ``embedding_dimension`` before calculating
    # a distance, so vectors from different spaces are never compared.
    embedding = Column(Vector)
    embedding_dimension = Column(Integer, nullable=True, index=True)
    # Persistiert neben dem Vektor, welchem Modell er entstammt. Das verhindert,
    # dass semantisch inkompatible Modelle trotz gleicher Dimension vermischt
    # werden. NULL bei Altbeständen wird als Deployment-Default behandelt.
    embedding_model = Column(String, nullable=True)
    # Schattenvektor beim Modellwechsel (EmbeddingMigration): Der neue Vektor entsteht hier, während die Suche
    # noch den alten nutzt; das Umschalten tauscht beide in einer Transaktion. Danach liegt hier der alte Vektor
    # für die Rücknahme, bis er aufgeräumt wird.
    embedding_next = Column(Vector, nullable=True)
    embedding_next_model = Column(String, nullable=True)
    # O-180: fingerprint and revision used to decide whether link candidates
    # need to be recalculated after an incremental source sync.
    content_hash = Column(String(64), nullable=True, index=True)
    link_revision = Column(Integer, nullable=False, server_default="0")

    # passive_deletes=True: siehe Begruendung bei KnowledgeSource.project oben,
    # derselbe Mechanismus wuerde sonst beim Loeschen eines Projekts/einer
    # Wissensquelle die Embeddings verwaist statt kaskadierend geloescht lassen.
    project = relationship("Project", backref=backref("document_chunks", passive_deletes=True))
    knowledge_source = relationship(
        "KnowledgeSource", backref=backref("document_chunks", passive_deletes=True)
    )

    # Beide Indizes stehen so schon in der Baseline-Migration. Sie gehören
    # trotzdem hierher: was das ORM nicht kennt, will `alembic revision
    # --autogenerate` beim nächsten Mal löschen — und ein stillschweigend
    # entfernter HNSW-Index degradiert die Suche zum Full Scan, ohne Fehler.
    __table_args__ = (Index("ix_document_chunks_project_file", "project_id", "file_path"),)


@event.listens_for(DocumentChunk.embedding, "set")
def _set_embedding_dimension(target, value, oldvalue, initiator):
    target.embedding_dimension = len(value) if value is not None else None


class ChatSession(Base):
    __tablename__ = "chat_sessions"
    id = Column(Integer, primary_key=True, index=True)
    uuid = Column(UUID(as_uuid=True), default=uuid.uuid4, unique=True, index=True)
    title = Column(String)
    project_id = Column(Integer, ForeignKey("projects.id", ondelete="CASCADE"), nullable=True)
    source_id = Column(
        Integer, ForeignKey("knowledge_sources.id", ondelete="CASCADE"), nullable=True
    )
    owner_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    is_public = Column(Boolean, default=False, nullable=False)
    is_pinned = Column(Boolean, default=False, nullable=False, server_default="false")
    # Anfrage einem Thema (Paket) zuordnen (DRV M2/A3).
    topic_id = Column(Integer, ForeignKey("topics.id", ondelete="SET NULL"), nullable=True)
    snapshot_json = Column(
        JSON, nullable=True
    )  # workspace/panel content-nav state, see buildWorkspaceSnapshot (frontend)
    # Verdichteter älterer Gesprächsverlauf (Compacting) und die letzte Nachricht, die er abdeckt.
    context_summary = Column(EncryptedString, nullable=True)
    context_summary_upto_id = Column(Integer, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    messages = relationship("ChatMessage", back_populates="session", cascade="all, delete-orphan")
    project = relationship("Project")
    source = relationship("KnowledgeSource")
    owner = relationship("User")


class ChatMessage(Base):
    __tablename__ = "chat_messages"
    id = Column(Integer, primary_key=True, index=True)
    session_id = Column(Integer, ForeignKey("chat_sessions.id", ondelete="CASCADE"))
    role = Column(String)  # user, assistant
    content = Column(EncryptedString)
    sources_json = Column(JSON, nullable=True)
    metadata_json = Column(JSON, nullable=True)
    feedback = Column(String, nullable=True)  # 'up' | 'down' | null, assistant messages only
    # Anhänge einer Frage als JSON-Liste [{name, content}], verschlüsselt wie der Nachrichtentext.
    attachments = Column(EncryptedString, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    session = relationship("ChatSession", back_populates="messages")


class ChatLinkFeedbackSignal(Base):
    """Auditierbares Downvote-Signal für einen aus einer Chat-Antwort zitierten Link.

    ``link_type``/``link_id`` sind absichtlich ein generischer Verweis: Ein Signal
    kann sowohl einen EntityDocLink als auch einen KnowledgeLink betreffen. Beim
    Zurücknehmen eines Downvotes bleibt der Datensatz für die Nachvollziehbarkeit
    erhalten, zählt aber ab ``revoked_at`` nicht mehr zur Eskalationsregel.
    """

    __tablename__ = "chat_link_feedback_signals"
    id = Column(Integer, primary_key=True, index=True)
    chat_message_id = Column(
        Integer, ForeignKey("chat_messages.id", ondelete="CASCADE"), nullable=False, index=True
    )
    chat_session_id = Column(
        Integer, ForeignKey("chat_sessions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id = Column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    link_type = Column(String(30), nullable=False)  # 'entity_doc' | 'knowledge'
    link_id = Column(Integer, nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    revoked_at = Column(DateTime(timezone=True), nullable=True)

    message = relationship("ChatMessage", backref="link_feedback_signals")
    session = relationship("ChatSession")
    user = relationship("User")

    __table_args__ = (
        UniqueConstraint(
            "chat_message_id", "link_type", "link_id", name="uq_chat_link_feedback_signal"
        ),
        Index("ix_chat_link_feedback_active", "link_type", "link_id", "revoked_at", "created_at"),
    )


class ChatFeedbackDiagnosticSettings(Base):
    """Deployment-weit gültiges, explizites Admin-Opt-in für O-088."""

    __tablename__ = "chat_feedback_diagnostic_settings"
    id = Column(Integer, primary_key=True)
    collection_enabled = Column(Boolean, nullable=False, default=False, server_default="false")
    support_export_enabled = Column(Boolean, nullable=False, default=False, server_default="false")
    retention_days = Column(Integer, nullable=False, default=90, server_default="90")
    updated_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    updated_by = relationship("User")


class AISettings(Base):
    """Deployment-wide AI profile, editable by administrators in the UI.

    The worker reads this row directly from the shared database, so changing an
    endpoint or model does not require changing an environment variable or
    restarting a container. API keys use the same at-rest encryption as source
    tokens and document content.
    """

    __tablename__ = "ai_settings"
    id = Column(Integer, primary_key=True)
    llm_provider = Column(String(32), nullable=False, server_default="ollama")
    llm_model = Column(String, nullable=False, server_default="disabled")
    llm_base_url = Column(String, nullable=True)
    llm_api_key = Column(EncryptedCredential, nullable=True)
    embedding_provider = Column(String(32), nullable=False, server_default="ollama")
    embedding_model = Column(String, nullable=False, server_default="bge-m3")
    embedding_base_url = Column(String, nullable=True)
    embedding_api_key = Column(EncryptedCredential, nullable=True)
    embedding_dimension = Column(Integer, nullable=False, server_default="1024")
    embedding_context_length = Column(Integer, nullable=False, server_default="8192")
    llm_context_length = Column(Integer, nullable=False, server_default="8192")
    updated_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())
    active_profile_id = Column(
        Integer, ForeignKey("ai_profiles.id", ondelete="SET NULL"), nullable=True
    )
    active_embedding_profile_id = Column(
        Integer, ForeignKey("embedding_profiles.id", ondelete="SET NULL"), nullable=True
    )

    updated_by = relationship("User")
    active_profile = relationship("AIProfile", foreign_keys=[active_profile_id])
    active_embedding_profile = relationship(
        "EmbeddingProfile", foreign_keys=[active_embedding_profile_id]
    )


class CorporateBranding(Base):
    """Kundenbranding an festen Plätzen (Login, Sidebar, Browsertitel) und eine Akzentfarbe.

    Genau eine Zeile (id = 1). Logos liegen als geprüfte PNG-Bytes in der Datenbank, damit
    Backups und Offline-Installationen sie ohne zusätzliches Volume mitnehmen. `revision`
    steigt bei jeder Änderung und hängt als Cache-Schlüssel an den Logo-URLs.
    """

    __tablename__ = "corporate_branding"
    id = Column(Integer, primary_key=True)
    customer_name = Column(String(60), nullable=True)
    accent_color = Column(String(7), nullable=True)
    login_notice = Column(String(280), nullable=True)
    imprint_url = Column(String(500), nullable=True)
    privacy_url = Column(String(500), nullable=True)
    support_url = Column(String(500), nullable=True)
    logo_light = Column(LargeBinary, nullable=True)
    logo_dark = Column(LargeBinary, nullable=True)
    revision = Column(Integer, nullable=False, default=1, server_default="1")
    updated_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class LicenseState(Base):
    """Eingespielte Lizenzdatei und die höchste je gesehene Uhrzeit (genau eine Zeile, id = 1).

    Bewertung und Zeitzeugen: `codena_models/licensing.py` und `license_state.py`.
    """

    __tablename__ = "license_state"
    id = Column(Integer, primary_key=True)
    license_text = Column(Text, nullable=True)
    installed_at = Column(DateTime(timezone=True), nullable=True)
    installed_by_user_id = Column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    clock_high_water = Column(DateTime(timezone=True), nullable=True)


class AIProfile(Base):
    """Server-side inference profile; secrets never leave the API service."""

    __tablename__ = "ai_profiles"
    id = Column(Integer, primary_key=True)
    name = Column(String(120), nullable=False)
    kind = Column(String(32), nullable=False)  # local | remote | cloud
    provider = Column(String(32), nullable=False)
    protocol = Column(String(32), nullable=False)
    llm_model = Column(String, nullable=False)
    llm_base_url = Column(String, nullable=True)
    llm_path = Column(String, nullable=True)
    llm_api_key = Column(EncryptedCredential, nullable=True)
    embedding_provider = Column(String(32), nullable=False, server_default="ollama")
    embedding_model = Column(String, nullable=False, server_default="bge-m3")
    embedding_base_url = Column(String, nullable=True)
    embedding_path = Column(String, nullable=True)
    embedding_api_key = Column(EncryptedCredential, nullable=True)
    embedding_dimension = Column(Integer, nullable=False, server_default="1024")
    embedding_context_length = Column(Integer, nullable=False, server_default="8192")
    llm_context_length = Column(Integer, nullable=False, server_default="8192")
    # Parallel requests the LLM endpoint accepts; NULL keeps the global default.
    llm_max_concurrency = Column(Integer, nullable=True)
    # Default sampling temperature when a chat request does not set one.
    llm_temperature = Column(Float, nullable=True)
    # Name des vom Deployer verwalteten Containers (nur lokale Deployments), sonst NULL.
    deployment_name = Column(String(64), nullable=True)
    # Zuletzt geprüfte Fähigkeiten des Modells (services/profile_capabilities.py); NULL = nie geprüft.
    capabilities_json = Column(JSON, nullable=True)
    is_system = Column(Boolean, nullable=False, default=False, server_default="false")
    created_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class EmbeddingProfile(Base):
    """Independent embedding endpoint used by imports and retrieval."""

    __tablename__ = "embedding_profiles"
    id = Column(Integer, primary_key=True)
    name = Column(String(120), nullable=False)
    provider = Column(String(32), nullable=False, server_default="ollama")
    model = Column(String, nullable=False)
    base_url = Column(String, nullable=False)
    path = Column(String, nullable=False, server_default="/api/embed")
    api_key = Column(EncryptedCredential, nullable=True)
    dimension = Column(Integer, nullable=False, server_default="1024")
    context_length = Column(Integer, nullable=False, server_default="8192")
    deployment_name = Column(String(64), nullable=True)
    is_system = Column(Boolean, nullable=False, default=False, server_default="false")
    created_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class EmbeddingMigration(Base):
    """Wechsel des Embedding-Modells eines Projekts: Schattenvektoren aufbauen, prüfen, umschalten, aufräumen.

    Zustände: embedding → ready → switched → cleaned; daneben failed, cancelled und rolled_back. Höchstens eine
    nicht abgeschlossene Migration je Projekt.
    """

    __tablename__ = "embedding_migrations"
    id = Column(Integer, primary_key=True)
    project_id = Column(
        Integer, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    profile_id = Column(
        Integer, ForeignKey("embedding_profiles.id", ondelete="SET NULL"), nullable=True
    )
    target_model = Column(String, nullable=False)
    target_dimension = Column(Integer, nullable=True)
    previous_model = Column(String, nullable=True)
    status = Column(String(32), nullable=False, server_default="embedding")
    total = Column(Integer, nullable=False, server_default="0", default=0)
    done = Column(Integer, nullable=False, server_default="0", default=0)
    failed = Column(Integer, nullable=False, server_default="0", default=0)
    error = Column(Text, nullable=True)
    celery_task_id = Column(String(255), nullable=True)
    created_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())
    switched_at = Column(DateTime(timezone=True), nullable=True)


class ChatFeedbackDiagnosticCase(Base):
    """Minimaler, lokaler Support-Fall aus einem bewusst erfassten Downvote."""

    __tablename__ = "chat_feedback_diagnostic_cases"
    id = Column(Integer, primary_key=True, index=True)
    chat_message_id = Column(
        Integer, ForeignKey("chat_messages.id", ondelete="CASCADE"), nullable=False, unique=True
    )
    project_id = Column(Integer, ForeignKey("projects.id", ondelete="SET NULL"), nullable=True)
    source_id = Column(
        Integer, ForeignKey("knowledge_sources.id", ondelete="SET NULL"), nullable=True
    )
    question = Column(EncryptedString, nullable=True)
    answer = Column(EncryptedString, nullable=False)
    sources_json = Column(JSON, nullable=True)
    model = Column(String, nullable=True)
    provider = Column(String, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    message = relationship("ChatMessage")
    project = relationship("Project")
    source = relationship("KnowledgeSource")


class MCPToolAuditLog(Base):
    """Data-minimal audit entry for one executed MCP tool call.

    Tool results are intentionally excluded because they may contain large or
    external content and remain traceable through the chat turn itself.
    """

    __tablename__ = "mcp_tool_audit_logs"
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    chat_session_id = Column(
        Integer, ForeignKey("chat_sessions.id", ondelete="SET NULL"), nullable=True, index=True
    )
    chat_message_id = Column(
        Integer, ForeignKey("chat_messages.id", ondelete="SET NULL"), nullable=True, index=True
    )
    project_id = Column(
        Integer, ForeignKey("projects.id", ondelete="SET NULL"), nullable=True, index=True
    )
    knowledge_source_id = Column(
        Integer, ForeignKey("knowledge_sources.id", ondelete="SET NULL"), nullable=True, index=True
    )
    server_name = Column(String(120), nullable=False)
    tool_name = Column(String(200), nullable=False)
    arguments_json = Column(JSON, nullable=False)
    status = Column(String(20), nullable=False)  # "success" or "error"
    error_message = Column(String(1000), nullable=True)
    duration_ms = Column(Integer, nullable=False, default=0)
    result_payload_bytes = Column(Integer, nullable=True)
    result_truncated = Column(Boolean, nullable=True)
    index_revision = Column(String(64), nullable=True)
    trace_id = Column(String(128), nullable=True)
    created_at = Column(
        DateTime(timezone=True), server_default=func.now(), nullable=False, index=True
    )

    user = relationship("User")
    chat_session = relationship("ChatSession")
    chat_message = relationship("ChatMessage")
    project = relationship("Project")
    knowledge_source = relationship("KnowledgeSource")


class CodeEntity(Base):
    """
    Ein geparstes COBOL-Objekt. Die Hierarchie Programm→Section→Paragraph bzw.
    Programm→DataItem wird über parent_id abgebildet (F-030).
    """

    __tablename__ = "code_entities"
    id = Column(Integer, primary_key=True, index=True)
    project_id = Column(
        Integer, ForeignKey("projects.id", ondelete="CASCADE"), nullable=True, index=True
    )
    source_id = Column(
        Integer, ForeignKey("knowledge_sources.id", ondelete="CASCADE"), nullable=True, index=True
    )
    file_path = Column(String, index=True)
    name = Column(String, index=True)
    # 'program'|'copybook'|'section'|'paragraph'|'data_item'|'file_fd'|'sql_table'|'sql_block'|'entry'
    # v2 zusätzlich: 'jcl_job'|'jcl_step'
    type = Column(String, index=True)
    parent_id = Column(
        Integer, ForeignKey("code_entities.id", ondelete="CASCADE"), nullable=True, index=True
    )
    # Stabiler Schlüssel für Deep-Links: 'XAAOA.MAIN-SECTION.INIT-PARA'
    qualified_name = Column(String, nullable=True)
    # O-150: dieselbe Quelle kann mehrere bestätigte Buildvarianten tragen;
    # ihre gleichnamigen Artefakte dürfen sich nicht gegenseitig überschreiben.
    variant_key = Column(String(64), nullable=False, server_default="default", index=True)
    start_line = Column(Integer, nullable=True)
    end_line = Column(Integer, nullable=True)
    # PIC-Klausel, Level, OCCURS/REDEFINES, SQL-Statement-Typ, Format (fixed/free)
    meta_json = Column(JSON, nullable=True)
    # Inkrementalität: unveränderte Datei → Entities/Kanten nicht neu schreiben
    content_hash = Column(String(64), nullable=True)
    # O-180: incremented when the entity content changes. The link builder uses
    # this together with the entity hash to keep link decisions reproducible.
    link_revision = Column(Integer, nullable=False, server_default="0")
    # Model used for the persisted entity-side retrieval embedding during the
    # last link run. Entities do not store a vector yet, but the model belongs
    # to the entity-side link state and must be auditable.
    embedding_model = Column(String, nullable=True)

    children = relationship(
        "CodeEntity",
        backref=backref("parent", remote_side=[id]),
        cascade="all, delete-orphan",
    )

    __table_args__ = (
        UniqueConstraint(
            "source_id",
            "variant_key",
            "file_path",
            "qualified_name",
            name="uq_code_entities_source_variant_file_qname",
        ),
        Index("ix_code_entities_source_type", "source_id", "type"),
    )


EDGE_DIRECTION_DIRECTED = "directed"
EDGE_DIRECTION_UNDIRECTED = "undirected"
EDGE_DIRECTION_BIDIRECTIONAL = "bidirectional"
VALID_EDGE_DIRECTIONS = frozenset(
    {EDGE_DIRECTION_DIRECTED, EDGE_DIRECTION_UNDIRECTED, EDGE_DIRECTION_BIDIRECTIONAL}
)


class CodeEdge(Base):
    """
    Gerichtete Beziehung zwischen zwei COBOL-Objekten (F-032).

    dst_name ist IMMER gesetzt, auch bei aufgelösten Kanten: beim inkrementellen
    Sync wird Programm A vor Programm B geparst, der CALL 'B' aus A ist zunächst
    unresolved. Sobald B da ist, löst ein Nachlauf-Pass die offenen Kanten über
    dst_name auf — ohne Reparse. Genau das macht die Monorepo-Ingestion
    wiederaufsetzbar (NF-004).
    """

    __tablename__ = "code_edges"
    id = Column(Integer, primary_key=True, index=True)
    project_id = Column(
        Integer, ForeignKey("projects.id", ondelete="CASCADE"), nullable=True, index=True
    )
    source_id = Column(
        Integer, ForeignKey("knowledge_sources.id", ondelete="CASCADE"), nullable=True, index=True
    )
    src_entity_id = Column(
        Integer, ForeignKey("code_entities.id", ondelete="CASCADE"), nullable=False, index=True
    )
    dst_entity_id = Column(
        Integer, ForeignKey("code_entities.id", ondelete="CASCADE"), nullable=True, index=True
    )
    dst_name = Column(String, nullable=False, index=True)
    # v1: CALL | PERFORM | GOTO | COPY | DEFINES | USES | READS | WRITES — v2: EXECUTES
    type = Column(String, nullable=False, index=True)
    # 'resolved' | 'unresolved' | 'dynamic'
    resolution = Column(String, nullable=False, server_default="unresolved")
    # Programmlokale Kantenarten (PERFORM/GO TO/USES) dürfen NUR innerhalb ihres
    # Programms aufgelöst werden: Paragraphennamen wie INIT-PARA existieren in
    # hunderten Programmen. Der Nachlauf-Pass filtert darüber, sonst entsteht ein
    # falsch verdrahteter Call-Graph (siehe docs/ENTSCHEIDUNGEN.md, E-1).
    scope_entity_id = Column(
        Integer, ForeignKey("code_entities.id", ondelete="CASCADE"), nullable=True, index=True
    )
    src_start_line = Column(Integer, nullable=False, server_default="0")
    src_end_line = Column(Integer, nullable=False, server_default="0")
    variant_key = Column(String(64), nullable=False, server_default="default", index=True)
    meta_json = Column(JSON, nullable=True)  # z.B. {"thru": "END-PARA"}, {"replacing": [...]}

    src_entity = relationship("CodeEntity", foreign_keys=[src_entity_id])
    dst_entity = relationship("CodeEntity", foreign_keys=[dst_entity_id])

    @property
    def direction(self) -> str:
        """Deterministische Standard-Richtung für Code-Kanten (O-264).
        Code-Kanten (CALL, EXTENDS, IMPLEMENTS, READS, WRITES etc.) sind
        immer gerichtet von src_entity nach dst_entity.
        """
        return EDGE_DIRECTION_DIRECTED

    __table_args__ = (
        Index("ix_code_edges_src_type", "src_entity_id", "type"),
        Index("ix_code_edges_dst_type", "dst_entity_id", "type"),
        Index("ix_code_edges_dstname", "source_id", "dst_name"),
        Index("ix_code_edges_scope_name", "scope_entity_id", "dst_name"),
        Index(
            "ix_code_edges_unresolved_project_name",
            "project_id",
            func.lower(dst_name),
            "id",
            postgresql_where=dst_entity_id.is_(None) & resolution.in_(("unresolved", "dynamic")),
        ),
    )


class CodeFileEdge(Base):
    """
    Grundgerüst der Graph-Übersicht: die gewichtigsten Dateikanten eines Projekts.

    Abgeleitete Daten: am Ende jedes Syncs je Projekt aus code_edges neu berechnet
    (codena_models.code_file_edges.rebuild_code_file_edges), nie einzeln gepflegt.
    Gespeichert wird nur das Grundgerüst; Grad und Gesamtzahl tragen die Zeilen mit,
    die übrigen Kanten lädt das Frontend bei Bedarf aus code_edges nach.
    """

    __tablename__ = "code_file_edges"
    id = Column(Integer, primary_key=True)
    project_id = Column(Integer, ForeignKey("projects.id", ondelete="CASCADE"), nullable=True)
    src_project_id = Column(Integer, nullable=True)
    src_source_id = Column(
        Integer, ForeignKey("knowledge_sources.id", ondelete="CASCADE"), nullable=True
    )
    src_file_path = Column(String, nullable=False)
    dst_project_id = Column(Integer, nullable=True)
    dst_source_id = Column(
        Integer, ForeignKey("knowledge_sources.id", ondelete="CASCADE"), nullable=True
    )
    dst_file_path = Column(String, nullable=False)
    edge_count = Column(Integer, nullable=False)
    edge_types = Column(JSON, nullable=False)
    sample_edge_ids = Column(JSON, nullable=False)
    # Stärkste Beziehungsrolle laut LanguageProfile: 3 Kontrollfluss/Einbindung … 0 nur Import.
    priority = Column(Integer, nullable=False)
    # Dateikanten von Quell- und Zieldatei im vollständigen Graphen (echter Grad).
    src_degree = Column(Integer, nullable=False)
    dst_degree = Column(Integer, nullable=False)
    # Alle Dateikanten des Projekts, auch die nicht gespeicherten.
    total_pairs = Column(Integer, nullable=False)

    __table_args__ = (Index("ix_code_file_edges_project", "project_id"),)


class CodeFileGroup(Base):
    """
    Gruppen-Knoten der Graph-Übersicht (codena_models.code_file_groups).

    Abgeleitete Daten wie code_file_edges, je Projekt neu berechnet. `group_key` ist nur innerhalb
    einer Berechnung stabil ("t<topic>", "c3", "c3.1"); `parent_key` bildet die Stufen.
    Topic-Gruppen tragen nur die topic_id, Name und Farbe kommen beim Lesen aus dem Topic.
    """

    __tablename__ = "code_file_groups"
    id = Column(Integer, primary_key=True)
    project_id = Column(Integer, ForeignKey("projects.id", ondelete="CASCADE"), nullable=True)
    group_key = Column(String, nullable=False)
    parent_key = Column(String, nullable=True)
    level = Column(Integer, nullable=False)
    kind = Column(String(20), nullable=False)  # community | topic
    topic_id = Column(Integer, ForeignKey("topics.id", ondelete="CASCADE"), nullable=True)
    label = Column(String, nullable=False)
    path_prefix = Column(String, nullable=False)
    central_file = Column(String, nullable=False)
    # Dateien der Gruppe einschließlich ihrer Untergruppen.
    file_count = Column(Integer, nullable=False)

    __table_args__ = (Index("ix_code_file_groups_project", "project_id"),)


class CodeFileGroupMember(Base):
    """Datei → feinste Gruppe (code_file_groups.group_key) eines Projekts."""

    __tablename__ = "code_file_group_members"
    id = Column(Integer, primary_key=True)
    project_id = Column(Integer, ForeignKey("projects.id", ondelete="CASCADE"), nullable=True)
    group_key = Column(String, nullable=False)
    file_project_id = Column(Integer, nullable=True)
    file_source_id = Column(
        Integer, ForeignKey("knowledge_sources.id", ondelete="CASCADE"), nullable=True
    )
    file_path = Column(String, nullable=False)

    __table_args__ = (
        Index("ix_code_file_group_members_project_group", "project_id", "group_key"),
        Index("ix_code_file_group_members_file", "file_source_id", "file_path"),
    )


class CodeGroupEdge(Base):
    """Gebündelte Code-Beziehungen zwischen zwei feinsten Gruppen eines Projekts (gerichtet)."""

    __tablename__ = "code_group_edges"
    id = Column(Integer, primary_key=True)
    project_id = Column(Integer, ForeignKey("projects.id", ondelete="CASCADE"), nullable=True)
    src_group_key = Column(String, nullable=False)
    dst_group_key = Column(String, nullable=False)
    edge_count = Column(Integer, nullable=False)
    file_edge_count = Column(Integer, nullable=False)
    edge_types = Column(JSON, nullable=False)

    __table_args__ = (Index("ix_code_group_edges_project", "project_id"),)


class EntityDocLink(Base):
    __tablename__ = "entity_doc_links"
    id = Column(Integer, primary_key=True, index=True)
    project_id = Column(Integer, ForeignKey("projects.id", ondelete="CASCADE"))
    entity_id = Column(Integer, ForeignKey("code_entities.id", ondelete="CASCADE"))
    chunk_id = Column(Integer, ForeignKey("document_chunks.id", ondelete="SET NULL"), nullable=True)
    doc_title = Column(String, nullable=True)
    doc_url = Column(String, nullable=True)
    source_type = Column(String, nullable=True)
    # Manuell gewählte Zeile innerhalb der Entity bzw. des Abschnitts (chunk_id); NULL = die ganze Einheit.
    entity_line = Column(Integer, nullable=True)
    doc_line = Column(Integer, nullable=True)
    score = Column(Float, nullable=True)
    link_type = Column(String, default="semantic")  # "semantic" | "manual"
    status = Column(String, default="pending", index=True)  # "pending" | "approved" | "rejected"
    context = Column(Text, nullable=True)  # LLM-Begründung oder manuelle Notiz
    created_by = Column(String, default="auto")  # "auto" | "user"
    reviewed_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    # O-180: snapshot of both link endpoints at recommendation time. Approved
    # and rejected decisions can therefore survive unrelated delta-syncs while
    # pending recommendations can be invalidated precisely.
    entity_content_hash = Column(String(64), nullable=True)
    chunk_content_hash = Column(String(64), nullable=True)
    embedding_model = Column(String, nullable=True)
    entity_link_revision = Column(Integer, nullable=True)
    chunk_link_revision = Column(Integer, nullable=True)

    __table_args__ = (
        UniqueConstraint("entity_id", "chunk_id", name="uq_entity_doc_links_entity_chunk"),
    )

    project = relationship("Project", backref="entity_doc_links")
    entity = relationship("CodeEntity", backref="doc_links")
    chunk = relationship("DocumentChunk", backref="entity_links")

    @property
    def direction(self) -> str:
        """Deterministische Standard-Richtung für Dokumentationskanten (O-264).
        EntityDocLink dokumentiert eine Code-Entity durch einen Dokumenten-Chunk.
        """
        return EDGE_DIRECTION_DIRECTED


class LinkBuilderDirtyItem(Base):
    """Coalesced work item for incremental entity/document link building."""

    __tablename__ = "link_builder_dirty_items"
    id = Column(Integer, primary_key=True, index=True)
    project_id = Column(
        Integer, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    entity_id = Column(
        Integer, ForeignKey("code_entities.id", ondelete="CASCADE"), nullable=True, index=True
    )
    chunk_id = Column(
        Integer, ForeignKey("document_chunks.id", ondelete="CASCADE"), nullable=True, index=True
    )
    reason = Column(String(40), nullable=False, server_default="content_changed")
    status = Column(String(20), nullable=False, server_default="pending", index=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    processed_at = Column(DateTime(timezone=True), nullable=True)

    project = relationship("Project")
    entity = relationship("CodeEntity")
    chunk = relationship("DocumentChunk")

    __table_args__ = (
        Index(
            "ix_link_builder_dirty_pending_scope",
            "project_id",
            "status",
            "entity_id",
            "chunk_id",
        ),
    )


class SourceScanFile(Base):
    """
    Datei-Journal je Wissensquelle — ersetzt die vier getrennten
    folder_/ifc_/dwg_/gaeb_scan_files-Tabellen des Templates.

    Dient gleichzeitig als:
      - Idempotenz-Journal für NF-004 ("Abbruch bei Datei n → Fortsetzung bei n+1")
      - Fehlerregister für F-029 (nicht parsebare Datei → Eintrag, kein Sync-Abbruch)
      - Datenquelle für den Datei-Zähler in F-014
    """

    __tablename__ = "source_scan_files"
    id = Column(Integer, primary_key=True, index=True)
    source_id = Column(
        Integer, ForeignKey("knowledge_sources.id", ondelete="CASCADE"), nullable=False, index=True
    )
    file_path = Column(String, nullable=False)
    content_hash = Column(String(32), nullable=False)
    # O-122: SHA-256 über Git-Revision, effektives Buildprofil, Parser-/
    # Grammatikstand und Copybook-Bibliotheken. Anders als content_hash löst
    # er daher auch ohne Textänderung gezielt einen Reparse aus.
    analysis_fingerprint = Column(String(64), nullable=True)
    # O-120: 'complete' | 'partial' | 'text_fallback' | 'skipped' | 'error'
    # (core.model.AnalysisStatus plus 'error' für DB-seitige Persistenzfehler,
    # siehe connectors/git.py::_save_document_chunks). Vor O-120 nur
    # 'ok'/'fallback_text'/'error', abgeleitet allein aus ParseResult.errors —
    # ignorierte die O-119-Diagnosen und unterschied nicht zwischen "Struktur
    # mit Einschränkungen" (jetzt 'partial') und "gar keine Struktur, nur
    # Volltext" (jetzt 'text_fallback', F-029). 'skipped' ist neu: eine Datei,
    # die nie beim Parser ankam (Binärformat/Größenlimit/kein UTF-8, siehe
    # GitConnector._record_skip) — vorher komplett unsichtbar (nur Sync-Log).
    parse_status = Column(String, nullable=True)
    parse_error = Column(Text, nullable=True)
    # O-242: Klassifikation und tatsächlich verwendetes Encoding für den
    # nachvollziehbaren Importbericht. Das Sprachlabel verspricht keinen
    # vorhandenen Strukturparser.
    language = Column(String(50), nullable=True)
    encoding = Column(String(50), nullable=True)
    # Größe und Änderungszeit (ns) beim letzten Einlesen: Folder-Scan überspringt das erneute Hashen,
    # solange beide unverändert sind.
    size_bytes = Column(BigInteger, nullable=True)
    mtime_ns = Column(BigInteger, nullable=True)
    # O-137: {pfad: content_hash} der beim letzten erfolgreichen Parsen
    # eindeutig aufgelösten, (transitiv) verwendeten Copybooks - ermöglicht
    # connectors/git.py eine präzise statt konservative (voller Bestand)
    # Fingerprint-Eingrenzung. NULL = noch kein Eintrag oder Nicht-COBOL,
    # dann bleibt es beim konservativen Verhalten.
    copybook_dependencies = Column(JSON, nullable=True)
    indexed_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    __table_args__ = (
        UniqueConstraint("source_id", "file_path", name="uq_source_scan_source_path"),
    )

    # passive_deletes=True: siehe Begruendung bei KnowledgeSource.project oben.
    # Ohne dieses Flag versucht SQLAlchemy beim Loeschen einer KnowledgeSource,
    # source_id hier per UPDATE auf NULL zu setzen statt die DB-CASCADE greifen
    # zu lassen — schlaegt fehl, weil source_id NOT NULL ist (IntegrityError beim
    # Loeschen jeder Quelle mit Scan-Journal, u.a. Git).
    knowledge_source = relationship(
        "KnowledgeSource", backref=backref("scan_files", passive_deletes=True)
    )


class KnowledgeLink(Base):
    __tablename__ = "knowledge_links"
    id = Column(Integer, primary_key=True, index=True)
    project_id = Column(
        Integer, ForeignKey("projects.id", ondelete="CASCADE"), nullable=True, index=True
    )

    source_a_type = Column(String(20), nullable=False)  # 'entity' | 'document'
    source_a_entity_id = Column(
        Integer, ForeignKey("code_entities.id", ondelete="CASCADE"), nullable=True
    )
    source_a_chunk_id = Column(
        Integer, ForeignKey("document_chunks.id", ondelete="CASCADE"), nullable=True
    )
    source_a_title = Column(Text, nullable=False)
    source_a_url = Column(Text, nullable=True)
    source_a_source_type = Column(String(50), nullable=True)  # 'Git', 'Confluence', 'Jira', 'Local'
    # Manuell gewählte Zeile innerhalb der Entity bzw. des Abschnitts; NULL = die ganze Einheit.
    source_a_line = Column(Integer, nullable=True)

    source_b_type = Column(String(20), nullable=False)  # 'entity' | 'document'
    source_b_entity_id = Column(
        Integer, ForeignKey("code_entities.id", ondelete="CASCADE"), nullable=True
    )
    source_b_chunk_id = Column(
        Integer, ForeignKey("document_chunks.id", ondelete="CASCADE"), nullable=True
    )
    source_b_title = Column(Text, nullable=False)
    source_b_url = Column(Text, nullable=True)
    source_b_source_type = Column(String(50), nullable=True)
    source_b_line = Column(Integer, nullable=True)

    score = Column(Float, nullable=True)
    link_type = Column(String(20), default="semantic")  # 'semantic', 'keyword', 'chat', 'manual'
    # O-264: Directionality of the relationship ('undirected' | 'directed' | 'bidirectional')
    # 'undirected': mutual semantic cross-reference without inherent flow.
    # 'directed': directed connection from source_a to source_b.
    # 'bidirectional': explicit two-way relation.
    direction = Column(
        String(20), default="undirected", nullable=False, server_default="undirected"
    )
    status = Column(String(20), default="pending", index=True)  # 'pending', 'approved', 'rejected'
    context = Column(Text, nullable=True)  # Why this link? (AI explanation)
    created_by = Column(String(50), default="auto")  # 'auto', 'user', 'chat'
    chat_session_id = Column(
        Integer, ForeignKey("chat_sessions.id", ondelete="SET NULL"), nullable=True
    )
    reviewed_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    source_a_entity = relationship("CodeEntity", foreign_keys=[source_a_entity_id])
    source_a_chunk = relationship("DocumentChunk", foreign_keys=[source_a_chunk_id])
    source_b_entity = relationship("CodeEntity", foreign_keys=[source_b_entity_id])
    source_b_chunk = relationship("DocumentChunk", foreign_keys=[source_b_chunk_id])
    chat_session = relationship("ChatSession")

    __table_args__ = (
        CheckConstraint(
            "direction IN ('directed', 'undirected', 'bidirectional')",
            name="ck_knowledge_links_direction",
        ),
    )


class LinkBuilderRun(Base):
    """
    A project-scoped link analysis, persisted regardless of outcome.
    """

    __tablename__ = "link_builder_runs"
    id = Column(Integer, primary_key=True, index=True)
    task_type = Column(String, nullable=False, index=True)  # "entity_links" | "knowledge_links"
    project_id = Column(
        Integer, ForeignKey("projects.id", ondelete="SET NULL"), index=True, nullable=True
    )
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    status = Column(
        String, default="pending", nullable=False
    )  # pending, running, completed, failed
    celery_task_id = Column(String(255), nullable=True)
    progress_message = Column(String, nullable=True)
    error_message = Column(Text, nullable=True)
    finished_at = Column(DateTime(timezone=True), nullable=True)
    links_created = Column(Integer, nullable=False, default=0)
    # Embedding space selected for this run; retained for audit/reproducibility.
    embedding_model = Column(String, nullable=True)
    # O-177: exact project/source scope used by a cross-source run.
    scope_json = Column(JSON, nullable=True)
    # Audit trail for privileged/global runs (O-178).
    triggered_by_user_id = Column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), index=True, nullable=True
    )


class DiagnosticsRun(Base):
    """
    One invocation of the diagnostics-bundle Celery task (triggered via the
    Settings > Logs "Generate Diagnostics Bundle" button). Same
    pending/running/completed/failed shape as LinkBuilderRun — a crash here must
    be as visible as the failure it's meant to help diagnose.
    """

    __tablename__ = "diagnostics_runs"
    id = Column(Integer, primary_key=True, index=True)
    triggered_by_user_id = Column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), index=True, nullable=True
    )
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    status = Column(
        String, default="pending", nullable=False
    )  # pending, running, completed, failed
    celery_task_id = Column(String(255), nullable=True)
    progress_message = Column(String, nullable=True)
    error_message = Column(Text, nullable=True)
    finished_at = Column(DateTime(timezone=True), nullable=True)
    bundle_path = Column(String, nullable=True)  # tar.gz path under the shared ./repos mount


class JobCenterDismissal(Base):
    """Admin dismissal of a completed entry without deleting its domain record."""

    __tablename__ = "job_center_dismissals"
    id = Column(Integer, primary_key=True, index=True)
    kind = Column(String, nullable=False)
    job_id = Column(Integer, nullable=False)
    dismissed_by_user_id = Column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    dismissed_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    __table_args__ = (UniqueConstraint("kind", "job_id", name="uq_job_center_dismissals_kind_job"),)
