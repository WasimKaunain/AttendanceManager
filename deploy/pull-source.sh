#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib/common.sh
source "$SCRIPT_DIR/lib/common.sh"

TARGET_DIR="$PROJECT_ROOT"
DO_UPDATE="false"
CHECK_SSH_ONLY="false"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --dir)
      TARGET_DIR="$2"
      shift 2
      ;;
    --update)
      DO_UPDATE="true"
      shift
      ;;
    --check-ssh-only)
      CHECK_SSH_ONLY="true"
      shift
      ;;
    *)
      die "Unknown argument: $1"
      ;;
  esac
done

print_deploy_key_instructions() {
  cat >&2 <<EOF

GitHub Read-Only Deploy Key Setup Instructions:
  1. Generate a dedicated key on the VPS:
       ssh-keygen -t ed25519 -C "attendancemanager-vps-deploy" -f "$GIT_SSH_KEY_PATH" -N ""
       chmod 600 "$GIT_SSH_KEY_PATH"
       chmod 644 "${GIT_SSH_KEY_PATH}.pub"
  2. Trust GitHub's SSH host key (do not disable StrictHostKeyChecking):
       mkdir -p "$(dirname "$GIT_SSH_KNOWN_HOSTS")"
       ssh-keyscan -t ed25519 github.com >> "$GIT_SSH_KNOWN_HOSTS"
       chmod 644 "$GIT_SSH_KNOWN_HOSTS"
  3. Add the public key (${GIT_SSH_KEY_PATH}.pub) to GitHub:
       Repo -> Settings -> Deploy keys -> Add deploy key (Read-only, do NOT enable write access).
  4. Verify SSH authentication:
       ssh -i "$GIT_SSH_KEY_PATH" -o IdentitiesOnly=yes -o StrictHostKeyChecking=yes -T git@github.com
EOF
}

configure_ssh_env() {
  if [[ -n "${GIT_SSH_COMMAND:-}" ]]; then
    export GIT_SSH_COMMAND
    return 0
  fi

  if [[ ! -f "$GIT_SSH_KEY_PATH" ]]; then
    log_error "Deploy key not found at: $GIT_SSH_KEY_PATH"
    print_deploy_key_instructions
    exit 1
  fi

  if [[ ! -f "$GIT_SSH_KNOWN_HOSTS" ]] || ! grep -q "github.com" "$GIT_SSH_KNOWN_HOSTS" 2>/dev/null; then
    log_error "GitHub host key not found in $GIT_SSH_KNOWN_HOSTS"
    print_deploy_key_instructions
    exit 1
  fi

  export GIT_SSH_COMMAND="ssh -i $GIT_SSH_KEY_PATH -o IdentitiesOnly=yes -o StrictHostKeyChecking=yes -o UserKnownHostsFile=$GIT_SSH_KNOWN_HOSTS"
}

record_source_commit() {
  local dir="$1"
  local sha
  sha="$(git -C "$dir" rev-parse --verify HEAD)"
  mkdir -p "$DEPLOY_STATE_DIR"
  chmod 750 "$DEPLOY_STATE_DIR"
  printf '%s\n' "$sha" > "$DEPLOY_STATE_DIR/source-commit"
  log_info "Recorded source commit: ${sha:0:12} ($EXPECTED_PROD_BRANCH)"
}

main() {
  command -v git >/dev/null 2>&1 || die "git is not installed."

  if [[ "$CHECK_SSH_ONLY" == "true" ]]; then
    configure_ssh_env
    log_info "SSH deploy-key configuration verified."
    exit 0
  fi

  if [[ ! -e "$TARGET_DIR" ]] || [[ -z "$(ls -A "$TARGET_DIR" 2>/dev/null)" ]]; then
    configure_ssh_env
    mkdir -p "$(dirname "$TARGET_DIR")"
    log_info "Cloning $EXPECTED_GIT_ORIGIN (branch: $EXPECTED_PROD_BRANCH only) into $TARGET_DIR..."
    git clone --branch "$EXPECTED_PROD_BRANCH" --single-branch "$EXPECTED_GIT_ORIGIN" "$TARGET_DIR"
    validate_prod_git_checkout "$TARGET_DIR"
    record_source_commit "$TARGET_DIR"
    exit 0
  fi

  if ! git -C "$TARGET_DIR" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
    die "Directory '$TARGET_DIR' exists and is NOT a Git repository. Refusing to overwrite."
  fi

  validate_prod_git_checkout "$TARGET_DIR"

  if [[ "$DO_UPDATE" == "true" ]]; then
    configure_ssh_env
    log_info "Fetching approved updates from origin/$EXPECTED_PROD_BRANCH..."
    git -C "$TARGET_DIR" fetch origin "$EXPECTED_PROD_BRANCH"
    git -C "$TARGET_DIR" rev-parse --verify "origin/$EXPECTED_PROD_BRANCH" >/dev/null 2>&1 \
      || die "Fetched ref origin/$EXPECTED_PROD_BRANCH is invalid."
    log_info "Applying fast-forward update to origin/$EXPECTED_PROD_BRANCH..."
    git -C "$TARGET_DIR" merge --ff-only "origin/$EXPECTED_PROD_BRANCH" \
      || die "Non-fast-forward update refused. Reconcile via PR on '$EXPECTED_PROD_BRANCH'."
    validate_prod_git_checkout "$TARGET_DIR"
  fi

  record_source_commit "$TARGET_DIR"
}

main "$@"
