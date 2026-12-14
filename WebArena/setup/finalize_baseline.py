"""Freeze verified complete baseline metrics and the evidence used to derive them."""
import argparse
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import shutil
import sys

PROJECT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT / "WebArena"))
from summarize_results import summarize


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    parser.add_argument("method", choices=["reasoningbank", "no_memory"])
    args = parser.parse_args()
    root = args.root.resolve()
    if not root.is_relative_to(PROJECT / "experiment_results"):
        raise RuntimeError("Results must stay inside this project")
    output = root / "results/full" / args.method
    destination = root / "finalized_baselines" / args.method
    if destination.exists():
        saved = json.loads((destination / "finalization.json").read_text())
        changed = [name for name, expected in saved["data_sha256"].items()
                   if not (root / name).is_file() or digest(root / name) != expected]
        if changed:
            raise RuntimeError(f"Finalized evidence changed: {changed}")
        print(json.dumps({"already_finalized": True, "method": args.method}))
        return
    status = json.loads((root / f"logs/full-{args.method}.status.json").read_text())
    metrics = json.loads((output / "metrics.json").read_text())
    computed = summarize(output)
    if (status.get("state") != "complete" or metrics != computed or not metrics.get("complete")
            or metrics["completed"] != 182 or metrics["expected"] != 182):
        raise RuntimeError("Only a verified, complete 182-task baseline can be finalized")
    if len({row["task_id"] for row in metrics["tasks"]}) != 182:
        raise RuntimeError("Task IDs are not unique")
    snapshot_manifest = root / "source/baseline/source_manifest.json"
    snapshot = snapshot_manifest.parent / "WebArena"
    hashes = json.loads(snapshot_manifest.read_text())["sha256"]
    if any(not (snapshot / name).is_file() or digest(snapshot / name) != expected for name, expected in hashes.items()):
        raise RuntimeError("Frozen algorithm source changed")
    files = [output / "metrics.json", output / "manifest.json", root / f"environments/full-{args.method}.json",
             root / f"logs/full-{args.method}.status.json", snapshot_manifest]
    for row in metrics["tasks"]:
        task = output / f"webarena.{row['task_id']}"
        if not (task / "trajectory_complete.json").is_file():
            raise RuntimeError("A task lacks the trajectory completion marker")
        files += [task / "summary_info.json", task / "trajectory_complete.json",
                  output / f"webarena.{row['task_id']}.stages.json"]
        files += list(task.glob("model_failure.json")) + list(task.glob("evaluation_recovery.json"))
        files += list((task / "evaluation_recovery").glob("*.json"))
    files += [path for path in (output / "memory").glob("*.jsonl") if path.is_file()]
    incidents = []
    for path in sorted((root / "aborted").glob("*/incident.json")):
        incident = json.loads(path.read_text())
        if incident["method"] == args.method:
            incidents.append({key: incident.get(key) for key in ("task", "kind", "reason", "ui_state_caveat")})
            files.append(path)
    data_hashes = {path.relative_to(root).as_posix(): digest(path) for path in files}
    timestamp = datetime.now(timezone.utc)
    record = {"method": args.method, "finalized_utc": timestamp.isoformat(),
        "scope": "Original WebArena single-site Admin subset, Qwen model replacements; not all-sites paper score",
        "full_metrics": metrics, "data_sha256": data_hashes,
        "infrastructure_episode_retries": incidents,
        "raw_summaries_modified": False, "classification_source_sha256": {}}
    destination.mkdir(parents=True)
    for name in ("metrics.json", "manifest.json"):
        shutil.copy2(output / name, destination / name)
        if digest(output / name) != digest(destination / name):
            raise RuntimeError("Frozen metrics/config copy failed verification")
    code = destination / "classification_code"
    code.mkdir()
    for name in ("summarize_results.py", "model_failures.py", "evaluation_recovery.py"):
        path = PROJECT / "WebArena" / name
        (code / name).write_bytes(path.read_bytes())
        record["classification_source_sha256"][name] = digest(code / name)
    if (root / "integrity_audit.json").is_file():
        shutil.copy2(root / "integrity_audit.json", destination / "integrity_audit_at_finalization.json")
    (destination / "finalization.json").write_text(json.dumps(record, indent=2), encoding="utf-8")
    def fmt(value):
        return "—" if value is None else f"{value:.2f}"
    lines = [f"# {args.method} — Admin 182", "",
        f"冻结时间：{timestamp.astimezone(timezone(timedelta(hours=8))).isoformat()}", "",
        "原始 WebArena Admin 子集，Qwen 模型替换实验。", "",
        "| 完成数 | 成功数 | 失败数 | SR (%) | 成功平均步数 | 失败平均步数 |",
        "| --- | --- | --- | --- | --- | --- |",
        f"| 182/182 | {metrics['success_count']} | {metrics['failure_count']} | {metrics['success_rate_percent']:.2f} | "
        f"{fmt(metrics['successful_average_steps'])} | {fmt(metrics['failed_average_steps'])} |", "",
        f"评分恢复任务：{metrics.get('evaluation_recovery_task_ids', [])}；模型解析预算耗尽任务：{metrics.get('model_failure_task_ids', [])}。", "",
        f"环境中断整题重试：{[row['task'] for row in incidents]}；完整现场和 UI 状态限制见 finalization.json。", "",
        "原始 summary 保持，补评分来源明确标记。Table 4 按 benchmark 成败分组，沿用原交互步数。",
        "源码、完整任务配置与证据哈希已冻结；实际运行中的包装器版本另存 instrumentation/ 和逐任务日志。",
        "完整工程协议差异见项目 process_report/process.md 与 overnight.md。",
        "此单组结果尚不能代替与另一完整方法的对比，也不是论文全网站分数。"]
    (destination / "results.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(json.dumps({"method": args.method, "completed": 182, "frozen": str(destination),
                      "success_count": metrics["success_count"], "success_rate_percent": metrics["success_rate_percent"]}))


if __name__ == "__main__":
    main()
