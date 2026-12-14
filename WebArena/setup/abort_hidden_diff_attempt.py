"""Preserve and stop only the confirmed old ReasoningBank worker session."""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import signal
import time

PROJECT = Path(__file__).resolve().parents[2]
root = PROJECT / "experiment_results/admin_20261204_0155/attempt02"
status_file = root / "logs/full-reasoningbank.status.json"
status = json.loads(status_file.read_text())
if status["pid"] != 239903 or os.getpgid(240233) != 239903 or os.getsid(240233) != 239903:
    raise RuntimeError("Old worker identity changed; no signal sent")
command = Path("/proc/240233/cmdline").read_bytes().replace(b"\0", b" ").decode()
if "webarena.65" not in command or str(root / "results/full/reasoningbank") not in command:
    raise RuntimeError("Old task identity changed; no signal sent")
record = {"utc": datetime.now(timezone.utc).isoformat(), "state": "aborted_infrastructure",
    "reason": "Twenty CPU minutes in invisible difflib work; each subsequent prompt repeats legacy history diff construction.",
    "worker_pid": 239903, "scheduler_pid": 240219, "actor_pid": 240233,
    "incomplete_task": 65, "completed_before_abort": 18,
    "selection_basis": "Observed implementation CPU bottleneck, independent of benchmark scores.",
    "next_run": "fresh_original_website_and_empty_bank_with_prompt_equivalent_lazy_diff",
    "original_worker_status": status}
(root / "logs/reasoningbank-hidden-diff-abort.json").write_text(json.dumps(record, indent=2), encoding="utf-8")
os.killpg(239903, signal.SIGTERM)
try:
    os.killpg(239903, signal.SIGCONT)
except ProcessLookupError:
    pass
time.sleep(1)
status.update(state="aborted_infrastructure", finished_utc=record["utc"],
              reason=record["reason"], archive="aborted/reasoningbank_pre_lazy_diff")
status_file.write_text(json.dumps(status, indent=2), encoding="utf-8")
print(json.dumps({key: record[key] for key in ("utc", "state", "worker_pid", "incomplete_task")}))
