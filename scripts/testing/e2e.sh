#!/bin/sh
# E2E-Teil der Suite: baut den aktuellen Stand als Images mit Tag `e2e`, startet ihn isoliert (Projekt
# codena-e2e, Ports 18000/13000, Datenbank im tmpfs, Modell-Attrappe statt Modellserver) und fährt alle
# Playwright-Specs aus frontend/e2e/ dagegen, einschließlich des goldenen Pfads mit Chat. Danach wird alles
# abgeräumt. Ein laufender Codena-Stack auf demselben Host bleibt unberührt.
#
#   scripts/testing/e2e.sh [Playwright-Argumente, z. B. e2e/golden-path.spec.ts]
#
# Umgebung: E2E_API_PORT (18000), E2E_FRONTEND_PORT (13000), E2E_KEEP=1 lässt den Stack für die Fehlersuche
# stehen, E2E_SKIP_BUILD=1 nutzt vorhandene `e2e`-Images.
set -eu

ROOT=$(cd "$(dirname "$0")/../.." && pwd)
cd "$ROOT"
PLAYWRIGHT_VERSION=$(grep -A1 '"node_modules/@playwright/test": {' frontend/package-lock.json \
  | sed -n 's/.*"version": "\(.*\)".*/\1/p')
PLAYWRIGHT_IMAGE=mcr.microsoft.com/playwright:v${PLAYWRIGHT_VERSION}-noble

WORK=$(mktemp -d "${TMPDIR:-/tmp}/codena-e2e.XXXXXX")
mkdir -p "$WORK/repos" "$WORK/watched" "$WORK/logs/backend-api" "$WORK/logs/parser-beat" "$WORK/logs/frontend"
export E2E_WORK_DIR="$WORK"
export E2E_API_PORT="${E2E_API_PORT:-18000}"
export E2E_FRONTEND_PORT="${E2E_FRONTEND_PORT:-13000}"
export API_URL="http://localhost:$E2E_API_PORT"
export FRONTEND_URL="http://localhost:$E2E_FRONTEND_PORT"
export PARSER_CONCURRENCY=2 PARSER_MEM_LIMIT=3g
USERNAME=e2euser
START_PASSWORD=e2e-only-start-password
PASSWORD=e2e-only-changed-password

compose() {
  docker compose -p codena-e2e --env-file scripts/testing/e2e.env \
    -f docker-compose.yml -f scripts/testing/compose.e2e.yml "$@"
}

cleanup() {
  status=$?
  if [ $status -ne 0 ]; then
    echo "E2E fehlgeschlagen; Dienstprotokolle (Ende):"
    compose logs --tail=40 backend-api parser-worker model-stub 2>/dev/null || true
  fi
  if [ "${E2E_KEEP:-}" = "1" ]; then
    echo "Stack codena-e2e bleibt stehen (E2E_KEEP=1), Arbeitsordner $WORK."
    return
  fi
  compose down -v --remove-orphans >/dev/null 2>&1 || true
  # Container schreiben als root in den Arbeitsordner; deshalb über einen Container aufräumen.
  docker run --rm -v "$WORK:/work" alpine:3.20 sh -c 'rm -rf /work/* /work/.[!.]*' >/dev/null 2>&1 || true
  rmdir "$WORK" 2>/dev/null || true
}
trap cleanup EXIT INT TERM

echo "== E2E: Stack bauen und starten"
# Je Image ein Dienst: Parser-Worker, Link-Worker und Beat teilen ein Image und kämen sich beim Bauen in die Quere.
[ "${E2E_SKIP_BUILD:-}" = "1" ] || compose build backend-api parser-worker frontend
compose up -d --wait --wait-timeout 300

echo "== E2E: Erst-Anmeldung mit Passwortwechsel"
JAR="$WORK/cookies"
login() {
  curl -sf -c "$JAR" -H 'Content-Type: application/json' "$API_URL/auth/login" \
    -d "{\"username\":\"$USERNAME\",\"password\":\"$1\"}"
}
# Ein mit E2E_KEEP stehen gelassener Stack hat das Passwort schon gewechselt.
if login "$START_PASSWORD" | grep -q '"must_change_password":true'; then
  curl -sf -b "$JAR" -H 'Content-Type: application/json' "$API_URL/auth/change-password" \
    -d "{\"old_password\":\"$START_PASSWORD\",\"new_password\":\"$PASSWORD\"}" >/dev/null
else
  login "$PASSWORD" >/dev/null
fi

echo "== E2E: Playwright ($PLAYWRIGHT_IMAGE)"
# Als root wie der Parser-Worker: Git verweigert sonst das Fixture-Repo des goldenen Pfads (fremder Besitzer).
mkdir -p "$WORK/results"
docker run --rm --network host --ipc=host --memory 4g --cpus 3 -e HOME=/tmp \
  -e E2E_BASE_URL="$FRONTEND_URL" -e E2E_API_URL="$API_URL" -e E2E_USERNAME="$USERNAME" \
  -e E2E_PASSWORD="$PASSWORD" -e E2E_WATCHED_DIR="$WORK/watched" -e CI=1 \
  -v "$ROOT/frontend:/src:ro" -v "$WORK/watched:$WORK/watched" -v "$WORK/results:/results" "$PLAYWRIGHT_IMAGE" sh -c "
    mkdir /tmp/work && cd /src && tar --exclude=./node_modules --exclude=./.next -cf - . | tar -xf - -C /tmp/work
    cd /tmp/work && npm ci --no-audit --no-fund --loglevel=error && npx playwright test --reporter=list --output=/results $*"
