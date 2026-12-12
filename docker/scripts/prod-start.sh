#!/usr/bin/env bash
set -euo pipefail

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
ENV_FILE="$PROJECT_ROOT/.env.docker.prod"
COMPOSE_ARGS=(-p attendancemanager-prod -f "$PROJECT_ROOT/docker-compose.yml" -f "$PROJECT_ROOT/docker-compose.prod.yml" --env-file "$ENV_FILE")

if [[ ! -f "$ENV_FILE" ]]; then
  echo "ERROR: Missing production env file: $ENV_FILE" >&2
  exit 1
fi

echo "[prod-start] Validating production Compose configuration..."
docker compose "${COMPOSE_ARGS[@]}" config -q

echo "[prod-start] Starting production stack (preserving existing volumes)..."
docker compose "${COMPOSE_ARGS[@]}" up -d --wait

echo "[prod-start] Current status:"
docker compose "${COMPOSE_ARGS[@]}" ps
