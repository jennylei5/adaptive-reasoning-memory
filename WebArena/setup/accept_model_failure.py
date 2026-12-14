"""Checkpoint a verified, completed model failure without editing its outcome."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import subprocess
import sys

PROJECT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT / "WebArena"))
from model_failures import certify, KIND


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    parser.add_argument("method", choices=["reasoningbank", "no_memory"])
    parser.add_argument("task", type=int)
    args = parser.parse_args()
    root = args.root.resolve()
    if not root.is_relative_to(PROJECT):
        raise RuntimeError("Run must stay inside this project")
    sys.path.insert(0, str(root / "source/baseline/WebArena"))
    output = root / "results/full" / args.method
    checkpoint = output / f"webarena.{args.task}.stages.json"
    state = json.loads(checkpoint.read_text()) if checkpoint.exists() else {}
    if state.get("inference") or state.get("complete"):
        raise RuntimeError("Inference already checkpointed; not an unhandled actor failure")
    identity = json.loads((root / f"environments/full-{args.method}.json").read_text(encoding="utf-8-sig"))
    actual = subprocess.check_output(["docker", "inspect", identity["container"], "--format", "{{.Id}} {{.Image}}"], text=True).strip().split()
    if actual != [identity["container_id"], identity["image_id"]]:
        raise RuntimeError("Website changed; refusing to advance the checkpoint")
    task_dir = output / f"webarena.{args.task}"
    if not certify(task_dir):
        raise RuntimeError("Failure does not match the proven six-retry model failure signature")
    state.update(inference=True, model_failure_kind=KIND)
    temporary = checkpoint.with_suffix(".tmp")
    temporary.write_text(json.dumps(state, indent=2), encoding="utf-8")
    temporary.replace(checkpoint)
    event = {"utc": datetime.now(timezone.utc).isoformat(), "method": args.method, "task": args.task,
             "kind": KIND, "raw_summary_modified": False, "actor_replayed": False, "website_reset": False}
    with (root / "logs/model_failure_acceptances.jsonl").open("a", encoding="utf-8") as log:
        log.write(json.dumps(event) + "\n")
    print(json.dumps(event))


if __name__ == "__main__":
    main()
