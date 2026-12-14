"""Detached, logged workers with separate original Admin sites and frozen source."""
from __future__ import annotations
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import traceback

PROJECT = Path(__file__).resolve().parents[2]
HERE = PROJECT / "WebArena"
METHODS = {"reasoningbank": ("rb-wa-admin", 18020),
           "no_memory": ("rb-wa-admin-nomemory", 18021),
           "adaptive": ("rb-wa-admin-adaptive", 18022)}

def now():
    return datetime.now(timezone.utc).isoformat()

def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)

def key_environment():
    env = os.environ.copy()
    if not env.get("DASHSCOPE_API_KEY"):
        key_file = Path(env["RB_RUNTIME_DIR"]) / "api_key"
        if not key_file.is_file() or not key_file.read_text().strip():
            raise RuntimeError("API key missing. Run WebArena/setup/save_api_key.sh in Ubuntu.")
        env["DASHSCOPE_API_KEY"] = key_file.read_text().strip()
    return env

def frozen_source(root, method):
    label = "adaptive" if method == "adaptive" else "baseline"
    dest = root / "source" / label / "WebArena"
    if dest.exists():
        return dest
    dest.mkdir(parents=True)
    paths = list(HERE.glob("*.py")) + list(HERE.glob("*.txt"))
    for folder in ("agents", "utils", "autoeval", "prompts", "setup", "tests"):
        paths += [p for p in (HERE / folder).rglob("*")
                  if p.is_file() and p.suffix in {".py", ".sh", ".ps1", ".txt", ".md"}]
    hashes = {}
    for source in paths:
        relative = source.relative_to(HERE)
        target = dest / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
        hashes[str(relative)] = hashlib.sha256(source.read_bytes()).hexdigest()
    write_json(dest.parent / "source_manifest.json", {"created_utc": now(), "sha256": hashes})
    if method == "adaptive":
        design_note = PROJECT / "adaptive_consolidation/V1.md"
        if design_note.is_file():
            shutil.copy2(design_note, dest.parent / "V1.md")
    return dest

def checked(arguments, *, cwd, env):
    print(f"[{now()}] " + " ".join(str(a) for a in arguments), flush=True)
    subprocess.run([str(a) for a in arguments], cwd=cwd, env=env, check=True)

def worker(args, root):
    source = frozen_source(root, args.method)
    container, port = METHODS[args.method]
    env = key_environment()
    output = root / "results" / args.stage / args.method
    metadata = root / "environments" / f"{args.stage}-{args.method}.json"
    config_dir = root / "configs" / args.method
    env.update({"WA_SHOPPING_ADMIN": f"http://localhost:{port}/admin",
                "SHOPPING_ADMIN": f"http://localhost:{port}/admin",
                "RB_CONFIG_DIR": str(config_dir), "RB_ADMIN_ENVIRONMENT_FILE": str(metadata),
                "PYTHONPATH": str(source), "PYTHONUNBUFFERED": "1",
                "QWEN_USAGE_LOG": str(root / "logs" / f"{args.stage}-{args.method}-preflight-usage.jsonl"),
                "RB_CURRENT_TASK": "preflight"})
    if args.deadline:
        env["RB_DEADLINE_UTC"] = args.deadline
    else:
        env.pop("RB_DEADLINE_UTC", None)
    status_path = root / "logs" / f"{args.stage}-{args.method}.status.json"
    status = {"method": args.method, "stage": args.stage, "pid": os.getpid(),
              "started_utc": now(), "state": "preparing", "output": str(output)}
    resume = getattr(args, "resume", False)
    status["resume"] = resume
    write_json(status_path, status)
    try:
        if output.exists() and not resume:
            raise RuntimeError("Existing task output; use a new experiment root, never overwrite.")
        if resume:
            if not (output / "manifest.json").exists() or not metadata.exists():
                raise RuntimeError("Resume requires the original manifest and website identity.")
            expected = json.loads(metadata.read_text(encoding="utf-8-sig"))
            actual = subprocess.check_output(["docker", "inspect", container, "--format",
                "{{.Id}} {{.Image}} {{.State.Running}}"], text=True).strip().split()
            if len(actual) != 3 or actual[0] != expected["container_id"] or actual[1] != expected["image_id"]:
                raise RuntimeError("Website container changed; refusing to resume against reset state.")
            if actual[2] != "true":
                checked(["docker", "start", container], cwd=HERE, env=env)
        else:
            metadata.parent.mkdir(parents=True, exist_ok=True)
            ps_script = subprocess.check_output(["wslpath", "-w", str(HERE / "setup/setup_admin.ps1")], text=True).strip()
            ps_metadata = subprocess.check_output(["wslpath", "-w", str(metadata)], text=True).strip()
            checked(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", ps_script,
                     "-Action", "Reset", "-ContainerName", container, "-HostPort", port,
                     "-MetadataPath", ps_metadata], cwd=HERE, env=env)
            checked([sys.executable, source / "setup/prepare_data.py"], cwd=source, env=env)
        checked([sys.executable, "-u", source / "setup/preflight.py", "--api"], cwd=source, env=env)
        status.update(state="running", pipeline_started_utc=now())
        write_json(status_path, status)
        command = [sys.executable, "-u", source / "pipeline_memory.py", "--website", "shopping_admin",
                   "--memory_mode", args.method, "--model", env["QWEN_LLM_MODEL"],
                   "--embedding_provider", "qwen", "--output_dir", output]
        if args.stage == "smoke":
            command += ["--end_index", "2"]
        if resume:
            command += ["--resume"]
        command = [sys.executable, "-u", HERE / "setup/capture_pipeline.py",
                   "--source", source, "--", *command[3:]]
        checked(command, cwd=source, env=env)
        checked([sys.executable, HERE / "summarize_results.py", output], cwd=HERE,
                env={**env, "PYTHONPATH": str(HERE)})
        status.update(state="complete", finished_utc=now())
        write_json(status_path, status)
    except Exception as error:
        message = str(error).replace(env.get("DASHSCOPE_API_KEY", "__missing__"), "[REDACTED]")
        status.update(state="error", finished_utc=now(), error=message)
        write_json(status_path, status)
        raise

