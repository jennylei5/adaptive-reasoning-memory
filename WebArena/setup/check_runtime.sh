#!/usr/bin/env bash
set -euo pipefail
source "$(dirname "$0")/admin_env.sh"
if [[ -n "${DASHSCOPE_API_KEY:-}" ]]; then
    echo API_KEY_IN_ENV
elif [[ -s "$RB_RUNTIME_DIR/api_key" ]]; then
    echo API_KEY_IN_PRIVATE_FILE
else
    echo API_KEY_MISSING
fi
if [[ -x "$RB_RUNTIME_DIR/venv/bin/python" ]]; then echo PYTHON_READY; else echo PYTHON_MISSING; fi
printf 'Runtime: %s\n' "$RB_RUNTIME_DIR"
