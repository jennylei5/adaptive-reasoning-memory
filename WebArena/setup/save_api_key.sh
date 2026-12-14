#!/usr/bin/env bash
set -euo pipefail
source "$(dirname "$0")/admin_env.sh"
umask 077
mkdir -p "$RB_RUNTIME_DIR"
read -r -s -p 'Paste Bailian API Key (hidden), then press Enter: ' rb_private_key
printf '\n'
if [[ -z "$rb_private_key" ]]; then echo 'Empty key; nothing saved.' >&2; exit 1; fi
printf '%s' "$rb_private_key" > "$RB_RUNTIME_DIR/api_key"
chmod 600 "$RB_RUNTIME_DIR/api_key"
unset rb_private_key
echo 'Key saved privately for this project. It was not printed.'