def supervise(args, root):
    children = {}
    state_path = root / "logs" / f"{args.stage}-supervisor.json"
    try:
        for method in args.methods.split(","):
            log = (root / "logs" / f"{args.stage}-{method}.log").open("a", encoding="utf-8")
            command = [sys.executable, "-u", __file__, "worker", "--root", str(root),
                       "--stage", args.stage, "--method", method]
            if args.deadline:
                command += ["--deadline", args.deadline]
            if getattr(args, "resume", False):
                command += ["--resume"]
            child = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=log,
                                     stderr=subprocess.STDOUT, env=os.environ.copy())
            log.close()
            children[method] = child
        while True:
            exits = {method: child.poll() for method, child in children.items()}
            done = all(code is not None for code in exits.values())
            write_json(state_path, {"pid": os.getpid(), "updated_utc": now(),
                       "state": ("complete" if all(code == 0 for code in exits.values()) else "error") if done else "running",
                       "workers": {m: {"pid": c.pid, "exit_code": exits[m]} for m, c in children.items()}})
            if done:
                return
            time.sleep(5)
    finally:
        # Children retain their logs if this monitor is interrupted. No website
        # is reset automatically after an execution error.
        pass

def autopilot(args, root):
    state_path = root / "status.json"
    while True:
        if args.deadline and datetime.now(timezone.utc) >= datetime.fromisoformat(args.deadline):
            write_json(state_path, {"state": "window_ended_without_key", "updated_utc": now()})
            return
        try:
            key_environment()
            break
        except RuntimeError:
            write_json(state_path, {"state": "waiting_for_local_api_key", "updated_utc": now(),
                                   "deadline_utc": args.deadline, "pid": os.getpid()})
            time.sleep(5)
    for method in args.methods.split(","):
        frozen_source(root, method)
    for stage, count in (("smoke", 2), ("full", 182)):
        args.stage = stage
        write_json(state_path, {"state": f"running_baseline_{stage}", "updated_utc": now(),
                               "deadline_utc": args.deadline, "pid": os.getpid()})
        supervise(args, root)
        for method in args.methods.split(","):
            path = root / "results" / stage / method / "metrics.json"
            result = json.loads(path.read_text()) if path.exists() else {}
            if not result.get("complete") or result.get("completed") != count:
                write_json(state_path, {"state": "needs_agent_repair", "stage": stage,
                                       "method": method, "updated_utc": now(), "pid": os.getpid()})
                return
    write_json(state_path, {"state": "both_baselines_complete_ready_for_adaptive_implementation",
                           "updated_utc": now(), "deadline_utc": args.deadline})

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["launch", "supervise", "worker", "launch-worker", "autopilot", "start-autopilot"])
    parser.add_argument("--root", required=True)
    parser.add_argument("--stage", choices=["smoke", "full"], default="smoke")
    parser.add_argument("--methods", default="reasoningbank,no_memory")
    parser.add_argument("--method", choices=METHODS)
    parser.add_argument("--deadline")
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args()
    root = Path(args.root).resolve()
    if not root.is_relative_to(PROJECT) or root == PROJECT:
        raise ValueError("Results must be under this project.")
    methods = args.methods.split(",")
    if any(method not in METHODS for method in methods):
        raise ValueError("Unknown method")
    (root / "logs").mkdir(parents=True, exist_ok=True)
    if args.action == "launch-worker":
        if not args.method:
            raise RuntimeError("--method is required")
        command = [sys.executable, "-u", __file__, "worker", "--root", str(root),
                   "--stage", args.stage, "--method", args.method]
        if args.resume:
            command += ["--resume"]
        if args.deadline:
            command += ["--deadline", args.deadline]
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        logfile = root / "logs" / f"{args.stage}-{args.method}-resume-{stamp}.log"
        with logfile.open("a", encoding="utf-8") as log:
            child = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=log,
                                     stderr=subprocess.STDOUT, start_new_session=True)
        record = {"pid": child.pid, "started_utc": now(), "log": str(logfile),
                  "operational_source_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}
        write_json(logfile.with_suffix(".launcher.json"), record)
        print(json.dumps(record))
    elif args.action == "start-autopilot":
        command = [sys.executable, "-u", __file__, "autopilot", "--root", str(root),
                   "--methods", args.methods]
        if args.deadline:
            command += ["--deadline", args.deadline]
        log = (root / "logs/autopilot.log").open("a", encoding="utf-8")
        child = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=log,
                                 stderr=subprocess.STDOUT, start_new_session=True)
        log.close()
        write_json(root / "logs/autopilot-launcher.json", {"pid": child.pid, "started_utc": now()})
        print(json.dumps({"autopilot_pid": child.pid, "results": str(root), "deadline": args.deadline}))
    elif args.action == "autopilot":
        autopilot(args, root)
    elif args.action == "worker":
        worker(args, root)
    elif args.action == "supervise":
        supervise(args, root)
    else:
        key_environment()
        if "adaptive" in methods:
            for baseline in ("reasoningbank", "no_memory"):
                path = root / "results/full" / baseline / "metrics.json"
                result = json.loads(path.read_text()) if path.exists() else {}
                if not result.get("complete") or result.get("completed") != 182:
                    raise RuntimeError("Both full baselines must finish before adaptive starts.")
        if args.stage == "full":
            for method in methods:
                path = root / "results/smoke" / method / "metrics.json"
                result = json.loads(path.read_text()) if path.exists() else {}
                if not result.get("complete") or result.get("completed") != 2:
                    raise RuntimeError(f"The {method} smoke run must complete before its full run.")
        state_path = root / "logs" / f"{args.stage}-supervisor.json"
        if state_path.exists():
            state = json.loads(state_path.read_text())
            if state.get("state") == "running":
                raise RuntimeError("A supervisor for this stage is already recorded as running.")
        for method in methods:
            if (root / "results" / args.stage / method).exists() and not args.resume:
                raise RuntimeError("Output exists. Keep it and use a new experiment root.")
            frozen_source(root, method)
        command = [sys.executable, "-u", __file__, "supervise", "--root", str(root),
                   "--stage", args.stage, "--methods", args.methods]
        if args.deadline:
            command += ["--deadline", args.deadline]
        if args.resume:
            command += ["--resume"]
        log = (root / "logs" / f"{args.stage}-supervisor.log").open("a", encoding="utf-8")
        child = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=log,
                                 stderr=subprocess.STDOUT, start_new_session=True)
        log.close()
        write_json(root / "logs" / f"{args.stage}-launcher.json", {"pid": child.pid, "started_utc": now()})
        print(json.dumps({"supervisor_pid": child.pid, "results": str(root)}))

if __name__ == "__main__":
    main()
