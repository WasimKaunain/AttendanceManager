#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib/common.sh
source "$SCRIPT_DIR/lib/common.sh"

require_docker_ready
[[ -f "$ENV_FILE" ]] || die "Missing env file: $ENV_FILE"

log_info "Stopping application containers (volumes will be preserved)..."
compose_cmd down --remove-orphans
log_info "Stack stopped cleanly. Persistent volumes preserved."
