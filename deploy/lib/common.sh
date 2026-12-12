#!/usr/bin/env bash
set -euo pipefail

PROJECT_ROOT="${PROJECT_ROOT:-$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)}"
ENV_FILE="${ENV_FILE:-$PROJECT_ROOT/.env.docker.prod}"
COMPOSE_PROJECT="${COMPOSE_PROJECT:-attendancemanager-prod}"
BACKUP_DIR="${BACKUP_DIR:-$PROJECT_ROOT/backups}"
DEPLOY_STATE_DIR="${DEPLOY_STATE_DIR:-$PROJECT_ROOT/.deploy-state}"

EXPECTED_GIT_ORIGIN="${EXPECTED_GIT_ORIGIN:-git@github.com:WasimKaunain/AttendanceManager.git}"
EXPECTED_PROD_BRANCH="${EXPECTED_PROD_BRANCH:-main}"
GIT_SSH_KEY_PATH="${GIT_SSH_KEY_PATH:-$HOME/.ssh/attendancemanager_deploy}"
GIT_SSH_KNOWN_HOSTS="${GIT_SSH_KNOWN_HOSTS:-$HOME/.ssh/known_hosts}"

RELEASE_CURRENT_FILE="$DEPLOY_STATE_DIR/release-current.json"
RELEASE_PREVIOUS_FILE="$DEPLOY_STATE_DIR/release-previous.json"
RELEASE_HISTORY_LOG="$DEPLOY_STATE_DIR/release-history.jsonl"

COMPOSE_FILES=(
  -f "$PROJECT_ROOT/docker-compose.yml"
  -f "$PROJECT_ROOT/docker-compose.prod.yml"
  -f "$PROJECT_ROOT/docker-compose.vps.yml"
)

