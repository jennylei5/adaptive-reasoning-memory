"""Plot completed Reddit benchmark cumulative success rates for three methods."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
from itertools import accumulate
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.ticker import PercentFormatter

METHODS = (("no_memory", "No Memory", "#5faac1"),
           ("reasoningbank", "ReasoningBank", "#4e5660"),
           ("adaptive", "Adaptive V1", "#147861"))


def plot(root: Path) -> Path:
    order = None
    curves = []
    for method, label, color in METHODS:
        run = root / "results" / "full" / method
        manifest = json.loads((run / "manifest.json").read_text(encoding="utf-8"))
        metrics = json.loads((run / "metrics.json").read_text(encoding="utf-8"))
        ids = manifest["settings"]["task_ids"]
        rows = metrics["tasks"]
        if (manifest["settings"]["website"] != "reddit" or len(ids) != 106
                or not metrics["complete"] or len(rows) != 106
                or [row["task_id"] for row in rows] != ids):
            raise ValueError(f"Incomplete or mismatched Reddit run: {method}")
        if order is not None and ids != order:
            raise ValueError("Method task orders differ")
        order = ids
        cumulative = list(accumulate(int(row["success"]) for row in rows))
        curves.append((label, color, [100 * value / (i + 1) for i, value in enumerate(cumulative)],
                       cumulative[-1]))

    fig, ax = plt.subplots(figsize=(11, 6.2), facecolor="white")
    for label, color, values, count in curves:
        ax.plot(range(1, 107), values, label=f"{label}: {count}/106 ({values[-1]:.1f}%)",
                color=color, linewidth=2.2)
        ax.scatter([106], [values[-1]], color=color, s=40, zorder=4)
    ax.set(title="WebArena Reddit | Cumulative success rate", xlabel="Tasks completed (same ID order)",
           ylabel="Benchmark success rate")
    ax.set_xlim(1, 111)
    ax.set_ylim(0, 100)
    ax.yaxis.set_major_formatter(PercentFormatter())
    ax.grid(alpha=.22)
    ax.legend(loc="upper right", frameon=True, facecolor="white")
    fig.tight_layout()
    dest = root / "figures"
    dest.mkdir(parents=True, exist_ok=True)
    for suffix in ("png", "svg"):
        fig.savefig(dest / f"cumulative_sr.{suffix}", dpi=200)
    plt.close(fig)
    return dest / "cumulative_sr.png"


def plot_live(root: Path) -> Path:
    """Plot only checkpointed tasks; never include an unfinished task."""
    order = None
    curves = []
    for method, label, color in METHODS:
        run = root / "results" / "full" / method
        manifest = json.loads((run / "manifest.json").read_text(encoding="utf-8"))
        ids = manifest["settings"]["task_ids"]
        if manifest["settings"]["website"] != "reddit" or len(ids) != 106:
            raise ValueError(f"Unexpected Reddit task list: {method}")
        if order is not None and ids != order:
            raise ValueError("Method task orders differ")
        order = ids
        outcomes = []
        for task_id in ids:
            stage_path = run / f"webarena.{task_id}.stages.json"
            summary_path = run / f"webarena.{task_id}" / "summary_info.json"
            if not stage_path.exists() or not summary_path.exists():
                break
            stage = json.loads(stage_path.read_text(encoding="utf-8"))
            if not stage.get("complete"):
                break
            summary = json.loads(summary_path.read_text(encoding="utf-8"))
            outcomes.append(int(summary["cum_reward"] == 1))
        if not outcomes:
            raise ValueError(f"No completed Reddit tasks: {method}")
        cumulative = list(accumulate(outcomes))
        rates = [100 * success / index for index, success in enumerate(cumulative, start=1)]
        curves.append((method, label, color, rates, cumulative[-1]))

    created = datetime.now(timezone.utc).isoformat(timespec="seconds")
    fig, ax = plt.subplots(figsize=(10.5, 6.1), facecolor="white")
    for method, label, color, rates, successes in curves:
        n = len(rates)
        ax.plot(range(1, n + 1), rates, color=color, linewidth=2.4,
                label=f"{label}: {successes}/{n} ({rates[-1]:.1f}%)")
        ax.scatter(n, rates[-1], color=color, s=48, zorder=4)
    ax.set(title="WebArena Reddit | Cumulative success rate (interim)",
           xlabel="Completed tasks in the same 106-task order",
           ylabel="Benchmark success rate among completed tasks")
    ax.set_xlim(1, max(len(curve[3]) for curve in curves) + 2)
    ax.set_ylim(0, 100)
    ax.yaxis.set_major_formatter(PercentFormatter())
    ax.grid(alpha=.22)
    ax.legend(loc="lower left", frameon=True, facecolor="white")
    fig.text(.125, .015, f"Snapshot {created} UTC · Each line ends at its latest completed task; final denominator is 106.",
             fontsize=9, color="#5d6570")
    fig.tight_layout(rect=(0, .04, 1, 1))
    dest = root / "figures"
    dest.mkdir(parents=True, exist_ok=True)
    for suffix in ("png", "svg"):
        fig.savefig(dest / f"cumulative_sr_live.{suffix}", dpi=200)
    plt.close(fig)
    metadata = {"created_utc": created, "denominator": "completed tasks only", "total_tasks": 106,
                "methods": {method: {"completed": len(rates), "success": successes,
                                      "current_sr_percent": round(rates[-1], 4)}
                            for method, _, _, rates, successes in curves}}
    (dest / "cumulative_sr_live.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")
    return dest / "cumulative_sr_live.png"


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    parser.add_argument("--live", action="store_true")
    args = parser.parse_args()
    print((plot_live if args.live else plot)(args.root.resolve()))
