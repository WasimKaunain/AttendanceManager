#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib/common.sh
source "$SCRIPT_DIR/lib/common.sh"

main() {
  log_info "=== Attendance Manager Safe Application Update ==="
  validate_prod_git_checkout "$PROJECT_ROOT"
  validate_env_file "$ENV_FILE"
  require_docker_ready
  compose_cmd config -q

  local db_c backend_c
  db_c="$(service_container db)"
  backend_c="$(service_container backend)"
  docker inspect --format '{{.State.Health.Status}}' "$db_c" 2>/dev/null | grep -q '^healthy$' \
    || die "$db_c is not running/healthy. Run ./deploy/deploy.sh for initial setup."

  if [[ "${SKIP_GIT_PULL:-false}" != "true" ]]; then
    log_info "Step 1: Fetching approved fast-forward changes from origin/$EXPECTED_PROD_BRANCH..."
    "$SCRIPT_DIR/pull-source.sh" --dir "$PROJECT_ROOT" --update
  else
    log_info "Step 1: Skipping Git fetch (SKIP_GIT_PULL=true)."
  fi

  log_info "Step 2: Creating pre-update verified database backup..."
  "$SCRIPT_DIR/backup.sh"

  for svc in backend frontend; do
    local img="${COMPOSE_PROJECT}-${svc}:latest"
    if docker image inspect "$img" >/dev/null 2>&1; then
      docker tag "$img" "${COMPOSE_PROJECT}-${svc}:rollback-prev"
      log_info "Retained previous image: ${COMPOSE_PROJECT}-${svc}:rollback-prev"
    fi
  done

  log_info "Step 3: Building updated backend and frontend images..."
  compose_cmd build backend frontend

  log_info "Step 4: Applying pending Alembic migrations (if any)..."
  compose_cmd run --rm --no-deps backend alembic upgrade head

  log_info "Step 5: Recreating backend and frontend (database untouched)..."
  compose_cmd up -d --no-deps --wait backend frontend

  log_info "Step 6: Verifying service health and recording release metadata..."
  "$SCRIPT_DIR/status.sh"

  local alembic_rev_id commit_sha backend_img_id frontend_img_id
  alembic_rev_id="$(docker exec "$backend_c" alembic current | awk 'NF {print $1; exit}')"
  commit_sha="$(git -C "$PROJECT_ROOT" rev-parse --verify HEAD)"
  backend_img_id="$(docker image inspect --format '{{.Id}}' "${COMPOSE_PROJECT}-backend:latest")"
  frontend_img_id="$(docker image inspect --format '{{.Id}}' "${COMPOSE_PROJECT}-frontend:latest")"
  write_release_metadata "$commit_sha" "$EXPECTED_PROD_BRANCH" "$backend_img_id" "$frontend_img_id" "${alembic_rev_id:-unknown}" "success"

  log_info "Update complete."
}

main "$@"
