"""Run the frozen self-judge with only bounded DNS transport recovery."""
import argparse
import os
from pathlib import Path
import runpy
import sys
from dns_retry import install_dns_retry


def main():
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--source", type=Path, required=True)
    args, rest = parser.parse_known_args()
    if rest and rest[0] == "--":
        rest = rest[1:]
    source = args.source.resolve()
    project = Path(os.environ["RB_PROJECT_ROOT"]).resolve() if os.getenv("RB_PROJECT_ROOT") else Path(__file__).resolve().parents[2]
    if not source.is_relative_to(project):
        raise RuntimeError("Source must remain inside this project run")
    sys.path.insert(0, str(source))
    import qwen_backend
    install_dns_retry(qwen_backend)
    sys.argv = ["autoeval.evaluate_trajectory", *rest]
    runpy.run_module("autoeval.evaluate_trajectory", run_name="__main__")


if __name__ == "__main__":
    main()
