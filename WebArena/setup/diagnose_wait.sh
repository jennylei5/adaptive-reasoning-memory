#!/usr/bin/env bash
# Read function stacks for one known project task. Never request local variables.
set -euo pipefail
source "$(dirname "$0")/admin_env.sh"
task_pid="${1:?Supply the current task Python PID}"
[[ "$task_pid" =~ ^[0-9]+$ ]] || exit 2
validate_task() {
    local task_command task_directory
    task_command="$(tr '\0' ' ' < "/proc/$task_pid/cmdline")"
    task_directory="$(readlink -f "/proc/$task_pid/cwd")"
    [[ "$task_directory" == "$RB_ROOT/experiment_results/"* &&
       "$task_command" == *"$RB_ROOT/experiment_results/"* &&
       ( "$task_command" == *"/run.py "* || "$task_command" == *" run.py "* ||
         "$task_command" == *"/capture_run.py "* ) ]] || {
        echo 'Refusing to inspect a process outside this project task.' >&2
        exit 2
    }
}
validate_task
diagnostic_venv="$RB_RUNTIME_DIR/diagnostics/venv"
if [[ ! -x "$diagnostic_venv/bin/py-spy" ]]; then
    "$HOME/.local/bin/uv" venv --python "$RB_RUNTIME_DIR/venv/bin/python" "$diagnostic_venv"
    "$HOME/.local/bin/uv" pip install --python "$diagnostic_venv/bin/python" py-spy
fi
validate_task
# Linux may restrict reading a non-child process even when it has the same owner.
# Noninteractive sudo only; never wait for a user's password.
if [[ "${RB_DIAGNOSTIC_SUDO:-0}" == 1 ]]; then
    exec sudo -n "$diagnostic_venv/bin/py-spy" dump --pid "$task_pid" --nonblocking
fi
exec "$diagnostic_venv/bin/py-spy" dump --pid "$task_pid" --nonblocking
