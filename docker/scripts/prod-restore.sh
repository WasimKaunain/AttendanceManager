#!/usr/bin/env bash
set -euo pipefail

if [[ $# -ne 1 ]]; then
  echo "Usage: $0 <path-to-backup.dump>" >&2
  exit 1
fi

BACKUP_FILE="$1"
CONTAINER="attendancemanager-prod-db-1"

if [[ ! -s "$BACKUP_FILE" ]]; then
  echo "ERROR: Backup file missing or empty: $BACKUP_FILE" >&2
  exit 1
fi

if [[ -f "${BACKUP_FILE}.sha256" ]]; then
  echo "[prod-restore] Verifying SHA-256 checksum..."
  EXPECTED_SHA="$(awk '{print $1}' "${BACKUP_FILE}.sha256")"
  ACTUAL_SHA="$(sha256sum "$BACKUP_FILE" | awk '{print $1}')"
  if [[ "$EXPECTED_SHA" != "$ACTUAL_SHA" ]]; then
    echo "ERROR: Checksum mismatch! expected=$EXPECTED_SHA actual=$ACTUAL_SHA" >&2
    exit 1
  fi
  echo "[prod-restore] Checksum verified."
fi

if ! docker inspect --format '{{.State.Health.Status}}' "$CONTAINER" 2>/dev/null | grep -q '^healthy$'; then
  echo "ERROR: $CONTAINER is not running/healthy." >&2
  exit 1
fi

echo "[prod-restore] Checking archive readability..."
docker exec -i "$CONTAINER" pg_restore --list < "$BACKUP_FILE" >/dev/null

TABLE_COUNT="$(docker exec "$CONTAINER" sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc "SELECT count(*) FROM information_schema.tables WHERE table_schema='\''public'\'';"')"
if [[ "${TABLE_COUNT:-1}" -ne 0 ]]; then
  echo "ERROR: Target database is NOT empty ($TABLE_COUNT public tables exist)." >&2
  echo "Refusing to restore into a non-empty database. Use a fresh empty volume or an explicitly reviewed recovery procedure." >&2
  exit 1
fi

echo "WARNING: This will restore $BACKUP_FILE into $CONTAINER (schema: public)."
read -r -p "Type RESTORE to continue: " CONFIRM
if [[ "$CONFIRM" != "RESTORE" ]]; then
  echo "Aborted."
  exit 1
fi

docker exec -i "$CONTAINER" sh -c 'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --schema=public --no-owner --no-acl --exit-on-error' < "$BACKUP_FILE"
echo "[prod-restore] Restore completed cleanly."
