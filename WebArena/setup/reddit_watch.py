"""Record completed Reddit tasks and produce final comparison and SR figure."""
from __future__ import annotations

import argparse
import csv
from datetime import datetime, timezone
import json
from pathlib import Path
import shutil
import sys
import time

METHODS = ("no_memory", "reasoningbank", "adaptive")
PROJECT = Path(__file__).resolve().parents[2]
TABLE_START = "<!-- reddit-live-table:start -->"
TABLE_END = "<!-- reddit-live-table:end -->"


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig")) if path.exists() else None


def snapshot(root):
    results = {}
    rows = []
    for method in METHODS:
        run = root / "results/full" / method
        manifest = read(run / "manifest.json")
        status = read(root / "logs" / f"full-{method}.status.json") or {}
        tasks = (manifest or {}).get("settings", {}).get("task_ids", [])
        completed = []
        for task_id in tasks:
            stage = read(run / f"webarena.{task_id}.stages.json")
            summary = read(run / f"webarena.{task_id}" / "summary_info.json")
            if not stage or not stage.get("complete") or not summary:
                continue
            success = summary.get("cum_reward") == 1
            row = {"method": method, "task_id": task_id, "outcome": "success" if success else "failure",
                   "steps": summary.get("n_steps"), "error": summary.get("err_msg") or ""}
            rows.append(row)
            completed.append(row)
        results[method] = {"state": status.get("state", "not_started"),
                           "expected": len(tasks), "completed": len(completed),
                           "success": sum(r["outcome"] == "success" for r in completed),
                           "error": status.get("error")}
    return results, rows


def update_process_table(root, results, rows, updated_utc):
    by_method = {method: [row for row in rows if row["method"] == method] for method in METHODS}
    lines = [TABLE_START, "## 正式实验实时统计", "",
             f"更新时间：{updated_utc}。SR = 成功数 / 已完成题数；三组完成进度不同，当前 SR 仅供监控，不是最终 106 题结果。", "",
             "方法 | 状态 | 已完成/106 | 成功 | 失败 | 当前 SR | 成功平均步数 | 失败平均步数",
             "--- | --- | ---: | ---: | ---: | ---: | ---: | ---:"]
    for method in METHODS:
        method_rows = by_method[method]
        successes = [row for row in method_rows if row["outcome"] == "success"]
        failures = [row for row in method_rows if row["outcome"] == "failure"]
        average = lambda selected: f"{sum(int(row['steps']) for row in selected) / len(selected):.2f}" if selected else "—"
        rate = f"{100 * len(successes) / len(method_rows):.2f}%" if method_rows else "—"
        lines.append(f"{method} | {results[method]['state']} | {len(method_rows)}/106 | "
                     f"{len(successes)} | {len(failures)} | {rate} | "
                     f"{average(successes)} | {average(failures)}")
    lines += ["", TABLE_END]
    block = "\n".join(lines)
    path = root / "process.md"
    content = path.read_text(encoding="utf-8")
    if TABLE_START in content and TABLE_END in content:
        before, rest = content.split(TABLE_START, 1)
        _, after = rest.split(TABLE_END, 1)
        updated = before + block + after
    else:
        anchor = "## 2026-12-07 启动记录"
        if anchor not in content:
            raise RuntimeError("process.md has no insertion anchor")
        updated = content.replace(anchor, block + "\n\n" + anchor, 1)
    if updated != content:
        temporary = root / "process.table.tmp"
        temporary.write_text(updated, encoding="utf-8")
        temporary.replace(path)


def update(root):
    results, rows = snapshot(root)
    ledger = root / "task_outcomes.csv"
    existing = set()
    if ledger.exists():
        with ledger.open(newline="", encoding="utf-8") as f:
            existing = {(r["method"], int(r["task_id"])) for r in csv.DictReader(f)}
    new = [r for r in rows if (r["method"], r["task_id"]) not in existing]
    if new:
        with ledger.open("a", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=("method", "task_id", "outcome", "steps", "error"))
            if not existing:
                writer.writeheader()
            writer.writerows(new)
        with (root / "process.md").open("a", encoding="utf-8") as f:
            for r in new:
                f.write(f"\n- {r['method']} / task {r['task_id']}: {r['outcome']}; "
                        f"steps {r['steps']}." + (f" Error: {r['error']}" if r["error"] else "") + "\n")
    free = shutil.disk_usage("D:\\").free / (1024 ** 3) if sys.platform == "win32" else None
    state = {"updated_utc": datetime.now(timezone.utc).isoformat(), "methods": results,
             "d_free_gib": round(free, 1) if free is not None else None}
    tmp = root / "progress.tmp"
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(root / "progress.json")
    update_process_table(root, results, rows, state["updated_utc"])
    complete = all(r["state"] == "complete" and r["completed"] == 106 for r in results.values())
    if complete and not (root / "results.md").exists():
        metrics = {m: read(root / "results/full" / m / "metrics.json") for m in METHODS}
        if not all(x and x.get("complete") and x.get("completed") == 106 for x in metrics.values()):
            return False
        from plot_reddit_sr import plot
        figure = plot(root)
        lines = ["# Reddit 106 题结果", "", "方法 | 成功数 | SR (%) | 全体平均步数 | 成功平均步数 | 失败平均步数",
                 "--- | ---: | ---: | ---: | ---: | ---:"]
        for method, m in metrics.items():
            lines.append(f"{method} | {m['success_count']}/106 | {m['success_rate_percent']:.2f} | "
                         f"{m['average_steps']:.2f} | {m['successful_average_steps']:.2f} | "
                         f"{m['failed_average_steps']:.2f}")
        lines += ["", "完整任务结果与异常见 `task_outcomes.csv`、各组 `metrics.json`。",
                  f"\n![Cumulative success rate]({figure.relative_to(root).as_posix()})\n"]
        (root / "results.md").write_text("\n".join(lines), encoding="utf-8")
        with (root / "process.md").open("a", encoding="utf-8") as f:
            f.write("\n三组正式 106 题全部完成；已生成 `results.md` 和 `figures/cumulative_sr.png`。\n")
    return complete


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    parser.add_argument("--watch", action="store_true")
    args = parser.parse_args()
    root = args.root.resolve()
    if not root.is_relative_to(PROJECT / "experiment_results") or not root.name.startswith("reddit_"):
        parser.error("Expected project experiment_results/reddit_* root")
    while True:
        if update(root) or not args.watch:
            break
        time.sleep(60)
