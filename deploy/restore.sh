#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib/common.sh
source "$SCRIPT_DIR/lib/common.sh"

if [[ $# -lt 1 ]]; then
  die "Usage: $0 <path-to-backup.dump>"
fi

BACKUP_FILE="$1"
[[ -s "$BACKUP_FILE" ]] || die "Backup file missing or empty: $BACKUP_FILE"

require_docker_ready
DB_CONTAINER="$(service_container db)"

if [[ -f "${BACKUP_FILE}.sha256" ]]; then
  log_info "Verifying SHA-256 checksum..."
  EXPECTED_SHA="$(awk '{print $1}' "${BACKUP_FILE}.sha256")"
  ACTUAL_SHA="$(sha256sum "$BACKUP_FILE" | awk '{print $1}')"
  if [[ "$EXPECTED_SHA" != "$ACTUAL_SHA" ]]; then
    die "Checksum mismatch! expected=$EXPECTED_SHA actual=$ACTUAL_SHA"
  fi
  log_info "Checksum verified."
else
  log_warn "No .sha256 sidecar found for $BACKUP_FILE; proceeding with pg_restore --list check."
fi

if ! docker inspect --format '{{.State.Health.Status}}' "$DB_CONTAINER" 2>/dev/null | grep -q '^healthy$'; then
  die "$DB_CONTAINER is not running/healthy."
fi

log_info "Validating custom-format archive TOC..."
docker exec -i "$DB_CONTAINER" pg_restore --list < "$BACKUP_FILE" >/dev/null

TABLE_COUNT="$(docker exec "$DB_CONTAINER" sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc "SELECT count(*) FROM information_schema.tables WHERE table_schema='\''public'\'';"')"
if [[ "${TABLE_COUNT:-1}" -ne 0 ]]; then
  die "Target database in $DB_CONTAINER is NOT empty ($TABLE_COUNT public tables exist). Refusing to overwrite."
fi

CONFIRM="${RESTORE_CONFIRM:-}"
if [[ "$CONFIRM" != "RESTORE" ]]; then
  echo "WARNING: This will restore $BACKUP_FILE into $DB_CONTAINER (schema: public)."
  read -r -p "Type RESTORE to continue: " CONFIRM
fi
[[ "$CONFIRM" == "RESTORE" ]] || die "Restore aborted."

log_info "Restoring backup into $DB_CONTAINER..."
docker exec -i "$DB_CONTAINER" sh -c 'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --schema=public --no-owner --no-acl --exit-on-error' < "$BACKUP_FILE"

REV="$(docker exec "$DB_CONTAINER" sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc "SELECT version_num FROM alembic_version LIMIT 1;"' 2>/dev/null || echo "unknown")"
NEW_TABLES="$(docker exec "$DB_CONTAINER" sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc "SELECT count(*) FROM information_schema.tables WHERE table_schema='\''public'\'';"')"
log_info "Restore completed cleanly: public_tables=$NEW_TABLES alembic_version=$REV"
