#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib/common.sh
source "$SCRIPT_DIR/lib/common.sh"

main() {
  log_info "=== Attendance Manager Application Image Rollback ==="
  log_warn "NOTE: Application rollback restores previous Docker images and NEVER downgrades the database schema automatically."
  validate_env_file "$ENV_FILE"
  require_docker_ready

  [[ -f "$RELEASE_PREVIOUS_FILE" ]] || die "No previous successful release metadata found at: $RELEASE_PREVIOUS_FILE"

  local prev_backend_id prev_frontend_id prev_alembic_rev prev_commit_sha prev_release_id
  read -r prev_backend_id prev_frontend_id prev_alembic_rev prev_commit_sha prev_release_id < <(
    python3 -c '
import json, sys
from pathlib import Path
d = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
print(
    d.get("backend_image_id", ""),
    d.get("frontend_image_id", ""),
    d.get("alembic_revision", ""),
    d.get("commit_sha", ""),
    d.get("release_id", ""),
)
' "$RELEASE_PREVIOUS_FILE"
  )

  [[ -n "$prev_backend_id" && -n "$prev_frontend_id" ]] \
    || die "Previous release metadata is missing backend_image_id or frontend_image_id."

  docker image inspect "$prev_backend_id" >/dev/null 2>&1 \
    || die "Previous backend image ID not found locally: $prev_backend_id"
  docker image inspect "$prev_frontend_id" >/dev/null 2>&1 \
    || die "Previous frontend image ID not found locally: $prev_frontend_id"

  local backend_c current_db_rev
  backend_c="$(service_container backend)"
  if docker inspect --format '{{.State.Running}}' "$backend_c" 2>/dev/null | grep -q '^true$'; then
    current_db_rev="$(docker exec "$backend_c" alembic current | awk 'NF {print $1; exit}')"
  else
    current_db_rev="$(compose_cmd run --rm --no-deps backend alembic current | awk 'NF {print $1; exit}')"
  fi

  if [[ -n "$prev_alembic_rev" && -n "$current_db_rev" && "$current_db_rev" != "$prev_alembic_rev" ]]; then
    if [[ "${FORCE_SCHEMA_COMPAT:-false}" != "true" ]]; then
      die "Refusing rollback: current DB revision '$current_db_rev' differs from previous release revision '$prev_alembic_rev'. Automatic Alembic downgrade is disabled; verify schema compatibility first or restore from backup."
    fi
    log_warn "Proceeding across schema difference ($current_db_rev vs $prev_alembic_rev) due to FORCE_SCHEMA_COMPAT=true."
  fi

  docker tag "$prev_backend_id" "${COMPOSE_PROJECT}-backend:latest"
  docker tag "$prev_frontend_id" "${COMPOSE_PROJECT}-frontend:latest"
  log_info "Re-tagged previous images for release $prev_release_id (commit=${prev_commit_sha:0:12})."

  compose_cmd up -d --no-deps --wait backend frontend
  "$SCRIPT_DIR/status.sh"

  python3 - "$RELEASE_HISTORY_LOG" "$prev_release_id" "$prev_commit_sha" "$prev_backend_id" "$prev_frontend_id" "${current_db_rev:-unknown}" <<'PYEOF'
import datetime, json, os, sys
from pathlib import Path
hist_p, rel_id, sha, b_id, f_id, rev = sys.argv[1:]
entry = {
    "event": "rollback",
    "target_release_id": rel_id,
    "rolled_back_at_utc": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    "commit_sha": sha,
    "backend_image_id": b_id,
    "frontend_image_id": f_id,
    "alembic_revision": rev,
    "result": "rolled_back",
}
with open(Path(hist_p), "a", encoding="utf-8") as fh:
    fh.write(json.dumps(entry) + "\n")
    fh.flush()
    os.fsync(fh.fileno())
PYEOF

  log_info "Rollback complete (previous release metadata preserved)."
}

main "$@"
