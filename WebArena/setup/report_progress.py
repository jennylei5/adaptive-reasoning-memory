"""Read-only run overview; no credentials, prompts or trajectory text are printed."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re


def load(path, default=None):
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def overview(root, stage_filter=None):
    result = {"utc": datetime.now(timezone.utc).isoformat(), "root": str(root),
              "state": load(root / "status.json", {}), "runs": {}}
    for stage in ("smoke", "full"):
        if stage_filter and stage != stage_filter:
            continue
        for method in ("reasoningbank", "no_memory", "adaptive"):
            output = root / "results" / stage / method
            worker = load(root / "logs" / f"{stage}-{method}.status.json", {})
            if not output.exists() and not worker:
                continue
            complete = [p for p in output.glob("*.stages.json") if load(p, {}).get("complete")]
            manifest = load(output / "manifest.json", {})
            entry = {"worker_state": worker.get("state"), "worker_started_utc": worker.get("started_utc"), "completed": len(complete),
                     "expected": len(manifest.get("settings", {}).get("task_ids", []))}
            if worker.get("error"):
                entry["execution_error"] = worker["error"]
            pending = []
            for path in output.glob("*GenericAgentArgs_on_webarena.*"):
                match = re.search(r"webarena\.(\d+)", path.name)
                if match and not (output / f"webarena.{match[1]}.stages.json").exists():
                    pending.append({"task_id": int(match[1]), "saved_step_files": len(list(path.glob("step_*.pkl.gz")))})
            entry["unfinalized_episodes"] = pending
            metrics = load(output / "metrics.json")
            if metrics:
                entry["metrics"] = {k: metrics[k] for k in ("complete", "success_rate_percent", "successful_average_steps", "failed_average_steps")}
            usage = []
            usage_path = output / "api_usage.jsonl"
            if usage_path.exists():
                for line in usage_path.read_text(encoding="utf-8").splitlines():
                    try:
                        usage.append(json.loads(line))
                    except json.JSONDecodeError:
                        pass  # Concurrent append may leave the last line incomplete.
            entry["recorded_api_responses"] = len(usage)
            entry["total_tokens"] = sum((u.get("usage") or {}).get("total_tokens", 0) for u in usage)
            if usage:
                entry["last_api_response"] = {key: usage[-1].get(key) for key in ("utc", "task", "role")}
            result["runs"][f"{stage}/{method}"] = entry
    states = [entry["worker_state"] for entry in result["runs"].values()]
    result["current_worker_state"] = ("method_error" if "error" in states else
        "running" if any(state in {"preparing", "running"} for state in states) else
        "complete" if states and all(state == "complete" for state in states) else "unknown")
    return result


def audit_pair(root):
    normalized = []
    image_ids = []
    for method, port in (("reasoningbank", 18020), ("no_memory", 18021)):
        configs = [load(p) for p in (root / "configs" / method).glob("*.json")]
        configs = sorted([c for c in configs if c and c.get("sites") == ["shopping_admin"]], key=lambda c: c["task_id"])
        if len(configs) != 182:
            return None
        text = json.dumps(configs, sort_keys=True).replace(f"http://localhost:{port}", "__ADMIN_HOST__")
        normalized.append(hashlib.sha256(text.encode()).hexdigest())
        environment = load(root / "environments" / f"smoke-{method}.json", {})
        image_ids.append(environment.get("image_id"))
    audit = {"utc": datetime.now(timezone.utc).isoformat(), "task_count_each": 182,
             "same_tasks_except_host": normalized[0] == normalized[1],
             "normalized_task_sha256": normalized,
             "same_image": bool(image_ids[0]) and image_ids[0] == image_ids[1], "image_ids": image_ids}
    (root / "pairing_audit.json").write_text(json.dumps(audit, indent=2), encoding="utf-8")
    return audit


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    parser.add_argument("--brief", action="store_true")
    parser.add_argument("--stage", choices=["smoke", "full"])
    args = parser.parse_args()
    result = overview(args.root, args.stage)
    if args.brief:
        result["state"] = result["state"].get("state")
    else:
        result["pairing_audit"] = audit_pair(args.root)
    print(json.dumps(result, ensure_ascii=False, indent=2))
