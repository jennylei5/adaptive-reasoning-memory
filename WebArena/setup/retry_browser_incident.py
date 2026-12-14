"""One evidence-checked retry of the recorded read-only task 491 browser crash.

This is a specific incident repair, not an automatic infrastructure retry policy.
No website is reset and the aborted trajectory remains immutable in the archive.
"""
from datetime import datetime, timezone
import gzip
import hashlib
import json
import os
from pathlib import Path
import pickle
import shutil
import subprocess
import sys

PROJECT = Path(__file__).resolve().parents[2]
ROOT = PROJECT / "experiment_results/admin_20261204_0155/attempt02"
OUTPUT = ROOT / "results/full/no_memory"


def main():
    sys.path.insert(0, str(PROJECT / "WebArena"))
    status = json.loads((ROOT / "logs/full-no_memory.status.json").read_text())
    if status["state"] != "error":
        raise RuntimeError("The original worker must have stopped with an error")
    try:
        os.kill(status["pid"], 0)
    except ProcessLookupError:
        pass
    else:
        if "\nState:\tZ" not in Path(f"/proc/{status['pid']}/status").read_text():
            raise RuntimeError("The original worker is still active")
    identity = json.loads((ROOT / "environments/full-no_memory.json").read_text(encoding="utf-8-sig"))
    actual = subprocess.check_output(["docker", "inspect", identity["container"], "--format",
        "{{.Id}} {{.Image}} {{.State.Running}}"], text=True).strip().split()
    if actual != [identity["container_id"], identity["image_id"], "true"]:
        raise RuntimeError("Original running website identity is required")
    episode = OUTPUT / "webarena.491"
    summary = json.loads((episode / "summary_info.json").read_text())
    if "Frame.evaluate: Target crashed" not in summary.get("err_msg", "") or summary["n_steps"] != 4:
        raise RuntimeError("Not the inspected browser crash")
    if (OUTPUT / "webarena.491.stages.json").exists():
        raise RuntimeError("Task has already advanced; refusing a duplicate retry")
    expected = [("click('850')", "row 'http://localhost:18021/admin/sales/order/view/order_id/299/'"),
                ("click('194')", r"link '\ue60b SALES'"),
                ("click('206')", "link 'Orders'"),
                ("click('867')", "button 'Clear all'")]
    for index, (action, label) in enumerate(expected):
        with gzip.open(episode / f"step_{index}.pkl.gz", "rb") as stream:
            step = pickle.load(stream)
        if step.action != action or label not in step.obs.get("axtree_txt", ""):
            raise RuntimeError("Saved actions differ from the inspected read-only navigation")
    marker = json.loads((episode / "trajectory_complete.json").read_text())
    raw = OUTPUT / marker["source_name"]
    archive = ROOT / "aborted/no_memory_browser_crash_491"
    if archive.exists():
        raise RuntimeError("Incident already archived: only one retry is authorized here")
    sources = [episode] + ([raw] if raw.exists() else [])
    for path in sources:
        if path.resolve().parent != OUTPUT.resolve():
            raise RuntimeError("Archive source must be a direct child of this run")
    archive.mkdir(parents=True)
    files = {str(path.relative_to(episode)): hashlib.sha256(path.read_bytes()).hexdigest()
             for path in episode.rglob("*") if path.is_file()}
    event = {"utc": datetime.now(timezone.utc).isoformat(), "task": 491, "method": "no_memory",
             "reason": "Chromium Frame.evaluate Target crashed during post-action observation",
             "selection_basis": "infrastructure exception and inspected actions, not reward",
             "inspected_actions": [action for action, _ in expected],
             "business_data_mutations_observed": False,
             "ui_state_caveat": "Clear all may persist a different order-list filter; exact UI-state equality is not claimed",
             "website_reset": False, "prior_completed_tasks_preserved": 112,
             "retry_limit": 1, "original_summary_modified": False,
             "container_id": identity["container_id"], "sha256": files}
    (archive / "incident.json").write_text(json.dumps(event, indent=2), encoding="utf-8")
    for path in sources:
        shutil.move(str(path), str(archive / path.name))
    shutil.copy2(ROOT / "logs/full-no_memory.status.json", archive / "worker.status.json")
    print(json.dumps({k: v for k, v in event.items() if k != "sha256"}))


if __name__ == "__main__":
    main()
