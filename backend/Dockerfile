FROM python:3.13-slim@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7 AS builder

WORKDIR /app

# Build tools only exist in this stage (O-167): psycopg2-binary ships its own
# libpq, but other deps may fall back to a source build on platforms without a
# matching manylinux wheel. Neither build-essential nor libpq-dev end up in
# the runtime image below.
RUN apt-get update && apt-get install -y \
    build-essential \
    libpq-dev \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
# vendor/ vor dem pip install kopieren: requirements.txt referenziert
# ./vendor/unidecode_shim als lokalen Ersatz fuer die GPL-Transitivabhaengigkeit
# von mcp-atlassian (siehe docs/ENTSCHEIDUNGEN.md E-7). Landet ueber pip als
# installiertes Paket in /root/.local, der Ordner selbst muss nicht in die
# Runtime-Stage.
COPY vendor/ vendor/
RUN pip install --no-cache-dir --user -r requirements.txt
# Gemeinsames Datenmodell (packages/codena-models) kommt als zweiter Build-Kontext
# `models` (docker-compose.yml: additional_contexts) und wird wie jede andere
# Abhängigkeit nach /root/.local installiert.
COPY --from=models . /tmp/codena-models
RUN pip install --no-cache-dir --user /tmp/codena-models

# Nur für Tests (scripts/test-suite.sh): Quelltext und Tests werden eingehängt. Das Produktivimage ist die
# letzte Stufe unten und enthält weder pytest noch Tests.
FROM builder AS dev

# Kopierte Repositories unter /watched gehören einem anderen Nutzer; Git liest sie nur mit dieser Ausnahme (O-411).
RUN apt-get update && apt-get install -y git \
    && rm -rf /var/lib/apt/lists/* \
    && git config --system --add safe.directory '/watched/*'
COPY requirements-dev.txt .
RUN pip install --no-cache-dir --user -r requirements-dev.txt
ENV PATH=/root/.local/bin:$PATH

FROM python:3.13-slim@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7

WORKDIR /app

# Python 3.13 (O-401; 3.11 hatte CVEs ohne Backport). setuptools/wheel/pip des Basisimages braucht zur Laufzeit niemand: setuptools bringt
# vendored LGPL-3.0-Pakete (autocommand) mit, pip 24.0 offene Schwachstellen (O-400), und ein ausgeliefertes
# Image installiert nichts nach. Die Pakete kommen fertig aus der Builder-Stage.
RUN pip uninstall -y --no-cache-dir setuptools wheel pip

# Keine Node.js-Runtime im Backend-Image (F-049): der einzige Node-Bedarf war der
# Notion-MCP-Server, und Notion ist mit dem Codena-Fork entfallen. mcp-atlassian
# (Jira/Confluence) ist reines Python über requirements.txt.

# git wird zur Laufzeit per Subprozess gebraucht: die Änderungsfolgenanalyse im Git-Diff-Modus
# (services/change_package.py, O-273) löst Revisionen im lokalen Worktree auf. Wie im
# Parser-Image nur das Programm, keine Bibliothek im Prozess (siehe docs/OSS-CLEARING.md).
RUN apt-get update && apt-get upgrade -y --no-install-recommends \
    && apt-get install -y --no-install-recommends git \
    && rm -rf /var/lib/apt/lists/* \
    && git config --system --add safe.directory '/watched/*'

COPY --from=builder /root/.local /root/.local
ENV PATH=/root/.local/bin:$PATH

# Nur der fuer den Betrieb noetige Code (O-167): keine tests/, kein
# requirements-dev.txt, kein vendor/-Quellbaum, keine Build-Werkzeuge. Wer
# `docker exec`/`docker save` gegen dieses Image faehrt, sieht die
# Anwendungslogik weiterhin (Python ist interpretiert und muss als Quelltext
# vorliegen, um zu laufen) - aber nicht mehr Tests, Dev-Tooling oder die
# Build-Kette obendrein.
COPY api/ api/
COPY core/ core/
COPY services/ services/
COPY alembic/ alembic/
COPY alembic.ini .
COPY main.py agent.py mcp_client.py mcp_server.py ./
COPY docker-entrypoint.sh .
RUN chmod +x docker-entrypoint.sh

# Baked in at build time so GET /version can report what's actually running
# without relying on a bind-mounted .git dir (there isn't one in production).
ARG GIT_SHA=unknown
ARG BUILD_TIME=unknown
ENV GIT_SHA=$GIT_SHA
ENV BUILD_TIME=$BUILD_TIME

# Testlizenz-Builds (scripts/build-offline-bundle.sh mit CODENA_LICENSE_REQUIRED=1) sperren ohne
# gültige Lizenzdatei. Eine Datei im Image statt einer Umgebungsvariable, die per .env abschaltbar wäre.
ARG CODENA_LICENSE_REQUIRED=0
RUN if [ "$CODENA_LICENSE_REQUIRED" = "1" ]; then mkdir -p /etc/codena && touch /etc/codena/license-required; fi

ENTRYPOINT ["./docker-entrypoint.sh"]
