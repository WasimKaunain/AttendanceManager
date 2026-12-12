#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib/common.sh
source "$SCRIPT_DIR/lib/common.sh"

require_docker_ready
[[ -f "$ENV_FILE" ]] || die "Missing env file: $ENV_FILE"

compose_cmd ps
echo ""
for svc in db backend frontend caddy; do
  c="$(service_container "$svc")"
  if docker inspect "$c" >/dev/null 2>&1; then
    docker inspect --format "$c: state={{.State.Status}} health={{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}" "$c"
  else
    echo "$c: not created"
  fi
done
