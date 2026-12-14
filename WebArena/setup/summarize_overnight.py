"""Audit all attempts and distinguish partial diagnostics from complete results."""
from collections import defaultdict
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sys
from statistics import mean

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from summarize_results import summarize


def main():
    base = Path(sys.argv[1]).resolve()
    active_file = base / "active_run.json"
    active = (base / json.loads(active_file.read_text())["active_root"]).resolve() if active_file.exists() else base
    if not active.is_relative_to(base):
        raise ValueError("Active results must stay under the experiment directory")
    usage = defaultdict(lambda: {"responses": 0, "prompt_tokens": 0, "completion_tokens": 0,
                                  "total_tokens": 0, "reasoning_tokens": 0})
    malformed = 0
    usage_files = list(base.rglob("*usage.jsonl"))
    for path in usage_files:
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                malformed += 1
                continue
            key = f"{row.get('model')} / {row.get('role')}"
            group = usage[key]
            tokens = row.get("usage") or {}
            group["responses"] += 1
            for field in ("prompt_tokens", "completion_tokens", "total_tokens"):
                group[field] += tokens.get(field, 0) or 0
            group["reasoning_tokens"] += (tokens.get("completion_tokens_details") or {}).get("reasoning_tokens", 0) or 0
    metrics = {}
    task_rows = {}
    for method in ("reasoningbank", "no_memory", "adaptive"):
        output = active / "results/full" / method
        if (output / "manifest.json").exists():
            result = summarize(output)
            task_rows[method] = {str(row["task_id"]): row for row in result["tasks"]}
            metrics[method] = {key: value for key, value in result.items() if key != "tasks"}
    paired = {"count": 0, "task_ids": [], "complete_benchmark": False, "metrics": {}}
    if "reasoningbank" in task_rows and "no_memory" in task_rows:
        common = sorted(set(task_rows["reasoningbank"]) & set(task_rows["no_memory"]), key=int)
        paired.update(count=len(common), task_ids=[int(tid) for tid in common],
            complete_benchmark=len(common) == 182 and all(metrics[m]["complete"] for m in ("reasoningbank", "no_memory")))
        for method in ("reasoningbank", "no_memory"):
            rows = [task_rows[method][tid] for tid in common]
            success = [row["steps"] for row in rows if row["success"]]
            failure = [row["steps"] for row in rows if not row["success"]]
            paired["metrics"][method] = {"success_rate_percent": 100 * len(success) / len(rows) if rows else None,
                "success_count": len(success), "successful_average_steps": mean(success) if success else None,
                "failed_average_steps": mean(failure) if failure else None}
    cst = timezone(timedelta(hours=8))
    timestamp = datetime.now(timezone.utc)
    incidents = []
    for path in sorted((active / "aborted").glob("*/incident.json")):
        incident = json.loads(path.read_text(encoding="utf-8"))
        incidents.append({**{key: value for key, value in incident.items() if key != "sha256"},
                          "record": str(path.relative_to(base))})
    report = {"generated_utc": timestamp.isoformat(), "generated_cst": timestamp.astimezone(cst).isoformat(),
              "active_run": str(active.relative_to(base)), "formal_results": metrics,
              "paired_completed_subset": paired,
              "usage_all_attempts_including_smoke_preflight_and_retries": dict(usage),
              "usage_files": [str(path.relative_to(base)) for path in usage_files],
              "incomplete_usage_lines_at_read_time": malformed,
              "infrastructure_retry_incidents": incidents,
              "adaptive_implemented": (active / "source/adaptive").exists()}
    (base / "summary.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    lines = ["# Admin 夜间运行汇总", "", f"更新时间：{report['generated_cst']}",
             f"当前有效运行：`{report['active_run']}`。", "",
             "下表的未完成结果仅为已完成子集的诊断统计，不能作为完整 Table 1/4 成绩。两组完成进度不同时，单独子集 SR 不可直接横向比较。", "",
             "| 方法 | 完成数 / 计划数 | Benchmark 成功数 | 子集 SR (%) | 成功平均步数 | 失败平均步数 | 完整运行 |",
             "| --- | --- | --- | --- | --- | --- | --- |"]
    for method, result in metrics.items():
        def fmt(value):
            return "—" if value is None else f"{value:.2f}" if isinstance(value, float) else str(value)
        lines.append(f"| {method} | {result['completed']} / {result['expected']} | {result['success_count']} | "
                     f"{fmt(result['success_rate_percent'])} | {fmt(result['successful_average_steps'])} | "
                     f"{fmt(result['failed_average_steps'])} | {'是' if result['complete'] else '否'} |")
    for method, result in metrics.items():
        recovered = result.get("evaluation_recovery_task_ids", [])
        if recovered:
            lines += ["", f"`{method}` 官方评分恢复任务：{recovered}。原评分器在 Save 后加载页面超时，"
                      "保留原始 summary，仅在原网站以同一评分器／10 秒参数补做只读评分；未调用 agent 或重做动作。"
                      "成功终止证据与哈希另存，沿用原交互步数。"]
    responses = sum(group["responses"] for group in usage.values())
    total = sum(group["total_tokens"] for group in usage.values())
    if paired['complete_benchmark']:
        lines[5] = "两组均已完整完成并核验。下表是本次原始 WebArena Admin 182 题的 Qwen 替换结果，不是论文所有网站的总体成绩。"
    lines += ["", f"所有尝试累计记录 API 返回：{responses} 次，total_tokens：{total:,}。",
              "包含第一轮失败尝试、smoke、预检查和提取重试；reasoning tokens 已包含在 completion tokens 中，不重复相加。",
              "这里只记录实际 token 使用量，没有估算货币费用。", "",
              "用量来自收到响应的调用；未收到响应时，SDK 内部重试的服务端用量可能未知，不能将此汇总视为完整账单。", "",
              f"两组共同完整完成的任务数：{paired['count']}。其相同任务 ID 上的诊断指标见 JSON 的 `paired_completed_subset`。",
              ("两组任务 ID 一一对应；逐题配对、成败机制及评分限制见下方分析报告。" if paired['complete_benchmark'] else
               "共同子集按完成状态机械取交集，不按成功与否挑题；原顺序早期任务具有主题偏倚，仍不能替代完整主实验。"), "",
              f"Adaptive：{'已有源码快照，请进一步核查运行状态' if report['adaptive_implemented'] else '尚未实现或运行；当前先分析完整基线，作为调整 Draft 的依据' if paired['complete_benchmark'] else '尚未实现或运行，等待两组完整基线完成'}。", "",
              "详细指标、缺失任务 ID、按模型及用途分组的 token 用量见 `summary.json`。",
              "具体停止或异常原因见当前运行的 `status.json`、`logs/` 和各方法的阶段文件。"]
    if (base / 'baseline_analysis/report.md').is_file():
        lines += ["", "详细分析：[成败机制与 adaptive consolidation 建议](baseline_analysis/report.md)。",
                  "逐题对照：[CSV](baseline_analysis/paired_tasks.csv)、[182 题证据索引](baseline_analysis/task_index.md)。"]
    if incidents:
        lines += ["", "## 环境异常与重试", ""]
        for incident in incidents:
            cause = {"dns": "域名解析失败", "provider_access": "模型服务返回 403（同 Key／模型检查已恢复，具体原因未确认）",
                     "browser_wait": "浏览器动作长期未返回（操作员仅关闭该题浏览器以解除等待，具体根因未确认）"}.get(
                incident.get("kind"), "浏览器崩溃")
            if incident.get("kind") == "browser_wait":
                caveat = "此前未提交的描述草稿及筛选／UI 状态可能丢失；原 bank／向量哈希保持。"
            else:
                caveat = ("列表搜索／清除筛选可能改变列表显示状态，不能声称重试前后 UI 状态完全一致。"
                          if incident['method'] == 'no_memory' else "此前仅导航，未观察到业务数据修改。")
            lines += [f"- {incident['method']} 第 {incident['task']} 题：{cause}后保留原始轨迹，"
                      "核验此前未提交业务修改后，在原网站容器重试一次；没有重置网站或修改原始评分。"
                      f"{caveat}"
                      f"详见 `{incident['record']}`。"]
    (base / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(json.dumps({"active_run": report["active_run"], "completed": {m: r["completed"] for m, r in metrics.items()},
                      "api_responses_all_attempts": responses, "total_tokens_all_attempts": total}, ensure_ascii=False))


if __name__ == "__main__":
    main()
