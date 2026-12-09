#!/usr/bin/env bash
set -euo pipefail

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
ENV_FILE="$PROJECT_ROOT/.env.docker.prod"
COMPOSE_ARGS=(-p attendancemanager-prod -f "$PROJECT_ROOT/docker-compose.yml" -f "$PROJECT_ROOT/docker-compose.prod.yml" --env-file "$ENV_FILE")

if [[ ! -f "$ENV_FILE" ]]; then
  echo "ERROR: Missing production env file: $ENV_FILE" >&2
  exit 1
fi

echo "[prod-stop] Stopping production containers (volumes will be preserved; never uses -v)..."
docker compose "${COMPOSE_ARGS[@]}" stop
echo "[prod-stop] Production containers stopped."
