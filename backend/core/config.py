"""
backend/core/config.py
=======================
Zentrale Konfiguration für den Codena-Backend-Service.

Alle Umgebungsvariablen und geteilten Konstanten sind hier definiert.
Router-Module importieren von hier statt aus main.py oder aus den Funktionen
heraus — so ist ein Modell-Wechsel oder URL-Änderung an einer Stelle erledigt.

Mutable State:
    current_llm_model ist absichtlich mutierbar, da der /model-info POST-Endpoint
    das aktive LLM im laufenden Betrieb über die UI umschalten kann.
    Diese Änderung gilt nur bis zum nächsten Neustart des Containers.
"""

import json
import os
from celery import Celery

# ── Logging ───────────────────────────────────────────────────────────────────

LOG_LEVEL: str = os.getenv("LOG_LEVEL", "INFO")


def _positive_int_env(name: str, default: int) -> int:
    try:
        return max(1, int(os.getenv(name, str(default))))
    except (TypeError, ValueError):
        return default


def _similarity_env(name: str, default: float) -> float:
    try:
        return min(0.99, max(0.0, float(os.getenv(name, str(default)))))
    except (TypeError, ValueError):
        return default


# Untergrenze der Kosinusähnlichkeit, ab der eine Textstelle nach Beschreibung ins Belegpaket darf (Textstellen-Treffer,
# Dokumentstellen). Gemessen mit bge-m3 (17.12.2026, MVS 3.8j DADSM): passende Stellen 0,58–0,69, Fragen ohne Bezug
# zum Bestand bis 0,51. Ein anderes Einbettungsmodell braucht einen eigenen Wert.
EVIDENCE_MIN_SIMILARITY: float = _similarity_env("CODENA_EVIDENCE_MIN_SIMILARITY", 0.55)

# MCP audit entries are retained for a bounded period so the audit table cannot
# grow without limit. Deployments can choose a stricter customer policy via env.
MCP_AUDIT_RETENTION_DAYS: int = _positive_int_env("MCP_AUDIT_RETENTION_DAYS", 90)
# Chat runs the evidence pack (symbols named in the question: source, callers, callees, data access) itself
# as the first tool step instead of waiting for the model to ask for it.
CHAT_EVIDENCE_PREFETCH: bool = os.getenv("CHAT_EVIDENCE_PREFETCH", "true").strip().lower() in {
    "1",
    "true",
    "yes",
    "on",
}
CHAT_EVIDENCE_CHARS: int = _positive_int_env("CHAT_EVIDENCE_CHARS", 6000)
MCP_ALLOWED_HOSTS: list[str] = [
    item.strip() for item in os.getenv("MCP_ALLOWED_HOSTS", "").split(",") if item.strip()
]
MCP_ALLOWED_ORIGINS: list[str] = [
    item.strip() for item in os.getenv("MCP_ALLOWED_ORIGINS", "").split(",") if item.strip()
]

# Canvas/worker rendering and database work have independent budgets. Raising
# the display cap must not multiply the delivered file edges without a bound.
KNOWLEDGE_GRAPH_OVERVIEW_MAX_NODES: int = _positive_int_env(
    "KNOWLEDGE_GRAPH_OVERVIEW_MAX_NODES", 10000
)
KNOWLEDGE_GRAPH_OVERVIEW_MAX_CODE_EDGES: int = _positive_int_env(
    "KNOWLEDGE_GRAPH_OVERVIEW_MAX_CODE_EDGES", 100000
)

# ── Ollama ────────────────────────────────────────────────────────────────────

# Der Standard-Stack hat keinen LLM-Container mehr. Ein per Umgebung gesetzter Endpunkt (oder der
# Legacy-Ollama-Dienst) legt beim ersten Start weiterhin ein Bootstrap-Profil an; ohne beides
# gibt es kein Profil, bis ein Admin unter Einstellungen > KI eines anlegt.
LEGACY_OLLAMA_SERVICE: bool = os.getenv("LEGACY_OLLAMA_SERVICE", "false").lower() in ("1", "true")
BOOTSTRAP_LLM_ENDPOINT: bool = (
    bool(os.getenv("LLM_BASE_URL") or os.getenv("OLLAMA_BASE_URL")) or LEGACY_OLLAMA_SERVICE
)
BOOTSTRAP_LLM_PROVIDER = os.getenv("LLM_PROVIDER", "ollama").lower()
BOOTSTRAP_LLM_URL = (
    os.getenv("LLM_BASE_URL") or os.getenv("OLLAMA_BASE_URL") or "http://ollama:11434"
)
BOOTSTRAP_LLM_KEY = os.getenv("LLM_API_KEY") or os.getenv("OLLAMA_API_KEY", "")
BOOTSTRAP_EMBEDDING_ENDPOINT: bool = (
    bool(os.getenv("EMBEDDING_BASE_URL"))
    or bool(os.getenv("OLLAMA_BASE_URL"))
    or LEGACY_OLLAMA_SERVICE
)
# Deployer-Dienst (startet lokale LLM-Container); siehe deployer/ und docs/ENTSCHEIDUNGEN.md E-12.
# Aus, solange der Betreiber den Deployer nicht ausdrücklich zuschaltet (Compose-Profil `deployer` plus
# DEPLOYER_ENABLED=true). Ausgeschaltet fragt das Backend ihn nie an und die Oberfläche blendet ihn aus.
DEPLOYER_ENABLED: bool = os.getenv("DEPLOYER_ENABLED", "false").lower() in ("1", "true", "yes")
DEPLOYER_URL: str = os.getenv("DEPLOYER_URL", "http://deployer:9000").rstrip("/")
DEPLOYER_TOKEN: str = os.getenv("DEPLOYER_TOKEN", "")

