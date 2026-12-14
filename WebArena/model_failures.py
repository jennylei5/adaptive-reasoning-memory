"""Distinguish exhausted model action parsing from infrastructure failures.

Raw benchmark summaries remain untouched. Only a completed zero-reward episode
with the original six-retry agent signature and matching final StepInfo can be
certified as a model failure.
"""
from datetime import datetime, timezone
import gzip
import hashlib
import json
from pathlib import Path
import pickle
import re

MESSAGE = "Could not parse a valid value after 6 retries."
KIND = "agent_action_parse_exhausted"


def signature(summary):
    stack = summary.get("stack_trace") or ""
    return (summary.get("err_msg") == MESSAGE and summary.get("cum_reward") == 0
            and "/agents/legacy/agent.py" in stack.replace("\\", "/")
            and "/agents/legacy/utils/llm_utils.py" in stack.replace("\\", "/"))


def verified(task_dir, summary=None):
    task_dir = Path(task_dir)
    summary_file = task_dir / "summary_info.json"
    marker_file = task_dir / "model_failure.json"
    if not summary_file.exists() or not marker_file.exists():
        return False
    data = summary_file.read_bytes()
    summary = summary if summary is not None else json.loads(data)
    marker = json.loads(marker_file.read_text(encoding="utf-8"))
    step = task_dir / marker.get("final_step_file", "invalid")
    if (not re.fullmatch(r"step_\d+\.pkl\.gz", marker.get("final_step_file", ""))
            or not step.resolve().is_relative_to(task_dir.resolve())):
        return False
    return bool(signature(summary) and marker.get("kind") == KIND
        and marker.get("summary_sha256") == hashlib.sha256(data).hexdigest()
        and marker.get("n_retry") == 6 and marker.get("action_is_none") is True
        and marker.get("n_steps") == summary["n_steps"] and step.is_file()
        and marker.get("final_step_sha256") == hashlib.sha256(step.read_bytes()).hexdigest())


def certify(task_dir):
    task_dir = Path(task_dir)
    summary_file = task_dir / "summary_info.json"
    if not (task_dir / "trajectory_complete.json").exists() or not summary_file.exists():
        return False
    summary_data = summary_file.read_bytes()
    summary = json.loads(summary_data)
    if not signature(summary):
        return False
    if (task_dir / "model_failure.json").exists():
        return verified(task_dir, summary)
    steps = sorted(task_dir.glob("step_*.pkl.gz"), key=lambda p: int(p.name.split("_")[1].split(".")[0]))
    if not steps:
        return False
    # These are trusted StepInfo artifacts produced by this project's own actor.
    with gzip.open(steps[-1], "rb") as handle:
        final = pickle.load(handle)
    info = final.agent_info or {}
    if (getattr(final, "action", None) is not None or info.get("action", "missing") is not None
            or info.get("err_msg") != MESSAGE or info.get("n_retry") != 6):
        return False
    marker = {"kind": KIND, "certified_utc": datetime.now(timezone.utc).isoformat(),
        "summary_sha256": hashlib.sha256(summary_data).hexdigest(),
        "final_step_file": steps[-1].name, "final_step_sha256": hashlib.sha256(steps[-1].read_bytes()).hexdigest(),
        "n_retry": 6, "action_is_none": True, "n_steps": summary["n_steps"],
        "benchmark_reward": summary["cum_reward"], "actor_replayed": False,
        "note": "Original model retry budget exhausted; raw error, reward and steps preserved."}
    temporary = task_dir / "model_failure.json.tmp"
    temporary.write_text(json.dumps(marker, indent=2), encoding="utf-8")
    temporary.replace(task_dir / "model_failure.json")
    return True
