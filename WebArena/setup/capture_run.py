"""Run the frozen actor with lazy diff and certified model-failure outcomes."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import runpy
import sys

from lazy_diff import install_lazy_diff
from model_failures import certify
from dns_retry import install_dns_retry
from html_evaluation_retry import install_html_retry


def main():
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--source", type=Path, required=True)
    args, rest = parser.parse_known_args()
    project = Path(os.environ["RB_PROJECT_ROOT"]).resolve() if os.getenv("RB_PROJECT_ROOT") else Path(__file__).resolve().parents[2]
    source = args.source.resolve()
    output = Path(os.environ["QWEN_USAGE_LOG"]).resolve().parent
    if not source.is_relative_to(project) or not output.is_relative_to(project):
        raise RuntimeError("Actor source and output must stay in this project run")
    sys.path.insert(0, str(source))
    import qwen_backend
    install_dns_retry(qwen_backend)
    from webarena.evaluation_harness import evaluators
    install_html_retry(evaluators)
    from agents.legacy import dynamic_prompting
    install_lazy_diff(dynamic_prompting)
    helpers = (Path(__file__), Path(__file__).with_name("lazy_diff.py"), Path(__file__).with_name("model_failures.py"),
               Path(__file__).with_name("dns_retry.py"), Path(__file__).with_name("html_evaluation_retry.py"))
    record = {"utc": datetime.now(timezone.utc).isoformat(), "task": os.environ["RB_CURRENT_TASK"],
              "mode": "lazy_diff_prompt_equivalent", "source": str(source),
              "helper_sha256": {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in helpers}}
    with (output / "prompt_runtime_instrumentation.jsonl").open("a", encoding="utf-8") as log:
        log.write(json.dumps(record) + "\n")
    sys.argv = [str(source / "run.py"), *rest]
    try:
        runpy.run_path(str(source / "run.py"), run_name="__main__")
    except RuntimeError:
        task_dir = output / os.environ["RB_CURRENT_TASK"]
        if not certify(task_dir):
            raise
        print("Certified exhausted model action parsing as the recorded zero-reward task failure; no actor retry.", flush=True)


if __name__ == "__main__":
    main()
