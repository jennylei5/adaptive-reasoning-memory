"""Retry only a failed extraction, preserving the original frozen algorithm."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from uuid import uuid4
from field_labels import install_label_adapter
from dns_retry import install_dns_retry


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    parser.add_argument("task", type=int)
    parser.add_argument("--replay", type=Path)
    args = parser.parse_args()
    if args.replay:
        args.replay = args.replay.resolve()
    root = args.root.resolve()
    project = Path(__file__).resolve().parents[2]
    if not root.is_relative_to(project):
        raise RuntimeError("Results must be inside this project")
    output = root / "results/full/reasoningbank"
    task = f"webarena.{args.task}"
    stages = json.loads((output / f"{task}.stages.json").read_text())
    if not stages.get("inference") or not stages.get("self_judge") or stages.get("complete"):
        raise RuntimeError("Retry requires completed inference/self-judge and incomplete memory stage")
    environment_file = root / "environments/full-reasoningbank.json"
    identity = json.loads(environment_file.read_text(encoding="utf-8-sig"))
    actual = subprocess.check_output(["docker", "inspect", identity["container"], "--format", "{{.Id}}"], text=True).strip()
    if actual != identity["container_id"]:
        raise RuntimeError("Website changed; retry is unsafe")
    os.environ.update({"RB_CONFIG_DIR": str(root / "configs/reasoningbank"),
        "RB_ADMIN_ENVIRONMENT_FILE": str(environment_file),
        "QWEN_USAGE_LOG": str(output / "api_usage.jsonl"), "RB_CURRENT_TASK": task})
    if not os.environ.get("DASHSCOPE_API_KEY"):
        os.environ["DASHSCOPE_API_KEY"] = (Path(os.environ["RB_RUNTIME_DIR"]) / "api_key").read_text().strip()
    source = root / "source/baseline/WebArena"
    sys.path.insert(0, str(source))
    os.chdir(source)
    import qwen_backend
    install_dns_retry(qwen_backend)
    import induce_memory
    original = induce_memory.CLIENT_DICT[os.environ["QWEN_LLM_MODEL"]]
    raw_directory = output / task / "memory_extractions"
    raw_directory.mkdir(exist_ok=True)
    if args.replay:
        args.replay = args.replay.resolve()
        if not args.replay.is_relative_to(raw_directory.resolve()):
            raise RuntimeError("Replay must use this task's saved raw response")
    install_label_adapter(induce_memory, raw_directory)

    class CaptureExtraction(original):
        def one_step_chat(self, *messages, **settings):
            response = (args.replay.read_text(encoding="utf-8"), None) if args.replay else super().one_step_chat(*messages, **settings)
            if args.replay:
                print("Replaying the saved response without a new extraction call.", flush=True)
                return response
            filename = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid4().hex[:8] + ".md"
            (raw_directory / filename).write_text(response[0], encoding="utf-8")
            print("Raw extraction saved:", raw_directory / filename, flush=True)
            return response

    induce_memory.CLIENT_DICT[os.environ["QWEN_LLM_MODEL"]] = CaptureExtraction
    induce_memory.args = argparse.Namespace(result_dir=str(output), output_path=str(output / "memory/shopping_admin.jsonl"),
        criteria="autoeval", model=os.environ["QWEN_LLM_MODEL"], embedding_provider="qwen", task=task,
        memory_mode="reasoningbank")
    record = {"utc": datetime.now(timezone.utc).isoformat(), "task": task,
              "reason": "replay_saved_response_with_field_label_adapter" if args.replay else "retry_same_extraction_after_format_validation_failure",
              "replay": str(args.replay) if args.replay else None,
              "helper_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}
    record["dns_retry_sha256"] = hashlib.sha256(Path(__file__).with_name("dns_retry.py").read_bytes()).hexdigest()
    with (root / "logs/extraction_retries.jsonl").open("a", encoding="utf-8") as log:
        log.write(json.dumps(record) + "\n")
    induce_memory.main()
    print("Extraction retry completed; the normal pipeline checkpoint can now resume.")


if __name__ == "__main__":
    main()
