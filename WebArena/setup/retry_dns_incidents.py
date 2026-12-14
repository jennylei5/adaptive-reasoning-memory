"""Archive two manually inspected DNS interruptions before one episode retry."""
from datetime import datetime, timezone
import gzip
import hashlib
import json
import os
from pathlib import Path
import pickle
import subprocess
import sys

PROJECT = Path(__file__).resolve().parents[2]
ROOT = PROJECT / "experiment_results/admin_20261204_0155/attempt02"
CASES = {
    "reasoningbank": (209, 63, [
        ("click('207')", r"link '\ue603 CUSTOMERS'"),
        ("click('214')", "link 'All Customers'")]),
    "no_memory": (541, 130, [
        ("click('156')", r"link '\ue60b SALES'"),
        ("click('168')", "link 'Orders'"),
        ("fill('865', '125')\nclick('866')", "textbox 'Search by keyword'"),
        ("click('877')", "button 'Clear all'")]),
}


def inspect(method, task, count, actions):
    output = ROOT / "results/full" / method
    status_path = ROOT / f"logs/full-{method}.status.json"
    status = json.loads(status_path.read_text())
    if status["state"] != "error":
        raise RuntimeError("Original worker must be stopped on this error")
    try:
        os.kill(status["pid"], 0)
    except ProcessLookupError:
        pass
    else:
        if "\nState:\tZ" not in Path(f"/proc/{status['pid']}/status").read_text():
            raise RuntimeError("Original worker is active")
    identity = json.loads((ROOT / f"environments/full-{method}.json").read_text(encoding="utf-8-sig"))
    actual = subprocess.check_output(["docker", "inspect", identity["container"], "--format",
        "{{.Id}} {{.Image}} {{.State.Running}}"], text=True).strip().split()
    if actual != [identity["container_id"], identity["image_id"], "true"]:
        raise RuntimeError("Original running website identity is required")
    completed = sum(json.loads(path.read_text()).get("complete", False)
                    for path in output.glob("webarena.*.stages.json"))
    if completed != count or (output / f"webarena.{task}.stages.json").exists():
        raise RuntimeError("This inspected task sequence has already advanced")
    episode = output / f"webarena.{task}"
    summary = json.loads((episode / "summary_info.json").read_text())
    if ("APIConnectionError" not in summary.get("err_msg", "")
            or "[Errno -3] Temporary failure in name resolution" not in summary.get("stack_trace", "")
            or summary["n_steps"] != len(actions)):
        raise RuntimeError("Not the inspected transient DNS interruption")
    for index, (action, label) in enumerate(actions):
        with gzip.open(episode / f"step_{index}.pkl.gz", "rb") as stream:
            step = pickle.load(stream)
        if step.action != action or label not in step.obs.get("axtree_txt", ""):
            raise RuntimeError("Saved actions differ from the inspected navigation/filtering")
    with gzip.open(episode / f"step_{len(actions)}.pkl.gz", "rb") as stream:
        if pickle.load(stream).action is not None:
            raise RuntimeError("Expected interruption before a new action")
    marker = json.loads((episode / "trajectory_complete.json").read_text())
    raw = output / marker["source_name"]
    sources = [episode] + ([raw] if raw.exists() else [])
    if any(path.resolve().parent != output.resolve() for path in sources):
        raise RuntimeError("Archive paths must remain direct children of this run")
    archive = ROOT / f"aborted/{method}_dns_{task}"
    if archive.exists():
        raise RuntimeError("Incident already archived: no second retry")
    event = {"utc": datetime.now(timezone.utc).isoformat(), "task": task, "method": method,
        "kind": "dns", "reason": "API connection failed on transient DNS resolution before next action",
        "selection_basis": "infrastructure exception and inspected actions, not reward",
        "inspected_actions": [action for action, _ in actions],
        "business_data_mutations_observed": False,
        "ui_state_caveat": ("No mutation beyond navigation observed" if method == "reasoningbank" else
            "Search and Clear all may persist different list filters; exact UI-state equality is not claimed"),
        "website_reset": False, "prior_completed_tasks_preserved": count, "retry_limit": 1,
        "original_summary_modified": False, "container_id": identity["container_id"],
        "sha256": {str(path.relative_to(episode)): hashlib.sha256(path.read_bytes()).hexdigest()
                   for path in episode.rglob("*") if path.is_file()}}
    return archive, sources, event, status_path


def main():
    sys.path.insert(0, str(PROJECT / "WebArena"))
    plans = [inspect(method, *case) for method, case in CASES.items()]
    for archive, sources, event, status_path in plans:
        archive.mkdir(parents=True)
        (archive / "incident.json").write_text(json.dumps(event, indent=2), encoding="utf-8")
        (archive / "worker.status.json").write_bytes(status_path.read_bytes())
        for path in sources:
            path.rename(archive / path.name)
        print(json.dumps({key: value for key, value in event.items() if key != "sha256"}))


if __name__ == "__main__":
    main()
