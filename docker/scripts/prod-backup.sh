#!/usr/bin/env bash
set -euo pipefail

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
BACKUP_DIR="$PROJECT_ROOT/backups"
CONTAINER="attendancemanager-prod-db-1"

mkdir -p "$BACKUP_DIR"

if ! docker inspect --format '{{.State.Health.Status}}' "$CONTAINER" 2>/dev/null | grep -q '^healthy$'; then
  echo "ERROR: $CONTAINER is not running/healthy." >&2
  exit 1
fi

TS="$(date +%Y%m%d_%H%M%S)"
BACKUP_FILE="$BACKUP_DIR/attendance_db_prod_${TS}.dump"
SHA_FILE="${BACKUP_FILE}.sha256"

if [[ -e "$BACKUP_FILE" ]]; then
  echo "ERROR: Refusing to overwrite existing backup: $BACKUP_FILE" >&2
  exit 1
fi

echo "[prod-backup] Creating custom-format PostgreSQL backup..."
docker exec "$CONTAINER" sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" --format=custom --no-owner --no-privileges' > "$BACKUP_FILE"

if [[ ! -s "$BACKUP_FILE" ]]; then
  echo "ERROR: Backup file is empty: $BACKUP_FILE" >&2
  rm -f "$BACKUP_FILE"
  exit 1
fi

echo "[prod-backup] Verifying archive readability with pg_restore --list..."
docker exec -i "$CONTAINER" pg_restore --list < "$BACKUP_FILE" >/dev/null

sha256sum "$BACKUP_FILE" > "$SHA_FILE"
SIZE_BYTES="$(stat -c%s "$BACKUP_FILE")"
SHA_VAL="$(awk '{print $1}' "$SHA_FILE")"

echo "[prod-backup] Backup created and verified:"
echo "  file:   $BACKUP_FILE"
echo "  size:   ${SIZE_BYTES} bytes"
echo "  sha256: $SHA_VAL"
