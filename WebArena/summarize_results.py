"""Table 1/4 metrics from the benchmark reward, never the online self-judge."""
import argparse
import json
from pathlib import Path
from statistics import mean
from model_failures import verified as verified_model_failure
from evaluation_recovery import verified as verified_evaluation_recovery

def summarize(root, *, include_adaptive=True):
    root = Path(root)
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    rows, missing, errors, model_failures, evaluation_recoveries = [], [], [], [], []
    for tid in manifest["settings"]["task_ids"]:
        name = f"webarena.{tid}"
        summary_path = root / name / "summary_info.json"
        stages_path = root / f"{name}.stages.json"
        if not summary_path.exists() or not stages_path.exists():
            missing.append(tid)
            continue
        summary = json.loads(summary_path.read_text(encoding="utf-8"))
        stages = json.loads(stages_path.read_text(encoding="utf-8"))
        recognized = bool(summary.get("err_msg") and verified_model_failure(root / name, summary))
        recovery = verified_evaluation_recovery(root / name, summary) if summary.get("err_msg") else None
        if summary.get("err_msg") and not recognized and recovery is None:
            errors.append(tid)
        elif not stages.get("complete"):
            missing.append(tid)
        else:
            if recognized:
                model_failures.append(tid)
            if recovery is not None:
                evaluation_recoveries.append(tid)
            reward = recovery["reward"] if recovery is not None else summary["cum_reward"]
            rows.append({"task_id": tid, "success": reward == 1,
                         "reward_source": "official_evaluator_recovery" if recovery is not None else "original_benchmark_summary",
                         "steps": summary["n_steps"]})
    success = [row["steps"] for row in rows if row["success"]]
    failure = [row["steps"] for row in rows if not row["success"]]
    result = {
        "expected": len(manifest["settings"]["task_ids"]), "completed": len(rows),
        "missing_task_ids": missing, "execution_error_task_ids": errors,
        "model_failure_task_ids": model_failures,
        "evaluation_recovery_task_ids": evaluation_recoveries,
        "complete": not missing and not errors,
        "success_rate_percent": 100 * len(success) / len(rows) if rows else None,
        "average_steps": mean([row["steps"] for row in rows]) if rows else None,
        "successful_average_steps": mean(success) if success else None,
        "failed_average_steps": mean(failure) if failure else None,
        "success_count": len(success), "failure_count": len(failure), "tasks": rows,
    }
    if include_adaptive and manifest["settings"].get("memory_mode") == "adaptive":
        from adaptive_store import diagnostics
        result["adaptive"] = diagnostics(root, manifest["settings"]["website"],
                                         [row["task_id"] for row in rows])
    return result

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("run_directory")
    args = parser.parse_args()
    result = summarize(args.run_directory)
    path = Path(args.run_directory) / "metrics.json"
    path.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps({key: value for key, value in result.items() if key != "tasks"}, indent=2))
    if not result["complete"]:
        raise SystemExit("Partial run: these metrics are diagnostic, not a complete benchmark result.")

