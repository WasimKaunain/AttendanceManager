#!/usr/bin/env bash
set -euo pipefail

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
ENV_FILE="$PROJECT_ROOT/.env.docker.prod"
COMPOSE_ARGS=(-p attendancemanager-prod -f "$PROJECT_ROOT/docker-compose.yml" -f "$PROJECT_ROOT/docker-compose.prod.yml" --env-file "$ENV_FILE")

if [[ ! -f "$ENV_FILE" ]]; then
  echo "ERROR: Missing production env file: $ENV_FILE" >&2
  exit 1
fi

docker compose "${COMPOSE_ARGS[@]}" ps
echo ""
for c in attendancemanager-prod-db-1 attendancemanager-prod-backend-1 attendancemanager-prod-frontend-1; do
  if docker inspect "$c" >/dev/null 2>&1; then
    docker inspect --format "$c: state={{.State.Status}} health={{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}" "$c"
  else
    echo "$c: not created"
  fi
done
