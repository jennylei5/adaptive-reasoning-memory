"""Resume graceful checkpoint-time stops until the authorized baseline set ends.

This observer never resets sites, changes algorithms, skips tasks or retries
unknown failures. Those remain visible for the active agent to diagnose.
"""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
import time

PROJECT = Path(__file__).resolve().parents[2]


def read(path):
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def monitor(root):
    launched = set()
    events = root / "logs/checkpoint_continuations.jsonl"
    while True:
        policy = read(root / "continuation_policy.json")
        if not policy.get("enabled"):
            return
        all_complete = True
        for method in ("reasoningbank", "no_memory"):
            output = root / "results/full" / method
            metrics = read(output / "metrics.json")
            if metrics.get("complete") and metrics.get("completed") == 182:
                continue
            all_complete = False
            status = read(root / "logs" / f"full-{method}.status.json")
            if status.get("state") != "error" or not (output / "deadline_reached.json").exists():
                continue
            # A prior stop marker remains after resuming. Only resume a given
            # ended worker once, and never turn an unrelated new error into a retry.
            marker = read(output / "deadline_reached.json")
            identity = (method, status.get("pid"))
            if identity in launched or not marker:
                continue
            pid = status.get("pid")
            if pid:
                try:
                    os.kill(pid, 0)
                    continue
                except ProcessLookupError:
                    pass
            logfiles = sorted((root / "logs").glob(f"full-{method}*.log"), key=lambda p: p.stat().st_mtime)
            tail = logfiles[-1].read_text(encoding="utf-8", errors="replace")[-18000:] if logfiles else ""
            if "Authorized overnight window ended; no new task started." not in tail:
                continue
            command = [sys.executable, "-u", PROJECT / "WebArena/setup/overnight.py", "launch-worker",
                       "--root", root, "--stage", "full", "--method", method, "--resume"]
            subprocess.run([str(arg) for arg in command], cwd=PROJECT, check=True)
            launched.add(identity)
            with events.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps({"utc": datetime.now(timezone.utc).isoformat(), "method": method,
                    "prior_pid": pid, "reason": "finish_previously_authorized_182_task_baseline",
                    "website_reset": False, "new_deadline": None}) + "\n")
        if all_complete:
            (root / "both_baselines_complete.json").write_text(json.dumps(
                {"utc": datetime.now(timezone.utc).isoformat(), "adaptive_eligible": True}), encoding="utf-8")
            return
        time.sleep(10)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["launch", "monitor"])
    parser.add_argument("root", type=Path)
    args = parser.parse_args()
    root = args.root.resolve()
    if not root.is_relative_to(PROJECT):
        raise RuntimeError("Results must be inside this project")
    if args.action == "monitor":
        monitor(root)
    else:
        with (root / "logs/continuation_observer.log").open("a", encoding="utf-8") as log:
            child = subprocess.Popen([sys.executable, "-u", __file__, "monitor", str(root)],
                cwd=PROJECT, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                start_new_session=True)
        print(json.dumps({"continuation_observer_pid": child.pid, "root": str(root)}))
