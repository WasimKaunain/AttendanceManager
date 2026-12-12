#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib/common.sh
source "$SCRIPT_DIR/lib/common.sh"

require_docker_ready
[[ -f "$ENV_FILE" ]] || die "Missing env file: $ENV_FILE"

if [[ $# -eq 0 ]]; then
  compose_cmd logs --tail=100 -f
else
  compose_cmd logs --tail=100 -f "$@"
fi