OLLAMA_BASE_URL: str = os.getenv("OLLAMA_BASE_URL") or "http://ollama:11434"
OLLAMA_API_KEY: str = os.getenv("OLLAMA_API_KEY", "")
# OLLAMA_BASE_URL und OLLAMA_API_KEY spiegeln nach dem Aktivieren eines Profils dessen Adresse und Schlüssel,
# auch bei einem Cloud-Profil. Die Werte aus der Umgebung bleiben hier unverändert erhalten.
ENV_OLLAMA_BASE_URL: str = OLLAMA_BASE_URL.rstrip("/")
ENV_OLLAMA_API_KEY: str = OLLAMA_API_KEY
# Runtime metadata for the active server-side profile.  The legacy names above
# remain because many call sites still consume them, but they can now point to
# an Ollama-native or OpenAI-compatible endpoint.
ACTIVE_LLM_PROTOCOL: str = "ollama"
ACTIVE_LLM_PROVIDER: str = "ollama"
ACTIVE_LLM_PATH: str = "/api/chat"
ACTIVE_LLM_TEMPERATURE: float | None = None
# Chat-Antworten (Agent und Standard-RAG), wenn weder Anfrage noch Profil eine
# Temperatur setzen. Niedrig für reproduzierbare Recherche und belegte Antworten,
# nicht 0: nahezu deterministisches Sampling führt bei manchen Modellen zu
# Wiederholungsschleifen. Modelle mit Herstellervorgabe (Qwen3: 0.6) bekommen
# ihren Wert über AIProfile.llm_temperature.
DEFAULT_CHAT_TEMPERATURE: float = 0.2
ACTIVE_LLM_MAX_CONCURRENCY: int | None = None
OLLAMA_EMBED_MODEL: str = os.getenv("OLLAMA_EMBED_MODEL", "bge-m3")
# Embeddings may be served separately from chat by a managed Ollama/OpenAI API.
EMBEDDING_BASE_URL: str = (os.getenv("EMBEDDING_BASE_URL") or OLLAMA_BASE_URL).rstrip("/")
EMBEDDING_API_KEY: str = os.getenv("EMBEDDING_API_KEY", OLLAMA_API_KEY)
EMBEDDING_PROVIDER: str = os.getenv("EMBEDDING_PROVIDER", "ollama").lower()
# Must stay in sync with the pgvector column and parser/core/config.py.
EMBEDDING_DIMENSION: int = 1024

# O-168: ohne explizites num_ctx fällt Ollama auf sein eingebautes Default-
# Kontextfenster zurück (deutlich kleiner als das, was mistral-nemo & Co.
# eigentlich könnten) und kürzt bei Überlauf **stillschweigend von vorne** --
# System-Prompt, abgerufenes Wissen und frühe Agent-Werkzeugergebnisse können
# so unbemerkt rausfallen. 8192 ist ein bewusst konservativer Mittelwert
# (deutlich über Ollamas Default, aber ohne den minimal empfohlenen 16-GB-
# Host per Default in die Knie zu zwingen) und lässt sich pro Deployment
# hochsetzen, wenn Host-RAM/VRAM es hergeben.
OLLAMA_NUM_CTX: int = _positive_int_env("OLLAMA_NUM_CTX", 8192)
# O-251: embedding context is a provider/token limit, independent from the
# chat context window. The prescribed Qwen endpoint is configured for 8100.
EMBEDDING_CONTEXT_LENGTH: int = _positive_int_env("EMBEDDING_CONTEXT_LENGTH", 8100)

# ── OpenAI-Reasoning-Modelle ─────────────────────────────────────────────────
# Klassische o1/o3/o4-Serie sowie die Reasoning-Stufen der GPT-5.6-Familie
# (Sol/Terra/Luna) lehnen einen vom Default (1) abweichenden "temperature"-Wert
# mit HTTP 400 ab. Lebt hier statt in agent.py/mcp_client.py, weil beide
# Module sich sonst gegenseitig importieren müssten (agent.py importiert schon
# MCPClient aus mcp_client.py).
_OPENAI_REASONING_MODEL_PREFIXES = ("o1", "o3", "o4")
_OPENAI_REASONING_MODEL_SUFFIXES = ("-sol", "-terra", "-luna")


