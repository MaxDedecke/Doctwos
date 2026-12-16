FROM python:3.13-slim@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7 AS builder

WORKDIR /app

# Build tools only exist in this stage (O-167); they don't end up in the
# runtime image below.
RUN apt-get update && apt-get install -y \
    build-essential \
    libpq-dev \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir --user -r requirements.txt
# Gemeinsames Datenmodell (packages/codena-models) kommt als zweiter Build-Kontext
# `models` (docker-compose.yml: additional_contexts) und wird wie jede andere
# Abhängigkeit nach /root/.local installiert.
COPY --from=models . /tmp/codena-models
RUN pip install --no-cache-dir --user /tmp/codena-models

# Development-only test image. The source tree and tests are mounted by the
# parser-test service in docker-compose.dev.yml; production keeps using the
# runtime stage below and therefore does not contain pytest or test sources.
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

# git/tesseract are used at runtime (Git-Connector per Subprozess,
# OCR-Pfad; PDF-Rendering macht pypdfium2, kein poppler mehr) und bleiben deshalb in dieser Stage - anders als build-essential/
# libpq-dev, die nur die Builder-Stage braucht.
RUN apt-get update && apt-get upgrade -y --no-install-recommends && apt-get install -y \
    git \
    tesseract-ocr \
    tesseract-ocr-deu \
    && rm -rf /var/lib/apt/lists/* \
    && git config --system --add safe.directory '/watched/*'

COPY --from=builder /root/.local /root/.local
ENV PATH=/root/.local/bin:$PATH

# Nur der fuer den Betrieb noetige Code (O-167): kein tests/, kein
# requirements-dev.txt, keine Build-Werkzeuge im fertigen Image.
COPY chunk_reindex.py structure_persist.py code_parser.py doc_structure.py db.py git_utils.py \
     healthcheck_beat.py insight_review.py link_dirty.py ollama_client.py parse_pool.py utils.py worker.py ./
COPY cobol/ cobol/
COPY java/ java/
COPY maven/ maven/
COPY markup/ markup/
COPY xslt/ xslt/
COPY shell/ shell/
COPY resources/ resources/
COPY jcl/ jcl/
COPY bms/ bms/
COPY assembler/ assembler/
COPY dbschema/ dbschema/
COPY scheduler/ scheduler/
COPY utm/ utm/
COPY connectors/ connectors/
COPY core/ core/
COPY tasks/ tasks/

# Wie im Backend-Image: Diagnosepaket und /version zeigen, ob Backend und Parser aus demselben Stand stammen.
ARG GIT_SHA=unknown
ARG BUILD_TIME=unknown
ENV GIT_SHA=$GIT_SHA
ENV BUILD_TIME=$BUILD_TIME

# Testlizenz-Builds (scripts/build-offline-bundle.sh mit CODENA_LICENSE_REQUIRED=1) sperren ohne
# gültige Lizenzdatei. Eine Datei im Image statt einer Umgebungsvariable, die per .env abschaltbar wäre.
ARG CODENA_LICENSE_REQUIRED=0
RUN if [ "$CODENA_LICENSE_REQUIRED" = "1" ]; then mkdir -p /etc/codena && touch /etc/codena/license-required; fi

CMD ["celery", "-A", "worker", "worker", "--loglevel=info"]
