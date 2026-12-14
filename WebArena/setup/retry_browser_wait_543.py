"""Preserve and interrupt one observed unbounded browser operation, then archive.

Only the known task-543 browser processes are closed. No actor or website is reset.
The interrupted episode is not scored and no model parsing budget is increased.
"""
from datetime import datetime, timezone
import gzip
import hashlib
import json
import os
from pathlib import Path
import pickle
import signal
import subprocess
import sys
import time

PROJECT = Path(__file__).resolve().parents[2]
ROOT = PROJECT / "experiment_results/admin_20261204_0155/attempt02"
OUTPUT = ROOT / "results/full/reasoningbank"
ACTOR, DRIVER, WORKER = 439008, 439050, 374104
CHROMES = (439067, 439124)
RAW_NAME = "2026-12-05_05-09-25_GenericAgentArgs_on_webarena.543_29"
EXPECTED = ["click('189')", "click('201')", "fill('1395', 'Bella Tank')\nclick('1396')",
    "click('2810')", "click('1744')", "click('2904')", "scroll(0, -600)",
    "scroll(0, -1000)", "click('a8')"]


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def command(pid):
    return Path(f"/proc/{pid}/cmdline").read_bytes().decode().split("\0")[:-1]


def main():
    sys.path.insert(0, str(ROOT / "source/baseline/WebArena"))
    raw = OUTPUT / RAW_NAME
    canonical = OUTPUT / "webarena.543"
    archive = ROOT / "aborted/reasoningbank_browser_wait_543"
    if archive.exists() or canonical.exists() or (OUTPUT / "webarena.543.stages.json").exists():
        raise RuntimeError("Incident already handled or task advanced")
    status = json.loads((ROOT / "logs/full-reasoningbank.status.json").read_text())
    args = command(ACTOR)
    if (status.get("pid") != WORKER or status.get("state") != "running"
            or args[args.index("--task_name") + 1] != "webarena.543"
            or args[args.index("--results_path") + 1] != str(OUTPUT)
            or f"PPid:\t{ACTOR}\n" not in Path(f"/proc/{DRIVER}/status").read_text()):
        raise RuntimeError("Current actor/driver identity changed")
    identity = json.loads((ROOT / "environments/full-reasoningbank.json").read_text(encoding="utf-8-sig"))
    actual = subprocess.check_output(["docker", "inspect", identity["container"], "--format",
        "{{.Id}} {{.Image}} {{.State.Running}}"], text=True).strip().split()
    if actual != [identity["container_id"], identity["image_id"], "true"]:
        raise RuntimeError("Original website identity changed")
    files = sorted(raw.glob("step_*.pkl.gz"), key=lambda path: int(path.name.split('_')[1].split('.')[0]))
    if len(files) != 10 or files[-1].name != "step_9.pkl.gz":
        raise RuntimeError("Actor progressed beyond the inspected pending fill")
    for index, path in enumerate(files):
        with gzip.open(path, "rb") as stream:
            step = pickle.load(stream)
        if index < 9 and step.action != EXPECTED[index]:
            raise RuntimeError("Prior actions differ from inspected navigation and read-only review viewing")
        if index == 9 and not (step.action.startswith("fill('a8', ")
                and "[a8] paragraph ''" in step.obs["axtree_txt"]
                and step.obs["url"] == "http://localhost:18020/admin/catalog/product/edit/id/1684/"):
            raise RuntimeError("Pending operation differs from unsubmitted description fill")
    idle = time.time() - files[-1].stat().st_mtime
    if idle < 600:
        raise RuntimeError("Operation has not exceeded the diagnostic wait threshold")
    for pid in CHROMES:
        if f"PPid:\t{DRIVER}\n" not in Path(f"/proc/{pid}/status").read_text():
            raise RuntimeError("Browser PID is no longer a child of this task's driver")
    bank_files = [OUTPUT / "memory/shopping_admin.jsonl", OUTPUT / "memory/shopping_admin_embeddings.jsonl"]
    bank_hashes = {path.name: digest(path) for path in bank_files}
    archive.mkdir(parents=True)
    event = {"utc": datetime.now(timezone.utc).isoformat(), "method": "reasoningbank", "task": 543,
        "kind": "browser_wait", "reason": "Browser operation did not return despite its configured 500ms fill timeout",
        "root_cause_confirmed": False, "observed_wait_seconds": round(idle, 1),
        "selection_basis": "unbounded browser wait and inspected absence of Save, not reward",
        "business_data_mutations_observed": False,
        "ui_state_caveat": "Unsubmitted draft and filter/UI state may be discarded; exact UI-state equality is not claimed",
        "website_reset": False, "container_id": identity["container_id"], "image_id": identity["image_id"],
        "prior_completed_tasks_preserved": 132, "retry_limit": 1, "actor_killed": False,
        "operator_closed_browser_pids": list(CHROMES), "raw_name": RAW_NAME,
        "bank_sha256_before": bank_hashes, "state": "closing_unresponsive_episode_browsers"}
    record = archive / "incident.json"
    record.write_text(json.dumps(event, indent=2), encoding="utf-8")
    os.kill(ACTOR, signal.SIGSTOP)
    try:
        if len(list(raw.glob("step_*.pkl.gz"))) != 10:
            raise RuntimeError("Actor progressed during verification; no browser was closed")
        for pid in CHROMES:
            try:
                os.kill(pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
    finally:
        os.kill(ACTOR, signal.SIGCONT)
    for _ in range(60):
        if (canonical / "trajectory_complete.json").exists():
            current = json.loads((ROOT / "logs/full-reasoningbank.status.json").read_text())
            if current.get("state") == "error":
                break
        time.sleep(0.5)
    else:
        raise RuntimeError("Browser closure requested; wait for original actor finalization before any retry")
    summary = json.loads((canonical / "summary_info.json").read_text())
    if not summary.get("err_msg") or any(digest(path) != bank_hashes[path.name] for path in bank_files):
        raise RuntimeError("Original inference did not stop as expected or memory state changed")
    event.update(state="archived_ready_for_single_retry", original_summary_modified=False,
        induced_closure_error=summary["err_msg"],
        bank_sha256_after={path.name: digest(path) for path in bank_files},
        sha256={str(path.relative_to(canonical)): digest(path) for path in canonical.rglob("*") if path.is_file()})
    record.write_text(json.dumps(event, indent=2), encoding="utf-8")
    for path in [canonical, raw]:
        if path.exists():
            if path.resolve().parent != OUTPUT.resolve():
                raise RuntimeError("Archive source outside this run")
            path.rename(archive / path.name)
    (archive / "worker.status.json").write_text(json.dumps(current, indent=2), encoding="utf-8")
    print(json.dumps({key: event[key] for key in ("state", "task", "observed_wait_seconds", "actor_killed", "website_reset")}))


if __name__ == "__main__":
    main()
