#!/usr/bin/env bash
# Source this file from WSL. API keys are supplied by the terminal, never this file.
RB_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
export RB_ROOT
# Python/Chromium perform poorly on /mnt/c. This NEW directory holds only this
# project's installed runtime; source code and experiment outputs stay in RB_ROOT.
export RB_RUNTIME_DIR="${RB_RUNTIME_DIR:-$HOME/.local/share/reasoning-bank-main-qwen}"
export QWEN_BASE_URL="${QWEN_BASE_URL:-https://cn-beijing.maas.qianwenaiapi.com/compatible-mode/v1}"
export QWEN_LLM_MODEL="${QWEN_LLM_MODEL:-qwen3.7-flash}"
export QWEN_EMBEDDING_MODEL="${QWEN_EMBEDDING_MODEL:-qwen3.7-text-embedding}"
export QWEN_EMBEDDING_DIMENSIONS="${QWEN_EMBEDDING_DIMENSIONS:-2560}"
export QWEN_ENABLE_THINKING="${QWEN_ENABLE_THINKING:-true}"
export QWEN_TOKENIZER="${QWEN_TOKENIZER:-Qwen/Qwen3-0.6B}"
export RB_EMBEDDING_PROVIDER=qwen
export UV_CACHE_DIR="$RB_RUNTIME_DIR/cache/uv"
export UV_PYTHON_INSTALL_DIR="$RB_RUNTIME_DIR/python"
export HF_HOME="$RB_RUNTIME_DIR/huggingface"
export PLAYWRIGHT_BROWSERS_PATH="$RB_RUNTIME_DIR/ms-playwright"
export NLTK_DATA="$RB_RUNTIME_DIR/nltk_data"
# Only shopping_admin is run. Other URLs satisfy the harness's required variables.
export WA_SHOPPING_ADMIN="${WA_SHOPPING_ADMIN:-http://localhost:18020/admin}"
export WA_SHOPPING=http://localhost:17770
export WA_REDDIT=http://localhost:19999
export WA_GITLAB=http://localhost:18023
export WA_WIKIPEDIA=http://localhost:18888/wikipedia_en_all_maxi_2022-05/A/User:The_other_Kiwix_guy/Landing
export WA_MAP=http://localhost:13000
export WA_HOMEPAGE=http://localhost:14399
for rb_site in SHOPPING SHOPPING_ADMIN REDDIT GITLAB WIKIPEDIA MAP HOMEPAGE; do
    rb_wa="WA_$rb_site"
    export "$rb_site=${!rb_wa}"
done
# The repository's third_party evaluator has different grading rules; exclude it.
export PYTHONPATH="$RB_ROOT/WebArena"
if [[ -f "$RB_RUNTIME_DIR/venv/bin/activate" ]]; then
    source "$RB_RUNTIME_DIR/venv/bin/activate"
fi
