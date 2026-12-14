"""Retire only a paused scheduler after its original task has safely finished."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import signal
import time

PROJECT = Path(__file__).resolve().parents[2]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    parser.add_argument("method", choices=["reasoningbank", "no_memory"])
    parser.add_argument("--record", default="performance_handoff.json")
    args = parser.parse_args()
    root = args.root.resolve()
    if not root.is_relative_to(PROJECT):
        raise RuntimeError("Run must be inside this project")
    record_path = (root / "logs" / args.record).resolve()
    if record_path.parent != (root / "logs").resolve():
        raise RuntimeError("Handoff record must be directly inside this run's logs")
    record = json.loads(record_path.read_text())
    entry = record[args.method]
    if entry.get("scheduler_retired_utc"):
        raise RuntimeError("Scheduler already retired; do not signal an old PID")
    scheduler = entry["paused_scheduler_pid"]
    actor = entry["active_actor_pid"]
    state = Path(f"/proc/{scheduler}/status").read_text()
    actor_state = Path(f"/proc/{actor}/status").read_text()
    command = Path(f"/proc/{scheduler}/cmdline").read_bytes().replace(b"\0", b" ").decode()
    current = json.loads((root / f"logs/full-{args.method}.status.json").read_text())
    if (current["pid"] != entry["worker_pid"] or "\nState:\tT" not in state
            or f"PPid:\t{scheduler}\n" not in actor_state or "\nState:\tZ" not in actor_state
            or str(root / "results/full" / args.method) not in command
            or not ("pipeline_memory.py" in command or "capture_pipeline.py" in command)):
        raise RuntimeError("Scheduler/task identity or completed-child state does not match; no signal sent")
    task = root / "results/full" / args.method / f"webarena.{entry['task_id']}"
    if not (task / "trajectory_complete.json").exists():
        raise RuntimeError("No completed trajectory marker; no signal sent")
    summary = json.loads((task / "summary_info.json").read_text())
    if summary.get("err_msg"):
        raise RuntimeError("Task has an execution error; no signal sent")
    os.kill(scheduler, signal.SIGTERM)
    os.kill(scheduler, signal.SIGCONT)
    for _ in range(100):
        current = json.loads((root / f"logs/full-{args.method}.status.json").read_text())
        if current.get("state") == "error":
            break
        time.sleep(0.1)
    else:
        raise RuntimeError("Scheduler signaled; worker status has not confirmed exit yet")
    entry.update(scheduler_retired_utc=datetime.now(timezone.utc).isoformat(),
                 actor_finished_naturally=True, trajectory_error=None,
                 next_action="resume_existing_run_with_updated_operational_wrapper")
    record_path.write_text(json.dumps(record, indent=2), encoding="utf-8")
    print(json.dumps({"method": args.method, "completed_actor_task": entry["task_id"],
                      "retired_scheduler": scheduler, "website_reset": False, "actor_killed": False}))


if __name__ == "__main__":
    main()
