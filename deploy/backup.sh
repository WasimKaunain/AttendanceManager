#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib/common.sh
source "$SCRIPT_DIR/lib/common.sh"

require_docker_ready
mkdir -p "$BACKUP_DIR"

DB_CONTAINER="$(service_container db)"
if ! docker inspect --format '{{.State.Health.Status}}' "$DB_CONTAINER" 2>/dev/null | grep -q '^healthy$'; then
  die "$DB_CONTAINER is not running/healthy."
fi

TS="$(date +%Y%m%d_%H%M%S)"
BACKUP_FILE="$BACKUP_DIR/attendance_db_prod_${TS}.dump"
SHA_FILE="${BACKUP_FILE}.sha256"

if [[ -e "$BACKUP_FILE" ]]; then
  die "Refusing to overwrite existing backup: $BACKUP_FILE"
fi

log_info "Creating custom-format PostgreSQL backup from $DB_CONTAINER..."
docker exec "$DB_CONTAINER" sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" --format=custom --no-owner --no-privileges' > "$BACKUP_FILE"

if [[ ! -s "$BACKUP_FILE" ]]; then
  rm -f "$BACKUP_FILE"
  die "Backup file is empty: $BACKUP_FILE"
fi

log_info "Verifying archive readability via pg_restore --list..."
docker exec -i "$DB_CONTAINER" pg_restore --list < "$BACKUP_FILE" >/dev/null

sha256sum "$BACKUP_FILE" > "$SHA_FILE"
SIZE_BYTES="$(stat -c%s "$BACKUP_FILE")"
SHA_VAL="$(awk '{print $1}' "$SHA_FILE")"

log_info "Backup created and verified: file=$BACKUP_FILE size=${SIZE_BYTES}B sha256=$SHA_VAL"

# Retention pruning: keep at least the newest N verified backups (never delete newest)
RETENTION="${BACKUP_RETENTION_COUNT:-$(read_env_var BACKUP_RETENTION_COUNT 2>/dev/null || echo 10)}"
if [[ "$RETENTION" =~ ^[0-9]+$ ]] && [[ "$RETENTION" -ge 1 ]]; then
  mapfile -t ALL_DUMPS < <(ls -1t "$BACKUP_DIR"/attendance_db_prod_*.dump 2>/dev/null || true)
  if (( ${#ALL_DUMPS[@]} > RETENTION )); then
    for old_dump in "${ALL_DUMPS[@]:$RETENTION}"; do
      [[ "$old_dump" == "$BACKUP_FILE" ]] && continue
      log_info "Pruning old backup beyond retention ($RETENTION): $old_dump"
      rm -f "$old_dump" "${old_dump}.sha256"
    done
  fi
fi