log_info()  { printf '[%s] [INFO]  %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*"; }
log_warn()  { printf '[%s] [WARN]  %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*" >&2; }
log_error() { printf '[%s] [ERROR] %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*" >&2; }
die()       { log_error "$*"; exit 1; }

compose_cmd() {
  docker compose -p "$COMPOSE_PROJECT" "${COMPOSE_FILES[@]}" --env-file "$ENV_FILE" "$@"
}

service_container() {
  local svc="$1"
  echo "${COMPOSE_PROJECT}-${svc}-1"
}

read_env_var() {
  local key="$1"
  local file="${2:-$ENV_FILE}"
  python3 -c '
import sys
from pathlib import Path
key, path = sys.argv[1], Path(sys.argv[2])
if not path.is_file():
    sys.exit(1)
for raw in path.read_text(encoding="utf-8").splitlines():
    line = raw.strip()
    if not line or line.startswith("#") or "=" not in line:
        continue
    k, v = line.split("=", 1)
    if k.strip() == key:
        print(v.strip(), end="")
        sys.exit(0)
sys.exit(1)
' "$key" "$file"
}

validate_env_file() {
  local file="${1:-$ENV_FILE}"
  [[ -f "$file" ]] || die "Missing environment file: $file (run ./deploy/configure.sh first)"

  python3 -c '
import base64, os, sys
from pathlib import Path
from urllib.parse import urlparse, unquote

path = Path(sys.argv[1])
env = {}
for raw in path.read_text(encoding="utf-8").splitlines():
    line = raw.strip()
    if not line or line.startswith("#") or "=" not in line:
        continue
    k, v = line.split("=", 1)
    env[k.strip()] = v.strip()

required = [
    "POSTGRES_DB", "POSTGRES_USER", "POSTGRES_PASSWORD", "DATABASE_URL",
    "SECRET_KEY", "PASSWORD_ENCRYPTION_KEY", "APP_DOMAIN", "ACME_EMAIL",
]
missing = [k for k in required if not env.get(k)]
if missing:
    print(f"Missing required variables: {missing}", file=sys.stderr)
    sys.exit(1)

if env["SECRET_KEY"] == "CHANGE_THIS_LATER" or len(env["SECRET_KEY"]) < 32:
    print("SECRET_KEY must be at least 32 characters and non-default.", file=sys.stderr)
    sys.exit(1)

try:
    raw_fernet = base64.urlsafe_b64decode(env["PASSWORD_ENCRYPTION_KEY"].encode("ascii"))
    if len(raw_fernet) != 32:
        raise ValueError("decoded length != 32")
except Exception:
    print("PASSWORD_ENCRYPTION_KEY is not a valid 32-byte urlsafe base64 Fernet key.", file=sys.stderr)
    sys.exit(1)

parsed = urlparse(env["DATABASE_URL"])
if parsed.hostname != "db" or (parsed.port or 5432) != 5432:
    print("DATABASE_URL must target hostname db and port 5432.", file=sys.stderr)
    sys.exit(1)
if unquote(parsed.password or "") != env["POSTGRES_PASSWORD"]:
    print("DATABASE_URL password does not match POSTGRES_PASSWORD.", file=sys.stderr)
    sys.exit(1)
' "$file" || die "Environment validation failed for $file"

  log_info "Environment file validated safely (no secrets printed)."
}

require_docker_ready() {
  command -v docker >/dev/null 2>&1 || die "Docker is not installed. Run sudo ./deploy/bootstrap-vps.sh first."
  docker info >/dev/null 2>&1 || die "Docker daemon is not accessible. Check permissions or systemctl status docker."
  docker compose version >/dev/null 2>&1 || die "Docker Compose plugin is not available."
}

validate_prod_git_checkout() {
  local dir="${1:-$PROJECT_ROOT}"
  command -v git >/dev/null 2>&1 || die "git is not installed."

  git -C "$dir" rev-parse --is-inside-work-tree >/dev/null 2>&1 \
    || die "Directory is not a valid Git checkout: $dir"

  local actual_origin actual_branch dirty head_sha
  actual_origin="$(git -C "$dir" remote get-url origin 2>/dev/null || true)"
  [[ "$actual_origin" == "$EXPECTED_GIT_ORIGIN" ]] \
    || die "Unexpected Git origin '$actual_origin' (expected '$EXPECTED_GIT_ORIGIN')."

  actual_branch="$(git -C "$dir" branch --show-current 2>/dev/null || true)"
  [[ "$actual_branch" == "$EXPECTED_PROD_BRANCH" ]] \
    || die "Production deployment requires branch '$EXPECTED_PROD_BRANCH' (current: '${actual_branch:-detached}'). Refusing to deploy."

  head_sha="$(git -C "$dir" rev-parse --verify HEAD 2>/dev/null || true)"
  [[ -n "$head_sha" ]] || die "Invalid HEAD commit in $dir."

  dirty="$(git -C "$dir" status --porcelain)"
  if [[ -n "$dirty" ]]; then
    log_error "Working tree in $dir has uncommitted or untracked changes:"
    printf '%s\n' "$dirty" >&2
    die "Refusing to proceed with a dirty working tree. Commit/clean changes via PR workflow on '$EXPECTED_PROD_BRANCH'."
  fi

  log_info "Git checkout verified: branch=$actual_branch commit=${head_sha:0:12} clean=true"
}

write_release_metadata() {
  local commit_sha="$1"
  local branch="$2"
  local backend_image_id="$3"
  local frontend_image_id="$4"
  local alembic_rev="$5"
  local result="${6:-success}"

  mkdir -p "$DEPLOY_STATE_DIR"
  chmod 750 "$DEPLOY_STATE_DIR"

  python3 - "$RELEASE_CURRENT_FILE" "$RELEASE_PREVIOUS_FILE" "$RELEASE_HISTORY_LOG" \
    "$commit_sha" "$branch" "$backend_image_id" "$frontend_image_id" "$alembic_rev" "$result" <<'PYEOF'
import datetime, json, os, sys
from pathlib import Path

cur_p, prev_p, hist_p, sha, branch, b_id, f_id, rev, result = [Path(a) if i < 3 else a for i, a in enumerate(sys.argv[1:])]
now_utc = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
ts_compact = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
record = {
    "release_id": f"rel_{ts_compact}_{sha[:12]}",
    "deployed_at_utc": now_utc,
    "branch": branch,
    "commit_sha": sha,
    "backend_image_id": b_id,
    "frontend_image_id": f_id,
    "alembic_revision": rev,
    "result": result,
}

def atomic_write(target: Path, data: dict) -> None:
    tmp = target.with_name(f".{target.name}.tmp.{os.getpid()}")
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2)
        fh.write("\n")
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, target)

if result == "success" and cur_p.is_file():
    try:
        prev_data = json.loads(cur_p.read_text(encoding="utf-8"))
        if prev_data.get("result") == "success":
            atomic_write(prev_p, prev_data)
    except Exception:
        pass

if result == "success":
    atomic_write(cur_p, record)

with open(hist_p, "a", encoding="utf-8") as hfh:
    hfh.write(json.dumps(record) + "\n")
    hfh.flush()
    os.fsync(hfh.fileno())
PYEOF

  log_info "Release metadata recorded atomically (commit=${commit_sha:0:12}, alembic=$alembic_rev, result=$result)."
}
