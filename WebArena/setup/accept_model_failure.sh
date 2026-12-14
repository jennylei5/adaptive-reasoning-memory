#!/usr/bin/env bash
set -euo pipefail
source "$(dirname "$0")/admin_env.sh"
cd "$RB_ROOT"
exec "$RB_RUNTIME_DIR/venv/bin/python" -u WebArena/setup/accept_model_failure.py "$@"
