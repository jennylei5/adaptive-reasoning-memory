"""Retry the original read-only evaluator after task 547's post-Save timeout.

Does not certify completion, change raw results, call an agent, or replay Save.
"""
import argparse
from datetime import datetime, timezone
import gzip
import hashlib
from importlib import metadata
import json
import os
from pathlib import Path
import pickle
import subprocess
import sys

PROJECT = Path(__file__).resolve().parents[2]
ROOT = PROJECT / "experiment_results/admin_20261204_0155/attempt02"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("task", type=int, choices=[547, 548], nargs="?", default=547)
    args = parser.parse_args()
    tid = args.task
    steps, product = {547: (15, 1130), 548: (11, 110)}[tid]
    output = ROOT / "results/full/no_memory"
    episode = output / f"webarena.{tid}"
    source = ROOT / "source/baseline/WebArena"
    sys.path.insert(0, str(source))
    status = json.loads((ROOT / "logs/full-no_memory.status.json").read_text())
    if status["state"] != "error" or (output / f"webarena.{tid}.stages.json").exists():
        raise RuntimeError("Expected the stopped task 547 before any checkpoint advancement")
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
        raise RuntimeError("Original website must remain running")
    summary = json.loads((episode / "summary_info.json").read_text())
    if (summary["n_steps"] != steps or "Page.goto: Timeout 10000ms exceeded" not in summary.get("err_msg", "")
            or "HTMLContentEvaluator.__call__" not in summary.get("stack_trace", "")
            or "post_step" not in summary.get("stack_trace", "")):
        raise RuntimeError("Not the inspected post-action evaluator timeout")
    with gzip.open(episode / f"step_{steps - 1}.pkl.gz", "rb") as stream:
        step = pickle.load(stream)
    if step.action != "click('917')" or "[917] button 'Save'" not in step.obs["axtree_txt"]:
        raise RuntimeError("Last recorded action differs from the inspected Save")
    config_path = ROOT / f"configs/no_memory/{tid}.json"
    config = json.loads(config_path.read_text())
    target = f"http://localhost:18021/admin/catalog/product/edit/id/{product}/"
    if (config["eval"]["eval_types"] != ["program_html"] or
            any(row["url"] != target or set(row["required_contents"]) - {"must_include", "exact_match"}
                for row in config["eval"]["program_html"])):
        raise RuntimeError("Recovery is restricted to this fixed-URL deterministic HTML evaluator")
    os.environ.update(WA_SHOPPING_ADMIN="http://localhost:18021/admin", SHOPPING_ADMIN="http://localhost:18021/admin")
    from webarena_patch import configure_qwen_benchmark
    configure_qwen_benchmark()
    from browsergym.webarena.task import GenericWebArenaTask
    from playwright.sync_api import sync_playwright
    from webarena.evaluation_harness import evaluators
    task = GenericWebArenaTask(seed=0, task_id=tid)
    if task.task_configs != [config]:
        raise RuntimeError("Installed original task configuration differs from the recorded run")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    destination = episode / "evaluation_recovery" / f"{stamp}.json"
    destination.parent.mkdir(exist_ok=True)
    if list(destination.parent.glob("*.json")):
        raise RuntimeError("One evaluation-only inspection was already attempted")
    event = {"started_utc": datetime.now(timezone.utc).isoformat(), "task_id": tid,
        "kind": "post_action_html_evaluator_timeout", "actor_replayed": False, "website_reset": False,
        "agent_calls": 0, "task_actions_added": 0, "container_id": identity["container_id"],
        "image_id": identity["image_id"], "n_steps": steps, "navigation_timeout_ms": 10000,
        "sha256": {name: digest(episode / name) for name in (
            "summary_info.json", f"step_{steps - 1}.pkl.gz", f"step_{steps}.pkl.gz", "trajectory_complete.json")},
        "config_sha256": digest(config_path), "helper_sha256": digest(Path(__file__)),
        "official_evaluator_sha256": digest(Path(evaluators.__file__)),
        "packages": {name: metadata.version(name) for name in ("browsergym-webarena", "libwebarena", "playwright")},
        "state": "evaluating"}
    destination.write_text(json.dumps(event, indent=2), encoding="utf-8")
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True, slow_mo=30)
            context = browser.new_context(viewport={"width": 1500, "height": 1280})
            context.set_default_timeout(10000)
            context.set_default_navigation_timeout(10000)
            page = context.new_page()
            task.setup(page)
            reward, done, message, info = task.validate(page, [{"role": "user", "message": config["intent"]}])
            event.update(state="evaluated", reward=float(reward), terminated=bool(done),
                         message=message, info=info, finished_utc=datetime.now(timezone.utc).isoformat())
            browser.close()
    except Exception as error:
        event.update(state="error", error_type=type(error).__name__, finished_utc=datetime.now(timezone.utc).isoformat())
        raise
    finally:
        destination.write_text(json.dumps(event, indent=2), encoding="utf-8")
    print(json.dumps({key: event[key] for key in ("state", "task_id", "n_steps", "reward", "terminated", "actor_replayed")}))


if __name__ == "__main__":
    main()
