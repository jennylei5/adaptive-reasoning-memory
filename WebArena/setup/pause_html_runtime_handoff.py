"""Pause only the RB scheduler; let its current actor finish before upgrading."""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import signal

PROJECT = Path(__file__).resolve().parents[2]
ROOT = PROJECT / "experiment_results/admin_20261204_0155/attempt02"


def children(pid):
    return [int(value) for value in Path(f"/proc/{pid}/task/{pid}/children").read_text().split()]


def command(pid):
    return Path(f"/proc/{pid}/cmdline").read_bytes().decode().split("\0")[:-1]


def main():
    record_path = ROOT / "logs/html_runtime_handoff.json"
    if record_path.exists():
        raise RuntimeError("Handoff already recorded; never signal an old PID")
    status = json.loads((ROOT / "logs/full-reasoningbank.status.json").read_text())
    if status.get("state") != "running" or status.get("pid") != 355037:
        raise RuntimeError("Expected the known original RB worker")
    output = str(ROOT / "results/full/reasoningbank")
    schedulers = [pid for pid in children(status["pid"]) if
                  str(PROJECT / "WebArena/setup/capture_pipeline.py") in command(pid) and output in command(pid)]
    if len(schedulers) != 1:
        raise RuntimeError("Expected exactly one project scheduler")
    scheduler = schedulers[0]
    actors = [pid for pid in children(scheduler) if any(
        arg.startswith(str(ROOT / "instrumentation")) and arg.endswith("/capture_run.py") for arg in command(pid))]
    if len(actors) != 1:
        raise RuntimeError("Wait for an active actor; do not pause a memory commit")
    actor = actors[0]
    arguments = command(actor)
    task = arguments[arguments.index("--task_name") + 1]
    if not re.fullmatch(r"webarena\.\d+", task) or arguments[arguments.index("--results_path") + 1] != output:
        raise RuntimeError("Actor identity differs from this run")
    entry = {"worker_pid": status["pid"], "paused_scheduler_pid": scheduler,
        "active_actor_pid": actor, "task_id": int(task.split(".")[1]),
        "started_utc": datetime.now(timezone.utc).isoformat(),
        "reason": "install_same_single_HTML_load_recovery_for_both_methods",
        "actor_killed": False, "website_reset": False}
    # Reserve the one-time action before signaling. The actor's parent remains
    # alive and paused, so a naturally finished child remains inspectable.
    record_path.write_text(json.dumps({"reasoningbank": entry}, indent=2), encoding="utf-8")
    os.kill(scheduler, signal.SIGSTOP)
    print(json.dumps(entry))


if __name__ == "__main__":
    main()
