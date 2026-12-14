#!/usr/bin/env bash
set -euo pipefail
source "$(dirname "$0")/admin_env.sh"
export WA_SHOPPING_ADMIN=http://localhost:18021/admin
export SHOPPING_ADMIN="$WA_SHOPPING_ADMIN"
export RB_CONFIG_DIR="$RB_ROOT/experiment_results/admin_20261204_0155/configs/no_memory"
cd "$RB_ROOT/WebArena"
python -u setup/prepare_data.py
python -u setup/preflight.py
