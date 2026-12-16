"""
backend/main.py
================
App-Factory für den Codena AI Backend Service.

Diese Datei hat nur eine Aufgabe: FastAPI konfigurieren und die Router einbinden.
Alle Endpoint-Logik liegt in backend/api/ — je eine Datei pro Ressource:

    api/chat.py            — Chat-HTTP-Schicht (SSE); Fachlogik in services/chat_*.py
    api/knowledge_sources.py — Wissensquellen (Git, Confluence, Jira, WebDAV, Upload)
    api/connectors.py      — Verbindungstest für Git- und Wissensquellen-Connectoren
    api/entity_links.py    — Link Manager (Code-Entity ↔ Wissens-Dokument)
    api/system.py          — Health-Check, LLM-Modell-Verwaltung
    api/auth.py            — Lokale Anmeldung (Benutzername/Passwort)

Konfiguration (URLs, Modellnamen, Redis):
    backend/core/config.py

Datenbank-Schemata (ORM):
    packages/codena-models/codena_models/database.py (gemeinsam mit dem Parser)

Schema-Migrationen (Alembic, alembic upgrade head läuft vor App-Start im
Docker-Entrypoint — siehe backend/docker-entrypoint.sh):
    backend/alembic/

Auth:
    Alle Router außer system und auth verlangen eine gültige Session
    (core/auth_dependency.py::get_current_user). system bleibt offen für
    Healthchecks der Container-Orchestrierung; auth ist der Login-Flow selbst.
"""

import logging
import os
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware

import core.config as cfg
from core.tracing import TraceIdFilter, trace_id_middleware

_log_format = "%(asctime)s %(levelname)s %(name)s [%(trace_id)s]: %(message)s"
_handlers: list[logging.Handler] = [logging.StreamHandler()]

# Additive file handler onto the shared /var/log/codena mount (see
# docker-compose.yml) — lets the diagnostics-bundle Celery task read this
# service's logs directly, no Docker socket needed. Falls back to stdout-only
# when the path isn't writable (e.g. local dev outside Docker).
_log_file_path = os.getenv("LOG_FILE_PATH")
if _log_file_path:
    try:
        os.makedirs(os.path.dirname(_log_file_path), exist_ok=True)
        _handlers.append(logging.FileHandler(_log_file_path))
    except OSError:
        pass

logging.basicConfig(level=cfg.LOG_LEVEL, format=_log_format, handlers=_handlers)
# basicConfig() only wires the filter's own logger; every *other* logger's
# records reach this handler via propagation, so the filter has to live on
# the handler itself to see them all.
for _handler in logging.getLogger().handlers:
    _handler.addFilter(TraceIdFilter())

from api import (
    auth,
    chat,
    knowledge_sources,
    knowledge_source_web,
    source_tree,
    source_profile,
    connectors,
    entity_links,
    link_runs,
    system,
    knowledge_links,
    topics,
    graph,
    search,
    teams,
    users,
    projects,
    diagnostics,
    entities,
    callgraph,
    process,
    change_packages,
    ci_builds,
    jobs,
    audit,
    answer_analytics,
    feedback_diagnostics,
    insights,
    insight_worklist,
    mcp_tokens,
    ide,
    embedding_migrations,
    ai_capabilities,
    saved_queries,
    topic_tree,
)
from api.bot_teams import router as bot_teams_router
from api.config_router import router as config_router
from api.branding import router as branding_router
from api.license import router as license_router
from core.auth_dependency import get_current_user
from core.license_gate import license_gate_middleware
from core.db_setup import SessionLocal, bootstrap_superuser
from services.ai_settings import initialize_runtime_settings
from core.teams import require_admin
from mcp_server import asgi_app as inbound_mcp_app, run_mcp_session_manager


@asynccontextmanager
async def _lifespan(app: FastAPI):
    bootstrap_superuser()
    initialize_runtime_settings(SessionLocal)
    async with run_mcp_session_manager():
        yield


app = FastAPI(title="Codena Backend", lifespan=_lifespan)

# Vor CORS registriert, damit CORS die Sperrantwort umschließt und das Frontend sie lesen kann.
app.middleware("http")(license_gate_middleware)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[cfg.FRONTEND_URL],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    # O-073: Frontend und Backend sind verschiedene Origins; ein Browser gibt
    # dem JavaScript aus einer Cross-Origin-Antwort NUR die sechs
    # CORS-safelisted Response-Header heraus. Ohne diese Zeile kann das
    # Frontend das unten gesetzte X-Request-ID nicht lesen -- kein Fehler,
    # kein Log, der Header ist schlicht unsichtbar.
    expose_headers=["X-Request-ID"],
)

# Reads/generates X-Request-ID so every log line for this request (and, where
# explicitly threaded through into a Celery send_task call, the resulting
# parser-worker task) can be correlated. Registered last so it wraps innermost
# and sees the request before CORS/Session touch it.
app.middleware("http")(trace_id_middleware)

_authenticated = [Depends(get_current_user)]

app.include_router(system.router)
app.include_router(branding_router)
app.include_router(config_router)
app.include_router(auth.router)
app.include_router(license_router)
# Ohne Sitzung: weist sich mit dem Token des Bot Connectors aus (api/bot_teams.py).
app.include_router(bot_teams_router)
app.include_router(projects.router, dependencies=_authenticated)
app.include_router(chat.router, dependencies=_authenticated)
app.include_router(knowledge_sources.router, dependencies=_authenticated)
app.include_router(source_tree.router, dependencies=_authenticated)
app.include_router(knowledge_source_web.router, dependencies=_authenticated)
app.include_router(knowledge_source_web.web_asset_router)
app.include_router(source_profile.router, dependencies=_authenticated)
app.include_router(connectors.router, dependencies=_authenticated)
app.include_router(entity_links.router, dependencies=_authenticated)
app.include_router(link_runs.router, dependencies=_authenticated)
app.include_router(knowledge_links.router, dependencies=_authenticated)
app.include_router(saved_queries.router, dependencies=_authenticated)
app.include_router(topic_tree.router, dependencies=_authenticated)
app.include_router(topics.router, dependencies=[Depends(require_admin)])
app.include_router(diagnostics.router, dependencies=[Depends(require_admin)])
# Unauthenticated on purpose — see public_router's docstring in api/diagnostics.py.
app.include_router(diagnostics.public_router)
app.include_router(graph.router, dependencies=_authenticated)
app.include_router(search.router, dependencies=_authenticated)
app.include_router(entities.router, dependencies=_authenticated)
app.include_router(callgraph.router, dependencies=_authenticated)
app.include_router(process.router, dependencies=_authenticated)
app.include_router(change_packages.router, dependencies=_authenticated)
app.include_router(ci_builds.router)
app.include_router(jobs.router, dependencies=_authenticated)
app.include_router(audit.router, dependencies=[Depends(require_admin)])
app.include_router(feedback_diagnostics.router, dependencies=[Depends(require_admin)])
app.include_router(answer_analytics.router, dependencies=_authenticated)
app.include_router(insights.router, dependencies=_authenticated)
app.include_router(insight_worklist.router, dependencies=_authenticated)
app.include_router(teams.router)
app.include_router(users.router)
app.include_router(mcp_tokens.router, dependencies=_authenticated)
app.include_router(ide.router)
app.include_router(embedding_migrations.router, dependencies=_authenticated)
app.include_router(ai_capabilities.router, dependencies=_authenticated)
# The SDK handles the exact /mcp route. A root mount avoids Starlette's
# /mcp -> /mcp/ redirect while ordinary FastAPI routes keep precedence.
app.mount("/", inbound_mcp_app)
