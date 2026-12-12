#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib/common.sh
source "$SCRIPT_DIR/lib/common.sh"

log_info "=== Attendance Manager Deployment Doctor ==="
require_docker_ready
validate_env_file "$ENV_FILE"
compose_cmd config -q
log_info "Compose config: OK"

domain="$(read_env_var APP_DOMAIN)"
if getent hosts "$domain" >/dev/null 2>&1; then
  log_info "DNS ($domain): OK"
else
  log_warn "DNS ($domain): NOT RESOLVED"
fi

net_name="${COMPOSE_PROJECT}_app_network"
if docker network inspect "$net_name" >/dev/null 2>&1; then
  ips="$(docker network inspect "$net_name" --format '{{range $k,$v := .Containers}}{{$v.Name}}={{$v.IPv4Address}} {{end}}')"
  log_info "Network $net_name: $ips"
fi

backend_c="$(service_container backend)"
if docker inspect --format '{{.State.Running}}' "$backend_c" 2>/dev/null | grep -q '^true$'; then
  proxy_cfg="$(docker exec "$backend_c" sh -c 'echo "ENV=$ENVIRONMENT TRUSTED=$TRUSTED_PROXY_CIDRS FWD=$FORWARDED_ALLOW_IPS"')"
  log_info "Backend config: $proxy_cfg"
  rev="$(docker exec "$backend_c" alembic current 2>/dev/null || echo 'unavailable')"
  log_info "Alembic current: $rev"
fi

"$SCRIPT_DIR/status.sh"
