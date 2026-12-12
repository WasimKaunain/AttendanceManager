#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib/common.sh
source "$SCRIPT_DIR/lib/common.sh"

SKIP_DNS_CHECK="${SKIP_DNS_CHECK:-false}"
SKIP_PORT_CHECK="${SKIP_PORT_CHECK:-false}"
SKIP_INITIAL_BACKUP="${SKIP_INITIAL_BACKUP:-false}"

tag_rollback_images() {
  for svc in backend frontend; do
    local img="${COMPOSE_PROJECT}-${svc}:latest"
    if docker image inspect "$img" >/dev/null 2>&1; then
      docker tag "$img" "${COMPOSE_PROJECT}-${svc}:rollback-prev"
      log_info "Tagged previous $svc image as ${COMPOSE_PROJECT}-${svc}:rollback-prev"
    fi
  done
}

check_dns() {
  if [[ "$SKIP_DNS_CHECK" == "true" ]]; then
    log_info "Skipping DNS check (SKIP_DNS_CHECK=true)."
    return 0
  fi
  local domain
  domain="$(read_env_var APP_DOMAIN)"
  if ! getent hosts "$domain" >/dev/null 2>&1; then
    die "DNS lookup failed for APP_DOMAIN=$domain. Point an A/AAAA record to this VPS before deploying."
  fi
  log_info "DNS resolved for $domain."
}

check_ports() {
  if [[ "$SKIP_PORT_CHECK" == "true" ]]; then
    return 0
  fi
  local caddy_running="false"
  local caddy_c
  caddy_c="$(service_container caddy)"
  if docker inspect --format '{{.State.Running}}' "$caddy_c" 2>/dev/null | grep -q '^true$'; then
    caddy_running="true"
  fi
  if [[ "$caddy_running" != "true" ]]; then
    local p80 p443
    p80="$(read_env_var CADDY_HTTP_PORT 2>/dev/null || echo 80)"
    p443="$(read_env_var CADDY_HTTPS_PORT 2>/dev/null || echo 443)"
    for port in "$p80" "$p443"; do
      if ss -tuln 2>/dev/null | awk '{print $5}' | grep -qE "[:.]${port}$"; then
        die "Required port $port is already occupied by another process."
      fi
    done
  fi
}

main() {
  log_info "=== Attendance Manager One-Command VPS Deployment ==="
  validate_prod_git_checkout "$PROJECT_ROOT"
  validate_env_file "$ENV_FILE"
  require_docker_ready

  log_info "Validating merged Compose configuration..."
  compose_cmd config -q

  check_dns
  check_ports
  tag_rollback_images

  log_info "Building production backend and frontend images..."
  compose_cmd build backend frontend

  log_info "Starting PostgreSQL service and waiting for health..."
  compose_cmd up -d --wait db

  local db_c table_count install_mode restore_path
  db_c="$(service_container db)"
  table_count="$(docker exec "$db_c" sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc "SELECT count(*) FROM information_schema.tables WHERE table_schema='\''public'\'';"')"

  if [[ "${table_count:-0}" -eq 0 ]]; then
    install_mode="${INSTALL_MODE:-}"
    restore_path="${RESTORE_BACKUP_PATH:-}"
    if [[ -z "$install_mode" && -f "$DEPLOY_STATE_DIR/install.mode" ]]; then
      install_mode="$(read_env_var INSTALL_MODE "$DEPLOY_STATE_DIR/install.mode" || echo "fresh")"
      restore_path="$(read_env_var RESTORE_BACKUP_PATH "$DEPLOY_STATE_DIR/install.mode" || true)"
    fi
    install_mode="${install_mode:-fresh}"

    if [[ "$install_mode" == "restore" ]]; then
      [[ -n "$restore_path" ]] || die "INSTALL_MODE=restore requires RESTORE_BACKUP_PATH."
      log_info "Empty database detected; executing Mode B (Restore existing installation)..."
      "$SCRIPT_DIR/restore.sh" "$restore_path"
      log_info "Ensuring Alembic head after restore..."
      compose_cmd run --rm --no-deps backend alembic upgrade head
    else
      log_info "Empty database detected; executing Mode A (Fresh installation: alembic upgrade head)..."
      compose_cmd run --rm --no-deps backend alembic upgrade head
    fi
  else
    log_info "Existing database detected ($table_count public tables); preserving data and running alembic upgrade head..."
    compose_cmd run --rm --no-deps backend alembic upgrade head
  fi

  log_info "Starting backend, frontend, and Caddy..."
  compose_cmd up -d --wait backend frontend caddy

  log_info "Verifying container health and API readiness..."
  local backend_c frontend_c caddy_c
  backend_c="$(service_container backend)"
  frontend_c="$(service_container frontend)"
  caddy_c="$(service_container caddy)"

  for c in "$db_c" "$backend_c" "$frontend_c" "$caddy_c"; do
    docker inspect --format '{{.State.Health.Status}}' "$c" | grep -q '^healthy$' || die "Container $c failed health check"
  done

  docker exec "$backend_c" python -c "import urllib.request; assert urllib.request.urlopen('http://127.0.0.1:8000/').status == 200"
  docker exec "$frontend_c" wget -qO- http://127.0.0.1/api/ | grep -q '"status":"ok"' || die "Frontend -> Backend /api/ check failed"

  local docs_code
  docs_code="$(docker exec "$backend_c" python -c "import urllib.request, urllib.error
try:
    r = urllib.request.urlopen('http://127.0.0.1:8000/docs')
    print(r.status)
except urllib.error.HTTPError as e:
    print(e.code)")"
  [[ "$docs_code" == "404" ]] || die "Expected /docs to return 404 in production, got $docs_code"

  local alembic_rev alembic_rev_id commit_sha backend_img_id frontend_img_id
  alembic_rev="$(docker exec "$backend_c" alembic current)"
  alembic_rev_id="$(printf '%s\n' "$alembic_rev" | awk 'NF {print $1; exit}')"
  commit_sha="$(git -C "$PROJECT_ROOT" rev-parse --verify HEAD)"
  backend_img_id="$(docker image inspect --format '{{.Id}}' "${COMPOSE_PROJECT}-backend:latest")"
  frontend_img_id="$(docker image inspect --format '{{.Id}}' "${COMPOSE_PROJECT}-frontend:latest")"
  log_info "Alembic revision: $alembic_rev"

  write_release_metadata "$commit_sha" "$EXPECTED_PROD_BRANCH" "$backend_img_id" "$frontend_img_id" "${alembic_rev_id:-unknown}" "success"

  if [[ "$SKIP_INITIAL_BACKUP" != "true" ]]; then
    "$SCRIPT_DIR/backup.sh"
  fi

  local domain
  domain="$(read_env_var APP_DOMAIN)"
  log_info "=== Deployment Complete ==="
  log_info "URL: https://${domain}"
  log_info "Run './deploy/status.sh' or './deploy/doctor.sh' anytime to inspect system health."
}

main "$@"
