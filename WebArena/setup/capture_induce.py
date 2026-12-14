"""Execute the frozen extractor unchanged, with transparent response recording."""
import argparse
import os
from pathlib import Path
import re
import runpy
import sys
from captured_clients import install_memory_capture
from field_labels import install_label_adapter
from dns_retry import install_dns_retry


def main():
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--source", type=Path, required=True)
    args, rest = parser.parse_known_args()
    project = Path(os.environ["RB_PROJECT_ROOT"]).resolve() if os.getenv("RB_PROJECT_ROOT") else Path(__file__).resolve().parents[2]
    source = args.source.resolve()
    if not source.is_relative_to(project):
        raise RuntimeError("Frozen source must stay in this project")
    sys.path.insert(0, str(source))
    import qwen_backend
    install_dns_retry(qwen_backend)
    from utils.clients import CLIENT_DICT
    task = os.environ["RB_CURRENT_TASK"]
    if not re.fullmatch(r"webarena\.\d+", task):
        raise RuntimeError("Unknown task identity for raw capture")
    output = Path(os.environ["QWEN_USAGE_LOG"]).resolve().parent
    if not output.is_relative_to(project):
        raise RuntimeError("Raw outputs must stay in this project")
    install_memory_capture(CLIENT_DICT, os.environ["QWEN_LLM_MODEL"], output / task / "memory_extractions")
    import memory_format
    install_label_adapter(memory_format, output / task / "memory_extractions")
    sys.argv = [str(source / "induce_memory.py"), *rest]
    runpy.run_path(str(source / "induce_memory.py"), run_name="__main__")


if __name__ == "__main__":
    main()
