"""One inspected task-782 retry after an isolated provider model-access 403.

Same account/model/endpoint only. No automatic 403 recovery or identity changes.
"""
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
ACTIONS = ["click('189')", "click('201')", "click('932')", "click('920')",
    "fill('1022', 'Running')", "click('1410')", "fill('1415', 'Blue')\nclick('1416')",
    "click('2914')\nclick('3670')\nclick('3994')\nclick('4858')", "click('1491')", "click('1504')",
    "click('754')", "click('4552')\nclick('5371')\nclick('5605')\nclick('5527')",
    "click('4551')\nclick('5370')\nclick('5604')\nclick('5526')", "click('1491')", "click('1504')",
    "click('754')", "click('4200')\nclick('5058')\nclick('5409')\nclick('2484')",
    "click('2484')\nclick('5409')", "click('2484')", "click('1491')", "click('1504')",
    "click('754')", "click('4200')\nclick('5058')", "click('1491')", "click('1504')"]


def main():
    sys.path.insert(0, str(PROJECT / "WebArena"))
    output = ROOT / "results/full/no_memory"
    episode = output / "webarena.782"
    archive = ROOT / "aborted/no_memory_access_782"
    if archive.exists() or (output / "webarena.782.stages.json").exists():
        raise RuntimeError("A retry is already recorded or the task advanced")
    status = json.loads((ROOT / "logs/full-no_memory.status.json").read_text())
    if status.get("state") != "error":
        raise RuntimeError("Original worker must have stopped")
    try:
        os.kill(status["pid"], 0)
    except ProcessLookupError:
        pass
    else:
        if "\nState:\tZ" not in Path(f"/proc/{status['pid']}/status").read_text():
            raise RuntimeError("Original worker is active")
    identity = json.loads((ROOT / "environments/full-no_memory.json").read_text(encoding="utf-8-sig"))
    actual = subprocess.check_output(["docker", "inspect", identity["container"], "--format",
        "{{.Id}} {{.Image}} {{.State.Running}}"], text=True).strip().split()
    if actual != [identity["container_id"], identity["image_id"], "true"]:
        raise RuntimeError("Original website identity changed")
    summary = json.loads((episode / "summary_info.json").read_text())
    if (summary["n_steps"] != 25 or "PermissionDeniedError" not in summary.get("err_msg", "")
            or "Model access denied" not in summary["err_msg"] or "403" not in summary["err_msg"]):
        raise RuntimeError("Not the inspected provider 403 interruption")
    probe = [json.loads(line) for line in (ROOT / "logs/model_access_checks.jsonl").read_text().splitlines()][-1]
    if probe.get("state") != "ok" or probe.get("model") != "qwen3.7-flash":
        raise RuntimeError("Same-model access has not been confirmed")
    prefix = "http://localhost:18021/admin/"
    steps = []
    for index, action in enumerate(ACTIONS):
        with gzip.open(episode / f"step_{index}.pkl.gz", "rb") as stream:
            step = pickle.load(stream)
        if step.action != action or not step.obs["url"].startswith(prefix):
            raise RuntimeError("Recorded navigation/selection actions differ from the inspected incident")
        steps.append(step)
    for index in (9, 14, 20, 24):
        with gzip.open(episode / f"step_{index + 1}.pkl.gz", "rb") as stream:
            after = pickle.load(stream)
        if not after.obs["url"].endswith("/catalog/product_action_attribute/edit/"):
            raise RuntimeError("Ambiguous menu action did not enter the inspected attributes form")
    for index in (10, 15, 21):
        if "[754] button '\\ue626 Back'" not in steps[index].obs["axtree_txt"]:
            raise RuntimeError("Expected Back, not a Save action")
    with gzip.open(episode / "step_25.pkl.gz", "rb") as stream:
        if pickle.load(stream).action is not None:
            raise RuntimeError("Provider error did not occur before the next action")
    marker = json.loads((episode / "trajectory_complete.json").read_text())
    raw = output / marker["source_name"]
    sources = [episode] + ([raw] if raw.exists() else [])
    if any(path.resolve().parent != output.resolve() for path in sources):
        raise RuntimeError("Archive source must remain directly inside this run")
    event = {"utc": datetime.now(timezone.utc).isoformat(), "task": 782, "method": "no_memory",
        "kind": "provider_access", "reason": "Isolated 403 Model access denied; same-key/model probe succeeded",
        "root_cause_confirmed": False, "selection_basis": "provider exception and inspected actions, not reward",
        "business_data_mutations_observed": False, "inspected_actions": ACTIONS,
        "ui_state_caveat": "Filters and selection/session state may persist; exact UI-state equality is not claimed",
        "website_reset": False, "prior_completed_tasks_preserved": 180, "retry_limit": 1,
        "credentials_model_endpoint_changed": False, "access_probe": probe,
        "original_summary_modified": False, "container_id": identity["container_id"],
        "sha256": {str(path.relative_to(episode)): hashlib.sha256(path.read_bytes()).hexdigest()
                   for path in episode.rglob("*") if path.is_file()}}
    archive.mkdir(parents=True)
    (archive / "incident.json").write_text(json.dumps(event, indent=2), encoding="utf-8")
    (archive / "worker.status.json").write_text(json.dumps(status, indent=2), encoding="utf-8")
    for path in sources:
        path.rename(archive / path.name)
    print(json.dumps({key: value for key, value in event.items() if key not in {"sha256", "inspected_actions"}}))


if __name__ == "__main__":
    main()
