#!/usr/bin/env bash
set -euo pipefail
source "$(dirname "$0")/admin_env.sh"
export UV_LINK_MODE=copy
export UV_CONCURRENT_DOWNLOADS=8
export UV_CONCURRENT_INSTALLS=8
umask 077
mkdir -p "$RB_RUNTIME_DIR"
UV="${UV_BIN:-$HOME/.local/bin/uv}"
if [[ ! -x "$UV" ]]; then
    echo 'uv is required in WSL; set UV_BIN to its executable path.' >&2
    exit 1
fi
if [[ ! -x "$RB_RUNTIME_DIR/venv/bin/python" ]]; then
    "$UV" venv --python 3.13 "$RB_RUNTIME_DIR/venv"
fi
PY="$RB_RUNTIME_DIR/venv/bin/python"
# API inference needs no CUDA/model weights. Torch is used for cosine similarity only.
"$UV" pip install --python "$PY" torch==2.7.1 --index-url https://download.pytorch.org/whl/cpu
"$UV" pip install --python "$PY" -r "$RB_ROOT/WebArena/requirements-qwen.txt" \
    --override "$RB_ROOT/WebArena/setup/compat-qwen.txt"
# Reuse the browser just downloaded for this project rather than fetch it twice.
if [[ ! -d "$PLAYWRIGHT_BROWSERS_PATH" && -d "$RB_ROOT/.cache/ms-playwright" ]]; then
    cp -a "$RB_ROOT/.cache/ms-playwright" "$PLAYWRIGHT_BROWSERS_PATH"
fi
"$PY" -m playwright install chromium
"$PY" "$RB_ROOT/WebArena/setup/prepare_data.py"
"$UV" pip freeze --python "$PY" > "$RB_ROOT/WebArena/setup/installed-qwen.txt"
echo 'Python environment installed. Next: bash WebArena/setup/run_admin.sh both smoke'
