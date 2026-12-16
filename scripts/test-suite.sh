#!/bin/sh
# Codena-Testsuite, unabhängig von einer CI: läuft vollständig in Containern gegen Wegwerf-Postgres/Redis
# in einem eigenen Netz und berührt keinen laufenden Stack. Speicher und CPU sind gedeckelt.
#
#   scripts/test-suite.sh [lint|backend|parser|frontend|e2e|all] [-- pytest-/vitest-Argumente]
#
# Ohne Teilangabe laufen lint, backend, parser und frontend (statische Prüfungen wie im CI, dann Unit- und
# Integrationstests samt Abdeckungsuntergrenzen aus backend/.coveragerc, parser/.coveragerc und
# frontend/vitest.config.ts). `e2e` startet
# zusätzlich einen isolierten Stack mit Modell-Attrappe (scripts/testing/), siehe docs/TESTS.md.
#
# Umgebung: SUITE_MEMORY (Standard 3g), SUITE_CPUS (Standard 3), SUITE_KEEP=1 lässt Netz und DB nach dem Lauf
# stehen (Fehlersuche).
set -eu

ROOT=$(cd "$(dirname "$0")/.." && pwd)
cd "$ROOT"
PART=${1:-default}
[ $# -gt 0 ] && shift
[ "${1:-}" = "--" ] && shift
MEMORY=${SUITE_MEMORY:-3g}
CPUS=${SUITE_CPUS:-3}
RUN_ID=$$
NET=codena-suite-$RUN_ID
PG_IMAGE=codena-db-test:suite  # db/Dockerfile, wie ausgeliefert (O-408)
REDIS_IMAGE=valkey/valkey:8-alpine@sha256:bed06242130285d540e3ab29a3a4128b72a05aeef0753d89320d5c1bd9a3998f
# Dieselbe Basis wie backend/Dockerfile und parser/Dockerfile.
PY_IMAGE=python:3.13-slim@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7
NODE_IMAGE=node:24-slim@sha256:115c0283a4266dd3efe6c0cd3841738842d8fd66fb8b4fd2eebbaee2ff7d27b8
# Nur für Tests; derselbe Wegwerf-Schlüssel wie im CI.
TEST_KEY=x5-ultuv9RrV04e76WyYNYktgr56SIOWAvSwCuR0M1o=
FAILED=""

log() { printf '\n== %s\n' "$*"; }

cleanup() {
  [ "${SUITE_KEEP:-}" = "1" ] && { echo "Netz $NET bleibt stehen (SUITE_KEEP=1)."; return; }
  docker rm -f "suite-db-$RUN_ID" "suite-redis-$RUN_ID" >/dev/null 2>&1 || true
  docker network rm "$NET" >/dev/null 2>&1 || true
}
trap cleanup EXIT INT TERM

# Frische Datenbank je Teil-Suite: Backend und Parser teilen sonst Zustand, und Tests einer Suite sehen
# Reste der anderen.
fresh_db() {
  build_images db-test || return 1
  docker rm -f "suite-db-$RUN_ID" "suite-redis-$RUN_ID" >/dev/null 2>&1 || true
  docker network inspect "$NET" >/dev/null 2>&1 || docker network create "$NET" >/dev/null
  docker run -d --name "suite-db-$RUN_ID" --network "$NET" --network-alias db --memory 1g \
    --tmpfs /var/lib/postgresql/data -e POSTGRES_USER=admin -e POSTGRES_PASSWORD=password \
    -e POSTGRES_DB=codena "$PG_IMAGE" >/dev/null
  docker run -d --name "suite-redis-$RUN_ID" --network "$NET" --network-alias redis --memory 256m \
    "$REDIS_IMAGE" >/dev/null
  i=0
  until docker exec "suite-db-$RUN_ID" pg_isready -U admin -d codena >/dev/null 2>&1; do
    i=$((i + 1)); [ $i -gt 60 ] && { echo "Postgres startet nicht"; return 1; }; sleep 1
  done
}

# Aus einem Git-Worktree gemountet zeigt /repo/.git auf einen Host-Pfad, den der Container nicht hat; Git darf
# darüber nicht nach einem Repository suchen, sonst scheitern Aufrufe ohne -C (etwa ls-remote in Tests).
python_env() {
  echo "-e GIT_CEILING_DIRECTORIES=/repo -e DATABASE_URL=postgresql://admin:password@db:5432/codena -e REDIS_URL=redis://redis:6379/0
        -e MASTER_ENCRYPTION_KEY=$TEST_KEY -e SESSION_SECRET_KEY=suite-only-session-secret
        -e FRONTEND_URL=http://localhost:3000"
}

build_images() {  # Compose-Dienste aus scripts/testing/compose.images.yml
  docker compose -f "$ROOT/scripts/testing/compose.images.yml" build -q "$@" >/dev/null
}

# Alembic liegt im Backend; der Parser nutzt dasselbe Schema und migriert deshalb über das Backend-Image.
migrate() {
  # shellcheck disable=SC2046
  docker run --rm --network "$NET" --memory 1g $(python_env) -v "$ROOT:/repo" -w /repo/backend \
    --entrypoint alembic codena-backend-test:suite upgrade head >/dev/null
}

# Statische Prüfungen der CI-Jobs python-quality, installer und no-password-leak. Arbeitsverzeichnis nur lesend.
run_lint() {
  log "Lint: Ruff, Installer-Syntax, Skripttests, password_hash"
  docker run --rm --memory 1g --cpus "$CPUS" -e PYTHONDONTWRITEBYTECODE=1 -v "$ROOT:/repo:ro" -w /repo \
    --entrypoint sh "$PY_IMAGE" -c '
    set -e
    python -m venv /tmp/lint && /tmp/lint/bin/pip install -q --disable-pip-version-check -r requirements-lint.txt
    /tmp/lint/bin/ruff check --no-cache backend parser packages
    /tmp/lint/bin/ruff format --no-cache --check backend parser packages
    sh -n install.sh scripts/install-offline.sh scripts/lib/env-bootstrap.sh
    python -m unittest discover -s scripts/tests 2>&1 | tail -n 3
    sh scripts/testing/check-password-hash.sh'
}

run_backend() {
  log "Backend: Unit- und Integrationstests"
  build_images backend-test || return 1
  fresh_db && migrate || return 1
  # shellcheck disable=SC2046
  docker run --rm --network "$NET" --memory "$MEMORY" --cpus "$CPUS" $(python_env) \
    -e COVERAGE_FILE=/tmp/.coverage -v "$ROOT:/repo" -w /repo/backend --entrypoint sh \
    codena-backend-test:suite -c "mkdir -p /repos/uploads && python -m coverage run -m pytest -q -p no:cacheprovider tests/ $* && python -m coverage report"
}

run_parser() {
  log "Parser: Unit-, Golden-File- und Integrationstests"
  build_images backend-test parser-test || return 1
  fresh_db && migrate || return 1
  # shellcheck disable=SC2046
  docker run --rm --network "$NET" --memory "$MEMORY" --cpus "$CPUS" $(python_env) \
    -e COVERAGE_FILE=/tmp/.coverage -v "$ROOT:/repo" -w /repo/parser --entrypoint sh \
    codena-parser-test:suite -c "python -m coverage run -m pytest -q -p no:cacheprovider tests/ $* && python -m coverage report"
}

# Läuft auf einer Kopie ohne node_modules mit `npm ci`: hermetisch nach Lockfile, und im Arbeitsverzeichnis
# entstehen keine Dateien des Container-Nutzers.
run_frontend() {
  log "Frontend: Typprüfung, Unit- und Komponententests"
  docker run --rm --memory "$MEMORY" --cpus "$CPUS" -v "$ROOT/frontend:/src:ro" "$NODE_IMAGE" sh -c "
    mkdir /work && cd /src && tar --exclude=./node_modules --exclude=./.next --exclude=./coverage -cf - . | tar -xf - -C /work
    cd /work && npm ci --no-audit --no-fund --loglevel=error
    npx tsc --noEmit && npm run lint --silent && node scripts/check-design-tokens.mjs && npx vitest run --maxWorkers=2 --coverage --coverage.reporter=text-summary $*"
}

run_part() {
  if "run_$1" "$2"; then :; else FAILED="$FAILED $1"; fi
}

ARGS="$*"
case "$PART" in
  lint|backend|parser|frontend) run_part "$PART" "$ARGS" ;;
  e2e) sh "$ROOT/scripts/testing/e2e.sh" "$@" || FAILED=" e2e" ;;
  default) for part in lint backend parser frontend; do run_part "$part" ""; done ;;
  all)
    for part in lint backend parser frontend; do run_part "$part" ""; done
    sh "$ROOT/scripts/testing/e2e.sh" || FAILED="$FAILED e2e" ;;
  *) echo "Unbekannter Teil: $PART (lint|backend|parser|frontend|e2e|all)"; exit 2 ;;
esac

if [ -n "$FAILED" ]; then
  log "Fehlgeschlagen:$FAILED"
  exit 1
fi
log "Alles grün"
