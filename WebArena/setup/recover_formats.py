"""Bounded recovery of known extraction-format errors, never task execution errors."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

PROJECT = Path(os.environ.get("RB_ROOT", Path(__file__).resolve().parents[2])).resolve()
sys.path.insert(0, str(PROJECT / "WebArena"))
from model_failures import signature as model_failure_signature
MAX_NEW_SAMPLES = 2


def now():
    return datetime.now(timezone.utc).isoformat()


def read(path, default=None):
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def save(path, value):
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(value, indent=2), encoding="utf-8")
    temporary.replace(path)


def format_failure(text, source):
    return (str(source / "memory_format.py") in text and bool(re.search(
        r"(?m)^ValueError: (?:Memory item is missing (?:Title|Description|Content)\.|Expected 1\.\.3 complete )", text)))


def exited(pid):
    try:
        os.kill(pid, 0)
        return "\nState:\tZ" in Path(f"/proc/{pid}/status").read_text()
    except (ProcessLookupError, FileNotFoundError):
        return True


def committed(output, task):
    for name, key in (("shopping_admin.jsonl", "task_id"), ("shopping_admin_embeddings.jsonl", "id")):
        path = output / "memory" / name
        if not path.exists():
            return False
        rows = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
        if sum(str(row[key]) == str(task) for row in rows) != 1:
            return False
    return True


def recover_once(root, status, history):
    output = root / "results/full/reasoningbank"
    source = root / "source/baseline/WebArena"
    if status.get("state") != "error" or not exited(status["pid"]):
        return False
    logs = sorted((root / "logs").glob("full-reasoningbank*.log"), key=lambda p: p.stat().st_mtime)
    if not logs or not format_failure(logs[-1].read_text(encoding="utf-8", errors="replace")[-30000:], source):
        return False
    manifest = read(output / "manifest.json", {})
    pending = [(tid, read(output / f"webarena.{tid}.stages.json", {}))
               for tid in manifest.get("settings", {}).get("task_ids", [])]
    pending = [(tid, stage) for tid, stage in pending if not stage.get("complete")]
    if not pending:
        return False
    task, stage = pending[0]
    if not stage.get("inference") or not stage.get("self_judge") or stage.get("memory"):
        return False
    key = f"{manifest['created_utc']}:{task}"
    if key in history:
        return False  # Persistent bound, including failures or an interrupted recovery.
    raw_dir = output / f"webarena.{task}/memory_extractions"
    files = sorted((p for p in raw_dir.glob("*.md") if not p.name.endswith("-normalized.md")),
                   key=lambda p: p.stat().st_mtime)
    if not files or committed(output, task):
        return False
    item = {"started_utc": now(), "task": task, "prior_worker_pid": status["pid"],
            "state": "recovering", "new_sampling_attempts": 0, "website_reset": False,
            "raw_sha256": hashlib.sha256(files[-1].read_bytes()).hexdigest()}
    history[key] = item
    state_path = root / "logs/format_recovery_history.json"
    save(state_path, history)
    retry = [sys.executable, "-u", str(PROJECT / "WebArena/setup/retry_extraction.py"), str(root), str(task)]
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    logfile = root / "logs" / f"format-recovery-{task}-{stamp}.log"
    for attempt in range(MAX_NEW_SAMPLES + 1):
        command = retry + (["--replay", str(files[-1])] if attempt == 0 else [])
        item["new_sampling_attempts"] = attempt
        save(state_path, history)  # Reserve before starting a possibly chargeable call.
        result = subprocess.run(command, cwd=PROJECT, capture_output=True, text=True)
        text = result.stdout + result.stderr
        with logfile.open("a", encoding="utf-8") as log:
            log.write(f"[{now()}] sampling_attempt={attempt} returncode={result.returncode}\n{text}\n")
        if result.returncode == 0 and committed(output, task):
            launch = subprocess.run([sys.executable, "-u", str(PROJECT / "WebArena/setup/overnight.py"),
                "launch-worker", "--root", str(root), "--stage", "full", "--method", "reasoningbank", "--resume"],
                cwd=PROJECT, capture_output=True, text=True)
            with logfile.open("a", encoding="utf-8") as log:
                log.write(launch.stdout + launch.stderr)
            item.update(state="resumed" if launch.returncode == 0 else "needs_agent_repair", finished_utc=now())
            save(state_path, history)
            return True
        if not format_failure(text, source):
            break  # Transport, cache, website or other unknown errors are never resampled.
    item.update(state="needs_agent_repair", finished_utc=now())
    save(state_path, history)
    return True


def monitor(root):
    while read(root / "format_recovery_policy.json", {}).get("enabled"):
        history = read(root / "logs/format_recovery_history.json", {})
        recover_model_failures(root)
        recover_once(root, read(root / "logs/full-reasoningbank.status.json", {}), history)
        save(root / "logs/format_recovery_observer.status.json", {"pid": os.getpid(), "state": "monitoring", "checked_utc": now()})
        if all(read(root / f"results/full/{method}/metrics.json", {}).get("complete")
               for method in ("reasoningbank", "no_memory")):
            return
        time.sleep(10)


def recover_model_failures(root):
    history_path = root / "logs/model_failure_recovery_history.json"
    history = read(history_path, {})
    for method in ("reasoningbank", "no_memory"):
        status = read(root / f"logs/full-{method}.status.json", {})
        if status.get("state") != "error" or not exited(status["pid"]):
            continue
        output = root / "results/full" / method
        manifest = read(output / "manifest.json", {})
        pending = [(tid, read(output / f"webarena.{tid}.stages.json", {}))
                   for tid in manifest.get("settings", {}).get("task_ids", [])]
        pending = [(tid, stage) for tid, stage in pending if not stage.get("complete")]
        if not pending:
            continue
        task, stage = pending[0]
        if stage.get("inference") or not model_failure_signature(read(output / f"webarena.{task}/summary_info.json", {})):
            continue
        key = f"{manifest['created_utc']}:{method}:{task}"
        if key in history:
            continue
        item = {"started_utc": now(), "method": method, "task": task, "state": "certifying",
                "actor_replayed": False, "website_reset": False, "prior_worker_pid": status["pid"]}
        history[key] = item
        save(history_path, history)
        command = [sys.executable, "-u", str(PROJECT / "WebArena/setup/accept_model_failure.py"), str(root), method, str(task)]
        accepted = subprocess.run(command, cwd=PROJECT, capture_output=True, text=True)
        logfile = root / "logs" / f"model-failure-recovery-{method}-{task}.log"
        logfile.write_text(accepted.stdout + accepted.stderr, encoding="utf-8")
        if accepted.returncode == 0:
            launch = subprocess.run([sys.executable, "-u", str(PROJECT / "WebArena/setup/overnight.py"), "launch-worker",
                "--root", str(root), "--stage", "full", "--method", method, "--resume"], cwd=PROJECT, capture_output=True, text=True)
            with logfile.open("a", encoding="utf-8") as log:
                log.write(launch.stdout + launch.stderr)
            item["state"] = "resumed" if launch.returncode == 0 else "needs_agent_repair"
        else:
            item["state"] = "needs_agent_repair"
        item["finished_utc"] = now()
        save(history_path, history)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["launch", "monitor"])
    parser.add_argument("root", type=Path)
    args = parser.parse_args()
    root = args.root.resolve()
    if not root.is_relative_to(PROJECT):
        raise RuntimeError("Run must be inside this project")
    if args.action == "monitor":
        monitor(root)
    else:
        for name in ("format_recovery_observer.status.json", "format_recovery_observer.launcher.json"):
            prior = read(root / "logs" / name, {})
            if prior.get("pid") and not exited(prior["pid"]):
                raise RuntimeError("A format recovery observer is already alive")
        save(root / "format_recovery_policy.json", {"enabled": True, "scope": "known_extraction_formats_and_certified_agent_parse_failures",
            "replay_saved_raw_first": True, "max_new_sampling_attempts_per_task": MAX_NEW_SAMPLES,
            "same_frozen_prompt_and_temperature": True, "website_reset": False, "skip_task": False,
            "actor_extra_retries": 0, "certified_model_failure_retains_original_reward_steps_error": True})
        code = Path(__file__).read_bytes()
        (root / "instrumentation" / f"format-recovery-{hashlib.sha256(code).hexdigest()[:12]}.py").write_bytes(code)
        with (root / "logs/format_recovery_observer.log").open("a", encoding="utf-8") as log:
            child = subprocess.Popen([sys.executable, "-u", __file__, "monitor", str(root)], cwd=PROJECT,
                stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
        save(root / "logs/format_recovery_observer.launcher.json", {"pid": child.pid, "state": "starting", "started_utc": now()})
        print(json.dumps({"format_recovery_observer_pid": child.pid, "max_new_samples_per_task": MAX_NEW_SAMPLES}))
