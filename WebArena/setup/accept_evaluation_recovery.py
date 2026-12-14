"""Accept the proven terminal HTML grading recovery without actor replay."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import subprocess
import sys

PROJECT = Path(__file__).resolve().parents[2]
ROOT = PROJECT / "experiment_results/admin_20261204_0155/attempt02"
sys.path.insert(0, str(PROJECT / "WebArena"))
from evaluation_recovery import certify


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("task", type=int, choices=[547, 548], nargs="?", default=547)
    tid = parser.parse_args().task
    output = ROOT / "results/full/no_memory"
    checkpoint = output / f"webarena.{tid}.stages.json"
    if checkpoint.exists():
        raise RuntimeError("Task already advanced")
    status = json.loads((ROOT / "logs/full-no_memory.status.json").read_text())
    if status["state"] != "error":
        raise RuntimeError("Original worker must remain stopped")
    identity = json.loads((ROOT / "environments/full-no_memory.json").read_text(encoding="utf-8-sig"))
    actual = subprocess.check_output(["docker", "inspect", identity["container"], "--format", "{{.Id}} {{.Image}}"], text=True).strip().split()
    if actual != [identity["container_id"], identity["image_id"]]:
        raise RuntimeError("Original website identity changed")
    episode = output / f"webarena.{tid}"
    records = list((episode / "evaluation_recovery").glob("*.json"))
    if len(records) != 1:
        raise RuntimeError("Expected exactly one recovery evaluation, never select by score")
    record = json.loads(records[0].read_text())
    helper = PROJECT / "WebArena/setup/inspect_evaluation_recovery.py"
    if record.get("helper_sha256") != hashlib.sha256(helper.read_bytes()).hexdigest():
        raise RuntimeError("Evaluation helper provenance changed")
    config = ROOT / f"configs/no_memory/{tid}.json"
    if record.get("config_sha256") != hashlib.sha256(config.read_bytes()).hexdigest():
        raise RuntimeError("Task configuration changed")
    if record.get("container_id") != identity["container_id"] or not certify(episode, records[0]):
        raise RuntimeError("Recovery is not a proven original terminal score")
    checkpoint.write_text(json.dumps({"inference": True, "evaluation_recovery": True}, indent=2), encoding="utf-8")
    hashes = {}
    for name in ("summarize_results.py", "model_failures.py", "evaluation_recovery.py"):
        path = PROJECT / "WebArena" / name
        hashes[name] = hashlib.sha256(path.read_bytes()).hexdigest()
    version = hashlib.sha256(json.dumps(hashes, sort_keys=True).encode()).hexdigest()[:12]
    archive = ROOT / "instrumentation" / f"metrics-{version}"
    archive.mkdir(parents=True, exist_ok=True)
    for name in hashes:
        (archive / name).write_bytes((PROJECT / "WebArena" / name).read_bytes())
    (archive / helper.name).write_bytes(helper.read_bytes())
    event = {"utc": datetime.now(timezone.utc).isoformat(), "task": tid, "method": "no_memory",
        "reward_source": "original_evaluator_recovery", "reward": record["reward"], "n_steps": record["n_steps"],
        "actor_replayed": False, "website_reset": False, "raw_summary_modified": False,
        "classification_sha256": hashes, "snapshot": str(archive.relative_to(ROOT))}
    with (ROOT / "logs/evaluation_recovery_acceptances.jsonl").open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(event) + "\n")
    (ROOT / "metrics_classification_provenance.json").write_text(json.dumps(event, indent=2), encoding="utf-8")
    print(json.dumps(event))


if __name__ == "__main__":
    main()