def openai_model_supports_custom_temperature(model: str) -> bool:
    name = (model or "").lower()
    if name.startswith(_OPENAI_REASONING_MODEL_PREFIXES):
        return False
    if name.endswith(_OPENAI_REASONING_MODEL_SUFFIXES):
        return False
    return True


# Das aktive LLM-Modell — kann per /model-info POST zur Laufzeit geändert werden.
# Bis zur ersten Auslieferung ist das lokale LLM bewusst deaktiviert: der
# CPU-only-Pilot lädt nur bge-m3. Ein Liefer-/GPU-Host setzt LLM_MODEL
# explizit auf den validierten Modell-Tag (siehe .env.example/DEPLOYMENT.md).
# Gelesen wird wie im Parser LLM_MODEL; OLLAMA_LLM_MODEL bleibt als älterer Name gültig.
OLLAMA_LLM_MODEL: str = os.getenv("LLM_MODEL") or os.getenv("OLLAMA_LLM_MODEL") or "disabled"


def resolve_ollama_model(requested: str | None = None) -> str:
    """Ollama-Modellname für einen Chat/JSON-Call: Request-Override, sonst
    OLLAMA_LLM_MODEL."""
    model = (requested or OLLAMA_LLM_MODEL).strip()
    if not model or model == "disabled":
        raise RuntimeError(
            "Lokales Ollama-LLM ist für dieses Deployment deaktiviert; "
            "LLM_MODEL auf einem ausreichend dimensionierten Host konfigurieren."
        )
    return model


# ── Queue & Datenbank ─────────────────────────────────────────────────────────

REDIS_URL: str = os.getenv("REDIS_URL", "redis://redis:6379/0")

# Celery-Client im Backend (nur zum Einreihen von Tasks — Ausführung im Parser-Worker)
celery_app = Celery("tasks", broker=REDIS_URL)

# ── Dateisystem ───────────────────────────────────────────────────────────────

REPOS_ROOT: str = "/repos"
UPLOADS_DIR: str = "/repos/uploads"

# ── Auth (lokal) ──────────────────────────────────────────────────────────────
# Codena authentifiziert lokal gegen die eigene users-Tabelle (F-001): kein IdP,
# kein Netzzugang, keine Fremdkomponente im Betriebshandbuch. Die Session-Schicht
# darunter (signierte HTTP-only-Cookie) ist unverändert die aus dem Template.

# Signiert die App-eigene Session-Cookie.
# Kein Default: eine leere/fehlende Signierung macht Session- und OAuth-State-Cookies
# fälschbar. install.sh/install-offline.sh generieren den Wert automatisch — wer die
# Container anders hochzieht (docker-compose direkt, k8s, ...) muss ihn selbst setzen.
SESSION_SECRET_KEY: str = os.getenv("SESSION_SECRET_KEY", "")
if not SESSION_SECRET_KEY:
    raise RuntimeError(
        "SESSION_SECRET_KEY ist nicht gesetzt. Generieren mit: "
        "openssl rand -base64 32 — und in .env eintragen."
    )

# Für CORS (Cookies + allow_origins=["*"] ist inkompatibel) und Redirect nach Login
FRONTEND_URL: str = os.getenv("FRONTEND_URL", "http://localhost:3000")

# Öffentlich erreichbare Backend-Adresse — dieselbe Variable, die das Frontend schon
# nutzt (frontend/app/layout.tsx), damit der Browser das Backend direkt ansprechen
# kann. Der Backend-Container braucht sie zusätzlich für die OIDC-Redirect-URI
# (core/oidc.py::redirect_uri): der IdP schickt den Browser dorthin zurück, die
# Adresse muss exakt der beim IdP hinterlegten Redirect-URI entsprechen.
API_URL: str = os.getenv("API_URL", "http://localhost:8000").rstrip("/")

# ── SSO / OIDC (optionaler zweiter Anmeldeweg, Opt-in) ───────────────────────
# Ergänzt die lokale Passwort-Anmeldung um OpenID Connect gegen einen vom Kunden
# betriebenen IdP (Keycloak, Entra ID, Okta, ...) — ersetzt sie nicht, siehe
# api/auth.py-Docstring und E-12. Deaktiviert, solange nicht alle drei Werte
# gesetzt sind: ein Deployment ohne IdP-Anbindung bleibt beim reinen
# Passwort-Login, ohne dass am Code etwas umgeschaltet werden müsste.

