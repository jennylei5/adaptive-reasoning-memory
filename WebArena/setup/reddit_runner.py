"""Isolated Reddit experiment launcher. Importing this module never starts a run."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import sys

from overnight import PROJECT, HERE, checked, frozen_source, key_environment, now, write_json

PORTS = {"reasoningbank": 19020, "no_memory": 19021, "adaptive": 19022}


def worker(args, root):
    method, stage = args.method, args.stage
    # Baseline and adaptive workers may start together; each freezes its own
    # source tree so no worker can observe a partially copied shared tree.
    source = frozen_source(root / "source_per_method" / method, method)
    output = root / "results" / stage / method
    metadata = root / "environments" / f"{stage}-{method}.json"
    config_dir = root / "configs" / method
    env = key_environment()
    port = PORTS[method]
    env.update({
        "WA_REDDIT": f"http://localhost:{port}", "REDDIT": f"http://localhost:{port}",
        "RB_CONFIG_DIR": str(config_dir), "RB_WEBSITE_ENVIRONMENT_FILE": str(metadata),
        "RB_INSTRUMENTATION_ISOLATE_METHOD": "1",
        "RB_PROJECT_ROOT": str(PROJECT),
        # The Qwen tokenizer proxy is cached locally. Keep task startup independent
        # of Hugging Face DNS while leaving model/API calls unchanged.
        "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1",
        "PYTHONPATH": str(source), "PYTHONUNBUFFERED": "1",
        "QWEN_USAGE_LOG": str(root / "logs" / f"{stage}-{method}-preflight-usage.jsonl"),
        "RB_CURRENT_TASK": "preflight",
    })
    status_path = root / "logs" / f"{stage}-{method}.status.json"
    status = {"website": "reddit", "method": method, "stage": stage,
              "pid": os.getpid(), "started_utc": now(), "state": "preparing",
              "resume": args.resume, "output": str(output)}
    write_json(status_path, status)
    try:
        if args.resume:
            if not (output / "manifest.json").exists() or not metadata.exists():
                raise RuntimeError("Resume requires the original manifest and website identity.")
            expected = json.loads(metadata.read_text(encoding="utf-8-sig"))
            actual = subprocess.check_output(["docker", "inspect", expected["container"],
                "--format", "{{.Id}} {{.Image}} {{.State.Running}}"], text=True).strip().split()
            if len(actual) != 3 or actual[0] != expected["container_id"] or actual[1] != expected["image_id"]:
                raise RuntimeError("Reddit container changed; refusing to resume against reset state.")
            if actual[2] != "true":
                checked(["docker", "start", expected["container"]], cwd=HERE, env=env)
        else:
            if output.exists():
                raise RuntimeError("Existing output; use a new experiment root or --resume.")
            metadata.parent.mkdir(parents=True, exist_ok=True)
            script = subprocess.check_output(["wslpath", "-w", str(HERE / "setup/setup_reddit.ps1")], text=True).strip()
            metadata_win = subprocess.check_output(["wslpath", "-w", str(metadata)], text=True).strip()
            checked(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", script,
                     "-Action", "Reset", "-Method", method, "-MetadataPath", metadata_win],
                    cwd=HERE, env=env)
            checked([sys.executable, source / "setup/prepare_data.py", "--website", "reddit"], cwd=source, env=env)
        checked([sys.executable, source / "setup/preflight.py", "--website", "reddit", "--api"],
                cwd=source, env=env)
        status.update(state="running", pipeline_started_utc=now())
        write_json(status_path, status)
        command = [sys.executable, "-u", HERE / "setup/capture_pipeline.py", "--source", source,
                   "--", "--website", "reddit", "--memory_mode", method,
                   "--model", env["QWEN_LLM_MODEL"], "--embedding_provider", "qwen",
                   "--output_dir", output]
        if stage == "smoke":
            command += ["--end_index", "2"]
        if args.resume:
            command += ["--resume"]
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


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("check", "worker", "launch"))
    parser.add_argument("--root", required=True)
    parser.add_argument("--stage", choices=("smoke", "full"), default="smoke")
    parser.add_argument("--method", choices=PORTS, required=True)
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args()
    root = Path(args.root).resolve()
    results_parent = PROJECT / "experiment_results"
    if not root.is_relative_to(results_parent) or not root.name.startswith("reddit_"):
        parser.error("Use a dedicated experiment_results/reddit_* directory.")
    if args.action == "check":
        print(json.dumps({"website": "reddit", "method": args.method,
                          "stage": args.stage, "root": str(root),
                          "port": PORTS[args.method], "tasks": 2 if args.stage == "smoke" else 106}))
        return
    if args.stage == "full" and not args.resume:
        smoke = root / "results/smoke" / args.method / "metrics.json"
        result = json.loads(smoke.read_text()) if smoke.exists() else {}
        if not result.get("complete") or result.get("completed") != 2:
            parser.error("This method's Reddit smoke run must complete before its full run.")
    output = root / "results" / args.stage / args.method
    if args.action == "launch":
        if output.exists() and not args.resume:
            parser.error("Output exists; use --resume or a new experiment root.")
        (root / "logs").mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        logfile = root / "logs" / f"{args.stage}-{args.method}-{stamp}.log"
        command = [sys.executable, "-u", __file__, "worker", "--root", str(root),
                   "--stage", args.stage, "--method", args.method]
        if args.resume:
            command.append("--resume")
        with logfile.open("a", encoding="utf-8") as log:
            child = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=log,
                                     stderr=subprocess.STDOUT, start_new_session=True)
        print(json.dumps({"pid": child.pid, "log": str(logfile), "output": str(output)}))
    else:
        (root / "logs").mkdir(parents=True, exist_ok=True)
        worker(args, root)


if __name__ == "__main__":
    main()
