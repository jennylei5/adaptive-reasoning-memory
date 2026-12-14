"""Sequential, isolated baseline runs with checked subprocesses and stage checkpoints."""
from __future__ import annotations
import argparse
from datetime import datetime, timezone
import hashlib
from importlib import metadata
import json
import os
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent

def atomic_json(path, value):
    path = Path(path)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)

def selected_tasks(website, start=0, end=None):
    configs = [json.loads(path.read_text(encoding="utf-8"))
               for path in Path(os.getenv("RB_CONFIG_DIR", str(HERE / "config_files"))).glob("*.json") if path.stem.isdigit()]
    configs.sort(key=lambda item: int(item["task_id"]))
    if website == "multi":
        configs = [item for item in configs if len(item["sites"]) > 1
                   and "map" not in item["sites"]]
    else:
        configs = [item for item in configs if item["sites"] == [website]]
    tasks = configs[start:end]
    if not tasks:
        raise ValueError("No matching tasks. Run setup/prepare_data.py first.")
    return tasks

def run_stage(arguments, environment):
    subprocess.run([sys.executable, *arguments], cwd=HERE, env=environment, check=True)

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--website", required=True,
                        choices=["shopping", "shopping_admin", "reddit", "gitlab", "multi"])
    parser.add_argument("--output_dir", required=True)
    parser.add_argument("--model", default=os.getenv("QWEN_LLM_MODEL", "qwen3.7-flash"))
    parser.add_argument("--memory_mode", choices=["no_memory", "reasoningbank", "adaptive"], required=True)
    parser.add_argument("--embedding_provider", default="qwen")
    parser.add_argument("--start_index", type=int, default=0)
    parser.add_argument("--end_index", type=int)
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args()
    adaptive = args.memory_mode == "adaptive"
    has_memory = args.memory_mode != "no_memory"
    if adaptive and args.embedding_provider != "qwen":
        parser.error("Adaptive V1 uses the existing Qwen query and item embeddings.")
    if args.start_index < 0 or (args.end_index is not None and args.end_index <= args.start_index):
        parser.error("Use a nonempty task slice with start_index >= 0.")
    tasks = selected_tasks(args.website, args.start_index, args.end_index)
    output = Path(args.output_dir).resolve()
    manifest_path = output / "manifest.json"
    settings = {
        "website": args.website, "model": args.model, "memory_mode": args.memory_mode,
        "task_ids": [task["task_id"] for task in tasks],
        "task_config_sha256": hashlib.sha256(
            json.dumps(tasks, sort_keys=True).encode()).hexdigest(),
        "base_url": os.getenv("QWEN_BASE_URL"),
        "thinking": os.getenv("QWEN_ENABLE_THINKING", "true"),
        "embedding_model": os.getenv("QWEN_EMBEDDING_MODEL", "qwen3.7-text-embedding"),
        "embedding_dimensions": os.getenv("QWEN_EMBEDDING_DIMENSIONS", "2560"),
        "embedding_provider": args.embedding_provider,
        "agent_temperature": 0.7, "self_judge_temperature": 0.0,
        "memory_temperature": 1.0, "max_steps": 30,
        "retrieved_experiences": 1 if has_memory else 0,
        "max_extracted_items": 3 if has_memory else 0,
        "consolidation": "adaptive_v1" if adaptive else "append_only" if has_memory else None,
        "max_input_tokens": 126000, "max_new_tokens": 65536,
        "tokenizer_proxy": os.getenv("QWEN_TOKENIZER", "Qwen/Qwen3-0.6B"),
        "benchmark": "libwebarena==0.0.4",
        "package_versions": {name: metadata.version(name) for name in (
            "browsergym-core", "browsergym-experiments", "browsergym-webarena",
            "libwebarena", "playwright", "openai", "torch", "transformers", "langchain-core")},
        "dependency_freeze": (HERE / "setup/installed-qwen.txt").read_text(encoding="utf-8")
                             if (HERE / "setup/installed-qwen.txt").exists() else None,
        "admin_snapshot": json.loads(Path(os.getenv("RB_ADMIN_ENVIRONMENT_FILE", str(HERE / "setup/admin_environment.json"))).read_text(encoding="utf-8-sig"))
                          if args.website == "shopping_admin" and Path(os.getenv("RB_ADMIN_ENVIRONMENT_FILE", str(HERE / "setup/admin_environment.json"))).exists() else None,
        "website_snapshot": json.loads(Path(os.environ["RB_WEBSITE_ENVIRONMENT_FILE"]).read_text(encoding="utf-8-sig"))
                            if args.website == "reddit" and os.getenv("RB_WEBSITE_ENVIRONMENT_FILE") else None,
        "source_sha256": {
            path: hashlib.sha256((HERE / path).read_bytes()).hexdigest()
            for path in ["qwen_backend.py", "memory_management.py", "memory_format.py",
                         "run.py", "induce_memory.py", "webarena_patch.py", "pipeline_memory.py",
                         "utils/clients.py", "autoeval/clients.py", "requirements-qwen.txt",
                         "setup/compat-qwen.txt", "setup/admin_env.sh", "setup/prepare_data.py",
                         "trajectory_storage.py", "trajectory_response.py",
                         "prompts/memory_instruction.py", "autoeval/prompts.py",
                         "autoeval/evaluator.py", "autoeval/evaluate_trajectory.py",
                         "agents/legacy/utils/chat_api.py", "agents/legacy/utils/llm_utils.py"]
        },
    }
    if adaptive:
        settings.update(consolidation_top_k=3, consolidation_temperature=0.0)
        for path in ("adaptive_store.py", "adaptive_memory.py", "adaptive_evidence.py",
                     "consolidate_memory.py", "prompts/adaptive_consolidation.py"):
            settings["source_sha256"][path] = hashlib.sha256((HERE / path).read_bytes()).hexdigest()
    if manifest_path.exists():
        previous = json.loads(manifest_path.read_text(encoding="utf-8"))
        if not args.resume or previous["settings"] != settings:
            raise ValueError("Run already exists or settings changed. Use --resume with "
                             "identical settings, or a new output directory.")
    else:
        if args.resume:
            raise ValueError("--resume requires an existing run manifest.")
        if output.exists() and any(output.iterdir()):
            raise ValueError("Output directory must be empty for a new run.")
        output.mkdir(parents=True, exist_ok=True)
        atomic_json(manifest_path, {
            "created_utc": datetime.now(timezone.utc).isoformat(), "settings": settings})
    environment = os.environ.copy()
    environment["QWEN_LLM_MODEL"] = args.model
    environment["QWEN_USAGE_LOG"] = str(output / "api_usage.jsonl")
    memory_path = output / "memory" / f"{args.website}.txt"
    memory_path.parent.mkdir(exist_ok=True)
    adaptive_database = memory_path.with_suffix(".sqlite3")
    for task in tasks:
        deadline = os.getenv("RB_DEADLINE_UTC")
        if deadline and datetime.now(timezone.utc) >= datetime.fromisoformat(deadline):
            atomic_json(output / "deadline_reached.json", {"next_task_id": task["task_id"], "deadline": deadline})
            raise SystemExit("Authorized overnight window ended; no new task started.")
        tid = str(task["task_id"])
        task_name = f"webarena.{tid}"
        result = output / task_name
        checkpoint = output / f"{task_name}.stages.json"
        state = json.loads(checkpoint.read_text(encoding="utf-8")) if checkpoint.exists() else {}
        environment["RB_CURRENT_TASK"] = task_name
        if not state.get("inference"):
            if result.exists():
                # A successful run can finish before its checkpoint is committed.
                if not (result / "trajectory_complete.json").exists():
                    raise RuntimeError(f"{task_name}: trajectory finalization did not complete.")
                summary = json.loads((result / "summary_info.json").read_text(encoding="utf-8"))
                if summary.get("err_msg"):
                    raise RuntimeError(f"{task_name} has an execution error. Keep artifacts "
                                       "and resolve it before resuming; do not skip this task.")
            else:
                command = ["run.py", "--task_name", task_name, "--model_name", args.model,
                           "--results_path", str(output),
                           "--embedding_provider", args.embedding_provider]
                if has_memory:
                    command += ["--memory_path", str(memory_path)]
                if adaptive:
                    command += ["--adaptive-store", str(adaptive_database)]
                run_stage(command, environment)
            state["inference"] = True
            atomic_json(checkpoint, state)
        if has_memory:
            if not state.get("self_judge"):
                run_stage(["-m", "autoeval.evaluate_trajectory",
                           "--result_dir", str(result), "--model", args.model,
                           "--log_dir", str(output / "autoeval")], environment)
                verdict = json.loads((result / f"{args.model}_autoeval.json").read_text(encoding="utf-8"))
                if not verdict or type(verdict[0].get("rm")) is not bool:
                    raise RuntimeError(f"Invalid self-judgment for {task_name}; not stored as failure.")
                state["self_judge"] = True
                atomic_json(checkpoint, state)
            if not state.get("memory"):
                extract = ["induce_memory.py", "--result_dir", str(output), "--task", task_name,
                           "--criteria", "autoeval", "--memory_mode", "reasoningbank", "--model", args.model,
                           "--embedding_provider", args.embedding_provider]
                if adaptive:
                    if not state.get("extraction"):
                        run_stage(extract + ["--candidates-only", "--output_path",
                                             str(result / "adaptive_candidates.json")], environment)
                        state["extraction"] = True
                        atomic_json(checkpoint, state)
                    run_stage(["consolidate_memory.py", "--episode", str(result), "--database",
                               str(adaptive_database), "--model", args.model], environment)
                else:
                    run_stage(extract + ["--output_path", str(memory_path.with_suffix(".jsonl"))], environment)
                state["memory"] = True
                atomic_json(checkpoint, state)
        state["complete"] = True
        atomic_json(checkpoint, state)
        print(f"Completed {task_name}", flush=True)

if __name__ == "__main__":
    main()

