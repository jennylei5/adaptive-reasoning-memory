#!/usr/bin/env bash
set -euo pipefail
source "$(dirname "$0")/admin_env.sh"
method="${1:-both}"
size="${2:-smoke}"
tag="${3:-baseline-v1}"
case "$method" in both) methods=(no_memory reasoningbank);; no_memory|reasoningbank) methods=("$method");; *) echo 'Method: both, no_memory, reasoningbank' >&2; exit 1;; esac
case "$size" in smoke) slice=(--end_index 2);; full) slice=();; *) echo 'Size: smoke or full' >&2; exit 1;; esac
if [[ ! "$tag" =~ ^[a-zA-Z0-9_-]+$ ]]; then echo 'Use a simple tag: letters, numbers, underscore, hyphen.' >&2; exit 1; fi
PY="$RB_RUNTIME_DIR/venv/bin/python"
if [[ ! -x "$PY" ]]; then echo 'First run: bash WebArena/setup/install_qwen.sh' >&2; exit 1; fi
for mode in "${methods[@]}"; do
    output="$RB_ROOT/WebArena/runs/admin_qwen37/$tag/$size/$mode"
    if [[ -e "$output" ]]; then echo "Run already exists: $output. Supply a new third-argument tag." >&2; exit 1; fi
done
if [[ -z "${DASHSCOPE_API_KEY:-}" ]]; then
    read -r -s -p 'Paste your Bailian API Key (hidden; Enter to continue): ' DASHSCOPE_API_KEY
    echo
    export DASHSCOPE_API_KEY
fi
if [[ -z "$DASHSCOPE_API_KEY" ]]; then echo 'API Key is empty.' >&2; exit 1; fi
cd "$RB_ROOT/WebArena"
"$PY" setup/prepare_data.py
for mode in "${methods[@]}"; do
    # Explicit fresh website state and an empty, independent memory bank per method.
    powershell.exe -NoProfile -ExecutionPolicy Bypass -File "$(wslpath -w "$RB_ROOT/WebArena/setup/setup_admin.ps1")" -Action Reset
    "$PY" setup/preflight.py --api
    output="$RB_ROOT/WebArena/runs/admin_qwen37/$tag/$size/$mode"
    "$PY" pipeline_memory.py --website shopping_admin --memory_mode "$mode" \
        --model "$QWEN_LLM_MODEL" --embedding_provider qwen --output_dir "$output" "${slice[@]}"
    "$PY" summarize_results.py "$output"
done
