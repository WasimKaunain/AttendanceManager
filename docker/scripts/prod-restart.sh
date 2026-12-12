#!/usr/bin/env bash
set -euo pipefail

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
ENV_FILE="$PROJECT_ROOT/.env.docker.prod"
COMPOSE_ARGS=(-p attendancemanager-prod -f "$PROJECT_ROOT/docker-compose.yml" -f "$PROJECT_ROOT/docker-compose.prod.yml" --env-file "$ENV_FILE")

if [[ ! -f "$ENV_FILE" ]]; then
  echo "ERROR: Missing production env file: $ENV_FILE" >&2
  exit 1
fi

SERVICES=("${@:-backend frontend}")
if [[ $# -eq 0 ]]; then
  SERVICES=(backend frontend)
fi

echo "[prod-restart] Restarting services: ${SERVICES[*]}..."
docker compose "${COMPOSE_ARGS[@]}" restart "${SERVICES[@]}"

echo "[prod-restart] Waiting briefly and checking status..."
sleep 5
docker compose "${COMPOSE_ARGS[@]}" ps
