"""
backend/api/schemas.py
=======================
Pydantic-Request-Schemas für alle API-Endpoints.

Alle Eingabe-Validierungsmodelle sind hier zentralisiert statt verteilt über
die Router-Dateien. Router-Module importieren nur was sie brauchen.
"""

from typing import List, Optional, Union, Dict, Any, Literal
from pydantic import BaseModel, Field


class RepoCreate(BaseModel):
    name: str
    url: str
    branch: str = "main"
    username: Optional[str] = None
    token: Optional[str] = None


class ProjectCreate(BaseModel):
    name: str
    description: Optional[str] = None
    team_id: Optional[int] = None
    color: Optional[str] = None


class ProjectUpdate(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    is_archived: Optional[bool] = None
    color: Optional[str] = None
    expose_code_analysis_globally: Optional[bool] = None


class ProjectMembershipCreate(BaseModel):
    user_id: int
    role: str = "member"


class ProjectMembershipRoleUpdate(BaseModel):
    role: str


class ProjectAccessRequestUpdate(BaseModel):
    status: str  # "approved" | "rejected"


class ProjectCompleteRequest(BaseModel):
    promote_source_ids: List[int] = []


class InsightCreate(BaseModel):
    title: str = Field(min_length=1, max_length=240)
    content: str = Field(min_length=1, max_length=32000)
    origin_kind: str
    evidence: List[Dict[str, Any]] = Field(min_length=1, max_length=50)


class InsightVerification(BaseModel):
    """Explicit confirmation avoids accidental approvals from a GET-like UI action."""

    confirm: bool
    expected_revision: int | None = Field(default=None, ge=1)
    expected_versions: List[Dict[str, Any]] | None = None


class InsightReview(BaseModel):
    action: Literal["revise", "reject"]
    expected_revision: int = Field(ge=1)
    title: str | None = Field(default=None, min_length=1, max_length=240)
    content: str | None = Field(default=None, min_length=1, max_length=32000)
    evidence: List[Dict[str, Any]] | None = Field(default=None, min_length=1, max_length=50)


class ChatAttachment(BaseModel):
    name: str
    content: str


class ChatRequest(BaseModel):
    message: str
    mode: Literal["normal", "evidence"] = "evidence"
    session_id: Optional[int] = None
    project_id: Optional[int] = None
    source_id: Optional[int] = None
    branch: str = "main"
    pinned_file: Optional[str] = None
    pinned_line: Optional[int] = None
    pinned_end_line: Optional[int] = None
    pinned_context: Optional[str] = None
    pinned_label: Optional[str] = None
    pinned_source_id: Optional[int] = None
    # Stable language-neutral CodeEntity focus; legacy clients may omit it.
    pinned_entity_id: Optional[int] = None
    # None: the profile's llm_temperature, else core.config.DEFAULT_CHAT_TEMPERATURE.
    temperature: Optional[float] = None
    system_prompt: Optional[str] = None
    llm_provider: Optional[str] = "ollama"
    llm_model: Optional[str] = None
    llm_api_key: Optional[str] = None
    llm_base_url: Optional[str] = None
    llm_profile_id: Optional[int] = None
    # Optionales Embedding-Modell des aktiven LLM-Profils. Fehlt es, verwendet
    # das Backend den Deployment-Default.
    embedding_model: Optional[str] = None
    metadata: Optional[dict] = None
    retry_of_message_id: Optional[int] = (
        None  # regenerate: replaces this assistant message instead of appending a new turn
    )
    # Bearbeiten: ersetzt den Text dieser (letzten) Nutzerfrage und ihre Antwort.
    edit_of_message_id: Optional[int] = None
    # Erneut beantworten: dieselbe gespeicherte Nutzerfrage, deren Antwort fehlschlug (keine Antwort gespeichert).
    rerun_of_question_id: Optional[int] = None
    # Filter der fokussierten Wissensquelle, z. B. {"state": "open", "assignee": ["Anna", "Ben"]}
    # (codena_models.document_filters); mehrere Werte eines Filters gelten mit „oder“.
    source_filters: Optional[Dict[str, Union[str, List[str]]]] = None
    # Themen (mit Unterthemen), auf die der Abruf beschränkt ist (services/topic_scope.py).
    topic_ids: Optional[List[int]] = Field(default=None, max_length=20)
    # Anhänge einer neuen oder bearbeiteten Frage (services/chat_attachments.py).
    attachments: Optional[list[ChatAttachment]] = None


class ChatSessionUpdate(BaseModel):
    title: Optional[str] = None
    is_pinned: Optional[bool] = None
    # Thema (Paket) der Anfrage; ausdrücklich null löst die Zuordnung.
    topic_id: Optional[int] = None


class ChatSessionCreate(BaseModel):
    """Manuell benannte Sitzung ohne Chat-Nachricht (O-038) -- Gegenstück zur
    impliziten Session-Erzeugung in POST /chat, die den Titel aus der ersten
    Nachricht ableitet. Deckt den Fall ab, dass ein Befund nur über mehrere
    Views (z.B. Graph + Code) entsteht, ohne den Chat je benutzt zu haben."""

    title: str
    project_id: Optional[int] = None
    source_id: Optional[int] = None
    snapshot: Optional[dict] = None


class ChatSnapshotUpdate(BaseModel):
    """Content-/Navigationsstate des Workspace (Panels, offene Dateien/Docs/Entities) — s. buildWorkspaceSnapshot im Frontend."""

    snapshot: dict


class ChatMessageFeedbackUpdate(BaseModel):
    feedback: Optional[str] = None  # 'up' | 'down' | null (null clears it)
    # Nur bei 'down': Grund aus FEEDBACK_REASONS und optionaler Freitext.
    reason: Optional[str] = None
    comment: Optional[str] = Field(default=None, max_length=500)


class ChatFollowUpRequest(BaseModel):
    llm_profile_id: Optional[int] = None


class ChatMessageViewActionUpdate(BaseModel):
    """Vom Client beobachtetes Ergebnis einer serverseitig abgeleiteten View-Aktion."""

    status: str


class ChatFeedbackDiagnosticSettingsUpdate(BaseModel):
    collection_enabled: bool
    support_export_enabled: bool = False
    retention_days: int = 90


class ConnectorTestRequest(BaseModel):
    """Verbindungstest für Git- und Wissensquellen-Connectoren."""

    # 'github' | 'bitbucket' | 'gitlab' | 'confluence' | 'jira' | 'gitlabissues' | 'asana' | 'openproject'
    type: str
    username: Optional[str] = None
    token: str
    url: Optional[str] = None
    # False nur als ausdrücklicher Opt-out für Server mit internem/selbst signiertem Zertifikat.
    verify_ssl: bool = True


class ConnectorReposRequest(BaseModel):
    type: str
    username: Optional[str] = None
    token: str
    url: Optional[str] = None  # Self-hosted Bitbucket/GitLab base URL
    verify_ssl: bool = True


class ConnectorBranchesRequest(BaseModel):
    type: str
    username: Optional[str] = None
    token: Optional[str] = None
    repo_name: str
    url: Optional[str] = None  # Self-hosted Bitbucket/GitLab base URL
    verify_ssl: bool = True


class KnowledgeSourceCreate(BaseModel):
    name: str
    type: str  # "Git" | "Confluence" | "Jira" | "WebDAV" | "FolderWatch" | "Local"
    url: Optional[str] = None
    username: Optional[str] = None
    token: Optional[str] = None
    project_id: Optional[int] = None
    spaces: Union[List[str], Dict[str, Any]] = []
    team_id: Optional[int] = None
    sync_interval_minutes: Optional[int] = (
        None  # Auto-Sync-Intervall; None → Server-Default (60), 0 → nur manuell
    )
    context_note: Optional[str] = (
        None  # Fachwissen-Notiz für den System-Prompt, siehe KnowledgeSource.context_note
    )
    embedding_model: Optional[str] = None


class FolderWatchCreate(BaseModel):
    name: str
    folder_path: str  # Absoluter Pfad innerhalb des Containers (z. B. /watched)
    project_id: Optional[int] = None
    team_id: Optional[int] = None
    sync_interval_minutes: Optional[int] = None
    embedding_model: Optional[str] = None


class GitSourceCreate(BaseModel):
    name: str
    url: str
    branch: Optional[str] = None
    username: Optional[str] = None
    token: Optional[str] = None
    project_id: Optional[int] = None
    team_id: Optional[int] = None
    sparse_paths: Optional[List[str]] = None
    sync_interval_minutes: Optional[int] = None
    embedding_model: Optional[str] = None


class KnowledgeSourceUpdate(BaseModel):
    # Beide Felder optional: der Endpunkt aktualisiert per model_dump(exclude_unset=True)
    # nur, was der Client tatsächlich mitschickt — sonst würde ein Speichern der
    # Kontext-Notiz allein das Sync-Intervall unbeabsichtigt auf den Default zurücksetzen.
    sync_interval_minutes: Optional[int] = (
        None  # 0 = nur manuell, sonst Auto-Sync-Intervall in Minuten
    )
    context_note: Optional[str] = (
        None  # Fachwissen-Notiz für den System-Prompt, siehe KnowledgeSource.context_note
    )
    embedding_model: Optional[str] = None


class EmbeddingReindexRequest(BaseModel):
    """Optional target model for an explicit, progress-tracked reindex."""

    embedding_model: Optional[str] = None


class LinkStatusUpdate(BaseModel):
    status: Optional[str] = None  # "approved" | "rejected"
    context: Optional[str] = (
        None  # Beschreibung, wie die Verknüpfung inhaltlich zusammenhängt (F-032-Erweiterung)
    )


class LlmReviewRequest(BaseModel):
    """Body für POST .../llm-review — welches LLM-Profil (Header-Dropdown im
    Link Manager) den Einzel-Link neu bewerten soll. Gleiche vier Felder wie
    ChatRequest.llm_*, hier separat statt geteilt, da der Rest von ChatRequest
    (message, session_id, ...) hier nicht zutrifft. Default "ollama" hält
    bestehende Aufrufer ohne Body funktionsfähig (Backend bleibt zustandslos —
    Regel 3 in CLAUDE.md: der API-Key kommt im Request, nie aus Serverstate)."""

    llm_provider: Optional[str] = "ollama"
    llm_model: Optional[str] = None
    llm_api_key: Optional[str] = None
    llm_base_url: Optional[str] = None
    llm_profile_id: Optional[int] = None


class ManualLinkCreate(BaseModel):
    entity_id: int
    doc_title: str
    doc_url: Optional[str] = None
    source_type: Optional[str] = None
    context: Optional[str] = None
    # Gewählter Dokumentabschnitt und optional eine Zeile darin bzw. in der Entity.
    chunk_id: Optional[int] = None
    entity_line: Optional[int] = Field(default=None, ge=1)
    doc_line: Optional[int] = Field(default=None, ge=1)


class ModelUpdateRequest(BaseModel):
    llm: str


class AISettingsUpdate(BaseModel):
    """Editable deployment-wide AI profile. Omitted keys remain unchanged."""

    llm_provider: Optional[str] = None
    llm_model: Optional[str] = None
    llm_base_url: Optional[str] = None
    llm_api_key: Optional[str] = None
    embedding_provider: Optional[str] = None
    embedding_model: Optional[str] = None
    embedding_base_url: Optional[str] = None
    embedding_api_key: Optional[str] = None
    embedding_dimension: Optional[int] = None
    embedding_context_length: Optional[int] = None
    llm_context_length: Optional[int] = None


class AIProfileCreate(BaseModel):
    name: str
    kind: str
    provider: str
    protocol: str
    llm_model: str
    llm_base_url: Optional[str] = None
    llm_path: Optional[str] = None
    llm_api_key: Optional[str] = None
    # Eingebettet wird über eigene Embedding-Profile; diese Felder sind nur der Rückfall ohne aktives
    # Embedding-Profil und deshalb optional.
    embedding_provider: str = "ollama"
    embedding_model: str = "bge-m3"
    embedding_base_url: Optional[str] = None
    embedding_path: Optional[str] = None
    embedding_api_key: Optional[str] = None
    embedding_dimension: int = 1024
    embedding_context_length: int = 8192
    llm_context_length: int = 8192
    llm_max_concurrency: Optional[int] = None
    llm_temperature: Optional[float] = None


class AIProfileUpdate(BaseModel):
    name: Optional[str] = None
    kind: Optional[str] = None
    provider: Optional[str] = None
    protocol: Optional[str] = None
    llm_model: Optional[str] = None
    llm_base_url: Optional[str] = None
    llm_path: Optional[str] = None
    llm_api_key: Optional[str] = None
    embedding_provider: Optional[str] = None
    embedding_model: Optional[str] = None
    embedding_base_url: Optional[str] = None
    embedding_path: Optional[str] = None
    embedding_api_key: Optional[str] = None
    embedding_dimension: Optional[int] = None
    embedding_context_length: Optional[int] = None
    llm_context_length: Optional[int] = None
    llm_max_concurrency: Optional[int] = None
    llm_temperature: Optional[float] = None


class LocalDeploymentCreate(BaseModel):
    """Lokales Deployment (Ollama, vLLM, llama.cpp) samt Profil, das darauf zeigt."""

    name: str  # Container-Kennung (a-z, 0-9, -)
    display_name: Optional[str] = None  # Profilname in der Oberfläche; Standard: name
    engine: str  # ollama | vllm | llamacpp
    model: str
    role: str = "chat"  # chat | embedding
    gpu: bool = False
    context_length: int = 8192
    tool_parser: Optional[str] = None
    # Nur Embedding: Dimension des Modells (die Datenbank erwartet 1024).
    dimension: int = 1024


class EmbeddingProfileCreate(BaseModel):
    name: str
    provider: str = "ollama"
    model: str
    base_url: str
    path: str = "/api/embed"
    api_key: Optional[str] = None
    dimension: int = 1024
    context_length: int = 8192


class EmbeddingProfileUpdate(BaseModel):
    name: Optional[str] = None
    provider: Optional[str] = None
    model: Optional[str] = None
    base_url: Optional[str] = None
    path: Optional[str] = None
    api_key: Optional[str] = None
    dimension: Optional[int] = None
    context_length: Optional[int] = None


class KnowledgeLinkCreate(BaseModel):
    source_a_type: str  # 'entity' | 'document'
    source_a_entity_id: Optional[int] = None
    source_a_chunk_id: Optional[int] = None
    source_a_title: str
    source_a_url: Optional[str] = None
    source_a_source_type: Optional[str] = None
    source_a_line: Optional[int] = Field(default=None, ge=1)

    source_b_type: str  # 'entity' | 'document'
    source_b_entity_id: Optional[int] = None
    source_b_chunk_id: Optional[int] = None
    source_b_title: str
    source_b_url: Optional[str] = None
    source_b_source_type: Optional[str] = None
    source_b_line: Optional[int] = Field(default=None, ge=1)

    link_type: Optional[str] = "manual"
    direction: Literal["directed", "undirected", "bidirectional"] = "undirected"
    status: Optional[str] = "approved"
    context: Optional[str] = None
    chat_session_id: Optional[int] = None


class KnowledgeLinkUpdate(BaseModel):
    status: Optional[str] = None  # "approved" | "rejected" | "pending"
    context: Optional[str] = None  # Beschreibung, wie die Verknüpfung inhaltlich zusammenhängt
    direction: Optional[Literal["directed", "undirected", "bidirectional"]] = None


class TopicCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: Optional[str] = None
    color: Optional[str] = "indigo"
    parent_id: Optional[int] = None


class TopicUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=200)
    description: Optional[str] = None
    color: Optional[str] = None
    # Ausdrücklich null gesetzt: Thema wird zur obersten Stufe.
    parent_id: Optional[int] = None


class TopicNodeAttach(BaseModel):
    node_type: str  # 'project' | 'repository' | 'entity' | 'document' | 'knowledge_source'
    # Bei 'document' darf 0 stehen, wenn node_meta source_id und file_path nennt (Webansicht).
    node_id: int
    node_label: str
    node_url: Optional[str] = None
    node_meta: Optional[dict] = None


class TopicNodeUpdate(BaseModel):
    include_children: bool
