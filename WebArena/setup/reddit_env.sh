#!/usr/bin/env bash
# Source from WSL with a method and optional setup root. Does not start experiments.
if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
    echo 'Source this file: source WebArena/setup/reddit_env.sh METHOD' >&2
    exit 2
fi
source "$(dirname "${BASH_SOURCE[0]}")/admin_env.sh"
case "${1:-}" in
    reasoningbank) rb_reddit_port=19020 ;;
    no_memory) rb_reddit_port=19021 ;;
    adaptive) rb_reddit_port=19022 ;;
    *) echo 'Method must be reasoningbank, no_memory, or adaptive.' >&2; return 2 ;;
esac
rb_reddit_method="$1"
export WA_REDDIT="http://localhost:$rb_reddit_port"
export REDDIT="$WA_REDDIT"
export RB_CONFIG_DIR="$RB_ROOT/experiment_results/reddit_qwen37_setup/configs/$rb_reddit_method"
export RB_WEBSITE_ENVIRONMENT_FILE="$RB_ROOT/experiment_results/reddit_qwen37_setup/environments/$rb_reddit_method.json"
unset rb_reddit_port rb_reddit_method
