"""Wrap frozen subprocesses for capture and prompt-equivalent runtime fixes."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys


def main():
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--source", type=Path, required=True)
    args, rest = parser.parse_known_args()
    if rest and rest[0] == "--":
        rest = rest[1:]
    source = args.source.resolve()
    project = Path(__file__).resolve().parents[2]
    if not source.is_relative_to(project):
        raise RuntimeError("Frozen source must stay in this project")
    sys.path.insert(0, str(source))
    import pipeline_memory
    original = pipeline_memory.run_stage
    capture_script = Path(__file__).with_name("capture_induce.py")
    actor_script = Path(__file__).with_name("capture_run.py")
    utility_script = Path(__file__).with_name("capture_utility.py")

    def run_stage(arguments, environment):
        if arguments and arguments[0] == "run.py":
            subprocess.run([sys.executable, "-u", str(actor_script), "--source", str(source), *arguments[1:]],
                           cwd=source, env=environment, check=True)
        elif arguments and arguments[0] == "induce_memory.py":
            subprocess.run([sys.executable, "-u", str(capture_script), "--source", str(source), *arguments[1:]],
                           cwd=source, env=environment, check=True)
        elif arguments[:2] == ["-m", "autoeval.evaluate_trajectory"]:
            subprocess.run([sys.executable, "-u", str(utility_script), "--source", str(source), "--", *arguments[2:]],
                           cwd=source, env=environment, check=True)
        else:
            original(arguments, environment)

    pipeline_memory.run_stage = run_stage
    output = Path(rest[rest.index("--output_dir") + 1]).resolve()
    if not output.is_relative_to(project):
        raise RuntimeError("Outputs must stay in this project")
    files = (Path(__file__), capture_script, actor_script, Path(__file__).with_name("lazy_diff.py"),
             utility_script, Path(__file__).with_name("dns_retry.py"),
             Path(__file__).with_name("html_evaluation_retry.py"),
             Path(__file__).resolve().parents[1] / "model_failures.py",
             Path(__file__).with_name("captured_clients.py"),
             Path(__file__).with_name("field_labels.py"), Path(__file__).resolve().parents[1] / "memory_format.py")
    contents = {p.name: p.read_bytes() for p in files}
    hashes = {name: hashlib.sha256(data).hexdigest() for name, data in contents.items()}
    version = hashlib.sha256(json.dumps(hashes, sort_keys=True).encode()).hexdigest()[:12]
    snapshot = output.parent.parent.parent / "instrumentation" / version
    if os.getenv("RB_INSTRUMENTATION_ISOLATE_METHOD") == "1":
        snapshot = snapshot / output.name
    snapshot.mkdir(parents=True, exist_ok=True)
    for name, data in contents.items():
        (snapshot / name).write_bytes(data)
    capture_script = snapshot / "capture_induce.py"
    actor_script = snapshot / "capture_run.py"
    utility_script = snapshot / "capture_utility.py"
    record = {"utc": datetime.now(timezone.utc).isoformat(), "mode": "raw_capture_field_labels_lazy_diff_certified_model_failures_dns_and_html_load_recovery",
              "source_sha256": hashes, "snapshot": str(snapshot)}
    capture_log = (output.parent.parent.parent / "logs" /
                   (f"capture_instrumentation-{output.name}.jsonl"
                    if os.getenv("RB_INSTRUMENTATION_ISOLATE_METHOD") == "1"
                    else "capture_instrumentation.jsonl"))
    with capture_log.open("a", encoding="utf-8") as log:
        log.write(json.dumps(record) + "\n")
    sys.argv = [str(source / "pipeline_memory.py"), *rest]
    pipeline_memory.main()


if __name__ == "__main__":
    main()
