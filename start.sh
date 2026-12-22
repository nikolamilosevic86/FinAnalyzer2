#!/usr/bin/env bash
# FinAnalyzer 2 — one-command startup.
#
# Starts the full stack via podman-compose (postgres, api, worker, frontend),
# waits for health, applies database migrations, and verifies the API.
#
# Usage:
#   ./start.sh              # start (or restart unchanged) the stack
#   ./start.sh --rebuild    # rebuild images first (after code changes)
#   ./start.sh --down       # stop the stack
#
# Requires: podman, podman-compose (macOS: `podman machine start` first).
# Optional API keys (FINNHUB_API_KEY, FRED_API_KEY, NIM_API_KEY) are read from
# the environment or a .env file in the repo root — never committed.

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
COMPOSE_FILE="$ROOT_DIR/deploy/podman-compose.yaml"
COMPOSE=(podman-compose -f "$COMPOSE_FILE")

# Load .env from the repo root if present (keys only; compose passes them through).
if [[ -f "$ROOT_DIR/.env" ]]; then
  set -a
  # shellcheck disable=SC1091
  source "$ROOT_DIR/.env"
  set +a
fi

log()  { printf '\033[1;34m[start]\033[0m %s\n' "$*"; }
fail() { printf '\033[1;31m[start]\033[0m %s\n' "$*" >&2; exit 1; }

wait_for() {
  # wait_for <url> <label> [timeout_seconds]
  local url="$1" label="$2" timeout="${3:-120}" elapsed=0
  until curl -fsS -o /dev/null "$url"; do
    elapsed=$((elapsed + 2))
    if (( elapsed >= timeout )); then
      fail "$label did not become healthy within ${timeout}s ($url)"
    fi
    sleep 2
  done
  log "$label is up ($url)"
}

ensure_podman_machine() {
  if ! podman info >/dev/null 2>&1; then
    log "podman machine not running — starting it"
    podman machine start >/dev/null 2>&1 || true
    # Give the machine a moment to accept connections.
    sleep 3
    podman info >/dev/null 2>&1 || fail "podman machine failed to start — run 'podman machine start' manually"
  fi
}

apply_migrations() {
  # Migrations run from the local venv against the exposed Postgres (host port 5433).
  local alembic="$ROOT_DIR/backend/.venv/bin/alembic"
  if [[ ! -x "$alembic" ]]; then
    log "backend venv not found — skipping migrations (containers manage their own schema)"
    return 0
  fi
  log "applying database migrations"
  (cd "$ROOT_DIR/backend" && DATABASE_URL="postgresql+asyncpg://finanalyzer:finanalyzer@localhost:5433/finanalyzer" \
    "$alembic" upgrade head) || fail "migrations failed"
}

case "${1:-}" in
  --down)
    ensure_podman_machine
    log "stopping the stack"
    "${COMPOSE[@]}" down
    log "stack stopped"
    exit 0
    ;;
  --rebuild)
    ensure_podman_machine
    log "rebuilding images (podman-compose does not recreate running containers on rebuild)"
    "${COMPOSE[@]}" down || true
    "${COMPOSE[@]}" build
    "${COMPOSE[@]}" up -d
    ;;
  "")
    ensure_podman_machine
    log "starting the stack (postgres, api, worker, frontend)"
    "${COMPOSE[@]}" up -d
    ;;
  *)
    fail "unknown option: $1 (use --rebuild or --down)"
    ;;
esac

log "waiting for postgres"
# Postgres is not HTTP — probe with pg_isready inside the container (the
# compose healthcheck already gates the api/worker on this).
pg_ready=0
for _ in $(seq 1 30); do
  if podman exec deploy_postgres_1 pg_isready -U finanalyzer >/dev/null 2>&1; then
    pg_ready=1
    break
  fi
  sleep 2
done
(( pg_ready == 1 )) || fail "postgres did not become ready within 60s"
log "postgres is ready"

apply_migrations

log "waiting for API"
wait_for "http://localhost:8001/healthz" "API" 120

log "waiting for frontend"
wait_for "http://localhost:8080" "frontend" 60

echo
log "FinAnalyzer 2 is running:"
echo "    Frontend:  http://localhost:8080"
echo "    API:       http://localhost:8001  (docs: http://localhost:8001/docs)"
echo "    Postgres:  localhost:5433"
echo
echo "    Stop:      ./start.sh --down"
echo "    Rebuild:   ./start.sh --rebuild"