OIDC_ISSUER: str = os.getenv("OIDC_ISSUER", "").rstrip("/")
OIDC_CLIENT_ID: str = os.getenv("OIDC_CLIENT_ID", "")
OIDC_CLIENT_SECRET: str = os.getenv("OIDC_CLIENT_SECRET", "")

# O-164: Optionale Rollen- und Teamzuordnung für SSO-Nutzer
OIDC_DEFAULT_TEAM: str = os.getenv("OIDC_DEFAULT_TEAM", "").strip()
OIDC_ROLES_CLAIM: str = os.getenv("OIDC_ROLES_CLAIM", "roles").strip()
OIDC_GROUPS_CLAIM: str = os.getenv("OIDC_GROUPS_CLAIM", "groups").strip()
OIDC_ADMIN_ROLES: str = os.getenv("OIDC_ADMIN_ROLES", "").strip()
OIDC_TEAM_MAPPING: str = os.getenv("OIDC_TEAM_MAPPING", "").strip()


def oidc_enabled() -> bool:
    return bool(OIDC_ISSUER and OIDC_CLIENT_ID and OIDC_CLIENT_SECRET)


# ── Superuser-Bootstrap (F-001) ───────────────────────────────────────────────
# Beim ersten Start wird genau ein Superuser angelegt. Ist kein Passwort gesetzt,
# generiert core/db_setup.py eines und schreibt es EINMALIG ins Startlog — die
# Software ist damit ohne DB-Zugriff in Betrieb zu nehmen.
BOOTSTRAP_SUPERUSER: str = os.getenv("BOOTSTRAP_SUPERUSER", "admin")
BOOTSTRAP_SUPERUSER_PASSWORD: str = os.getenv("BOOTSTRAP_SUPERUSER_PASSWORD", "")
BOOTSTRAP_SUPERUSER_EMAIL: str = os.getenv("BOOTSTRAP_SUPERUSER_EMAIL", "")

# ── Cloud-LLM-Opt-in-Gate ─────────────────────────────────────────────────────
# Zentral hier statt pro Aufrufer dupliziert: jeder Call-Site, der einen
# Cloud-Provider (OpenAI/Gemini/Anthropic) tatsächlich aufrufen könnte —
# aktuell Chat (services/chat_turn.py::select_chat_profile) — muss vor dem Aufruf cloud_llm_allowed() prüfen.

CLOUD_LLM_PROVIDERS: set[str] = {"openai", "gemini", "anthropic"}


def cloud_llm_allowed() -> bool:
    """
    Liest dieselbe config/features.json wie api/config_router.py. Default False
    (deckt sich mit frontend/lib/features.ts::DEFAULT_FEATURES.llm.allowCloudProviders),
    damit ein Deployment ohne/mit kaputter Config-Datei On-Premise-only bleibt
    (Architekturprinzip 1 in CLAUDE.md) — Cloud-LLM-Profile (OpenAI/Gemini/Anthropic)
    sind ein expliziter Opt-in pro Kunde.

    Pfad wird bei jedem Aufruf frisch aus der Env gelesen (nicht als Modul-Konstante
    gecacht) — Tests setzen FEATURES_CONFIG_PATH per monkeypatch zur Laufzeit.
    """
    env_allow = os.environ.get("ALLOW_CLOUD_LLM", "").lower()
    if env_allow in ("true", "1"):
        return True
    if env_allow in ("false", "0"):
        return False

    path = os.environ.get("FEATURES_CONFIG_PATH", "/config/features.json")
    try:
        with open(path, "r") as f:
            return bool(json.load(f).get("llm", {}).get("allowCloudProviders", False))
    except Exception:
        return False


def ollama_fallback_key(base_url: str | None) -> str:
    """Schlüssel für ein Ollama-Ziel, das keinen eigenen mitbringt.

    Nur ein Schlüssel, der zu genau dieser Adresse gehört: der des aktiven Ollama-Profils oder der aus der
    Umgebung für den Umgebungs-Endpunkt. Nie der Schlüssel eines anderen Profils: Bei aktivem Cloud-Profil
    steht in OLLAMA_API_KEY dessen Schlüssel, und der ging sonst als Bearer-Header an fremde Ollama-Server.
    """
    target = (base_url or "").rstrip("/")
    if not target:
        return ""
    if ACTIVE_LLM_PROTOCOL == "ollama" and target == OLLAMA_BASE_URL.rstrip("/"):
        return OLLAMA_API_KEY
    if target == ENV_OLLAMA_BASE_URL:
        return ENV_OLLAMA_API_KEY
    return ""


def default_ollama_base_url() -> str:
    """Adresse für Ollama-Aufrufe ohne eigene Adresse: das aktive Profil nur, wenn es selbst Ollama ist."""
    return OLLAMA_BASE_URL.rstrip("/") if ACTIVE_LLM_PROTOCOL == "ollama" else ENV_OLLAMA_BASE_URL
