"""Verify inspected evaluation-only recoveries, preserving raw results."""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re

KIND = "post_action_html_evaluator_timeout"
FILES = {"summary_info.json", "step_14.pkl.gz", "step_15.pkl.gz", "trajectory_complete.json"}
CASES = {547: 15, 548: 11}


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def valid_record(task_dir, summary, record):
    stack = (summary.get("stack_trace") or "").replace("\\", "/")
    tid = record.get("task_id")
    steps = CASES.get(tid)
    files = {"summary_info.json", f"step_{steps}.pkl.gz", f"step_{steps - 1}.pkl.gz", "trajectory_complete.json"} if steps else set()
    if not (steps and task_dir.name == f"webarena.{tid}"
            and summary.get("n_steps") == record.get("n_steps") == steps
            and "Page.goto: Timeout 10000ms exceeded" in (summary.get("err_msg") or "")
            and "HTMLContentEvaluator.__call__" in stack and "post_step" in stack
            and record.get("kind") == KIND and record.get("state") == "evaluated"
            and record.get("reward") == 1 and record.get("terminated") is True
            and record.get("actor_replayed") is False and record.get("website_reset") is False
            and record.get("agent_calls") == 0 and record.get("task_actions_added") == 0
            and record.get("navigation_timeout_ms") == 10000
            and set(record.get("sha256", {})) == files):
        return False
    return all((task_dir / name).is_file() and digest(task_dir / name) == expected
               for name, expected in record["sha256"].items())


def verified(task_dir, summary=None):
    task_dir = Path(task_dir)
    marker_path = task_dir / "evaluation_recovery.json"
    if not marker_path.is_file():
        return None
    try:
        marker = json.loads(marker_path.read_text(encoding="utf-8"))
        relative = marker.get("record", "")
        if not re.fullmatch(r"evaluation_recovery/\d{8}T\d{6}Z\.json", relative):
            return None
        path = task_dir / relative
        if not path.resolve().is_relative_to(task_dir.resolve()) or not path.is_file():
            return None
        if digest(path) != marker.get("record_sha256") or marker.get("kind") != KIND:
            return None
        record = json.loads(path.read_text(encoding="utf-8"))
        summary = summary if summary is not None else json.loads((task_dir / "summary_info.json").read_text())
        return record if valid_record(task_dir, summary, record) else None
    except (OSError, ValueError, TypeError):
        return None


def certify(task_dir, record_path):
    task_dir, record_path = Path(task_dir).resolve(), Path(record_path).resolve()
    if not record_path.is_relative_to(task_dir):
        return False
    relative = record_path.relative_to(task_dir).as_posix()
    if not re.fullmatch(r"evaluation_recovery/\d{8}T\d{6}Z\.json", relative):
        return False
    record = json.loads(record_path.read_text(encoding="utf-8"))
    summary = json.loads((task_dir / "summary_info.json").read_text(encoding="utf-8"))
    if not valid_record(task_dir, summary, record):
        return False
    marker_path = task_dir / "evaluation_recovery.json"
    if marker_path.exists():
        return verified(task_dir, summary) is not None
    marker = {"kind": KIND, "certified_utc": datetime.now(timezone.utc).isoformat(),
              "record": relative, "record_sha256": digest(record_path),
              "note": "Official read-only grading completed after post-Save timeout; raw summary unchanged."}
    temporary = marker_path.with_suffix(".tmp")
    temporary.write_text(json.dumps(marker, indent=2), encoding="utf-8")
    temporary.replace(marker_path)
    return True
