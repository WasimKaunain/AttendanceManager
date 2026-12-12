#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib/common.sh
source "$SCRIPT_DIR/lib/common.sh"

require_docker_ready
validate_env_file "$ENV_FILE"

if [[ $# -eq 0 ]]; then
  compose_cmd restart backend frontend caddy
else
  compose_cmd restart "$@"
fi
sleep 3
"$SCRIPT_DIR/status.sh"
