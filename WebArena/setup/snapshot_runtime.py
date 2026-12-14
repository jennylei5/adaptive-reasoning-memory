"""Record this project's installed runtime and cached tokenizer, without keys."""
import argparse
from datetime import datetime, timezone
import hashlib
from importlib import metadata
import json
from pathlib import Path
import platform
import re
import sys


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    parser.add_argument("runtime", type=Path)
    args = parser.parse_args()
    project = Path(__file__).resolve().parents[2]
    root, runtime = args.root.resolve(), args.runtime.resolve()
    if not root.is_relative_to(project) or runtime.name != "reasoning-bank-main-qwen":
        raise RuntimeError("Only this project's result/runtime directories are supported")
    tokenizer = runtime / "huggingface/hub/models--Qwen--Qwen3-0.6B"
    reference = tokenizer / "refs/main"
    revision = reference.read_text().strip() if reference.exists() else None
    files = {}
    if revision:
        if not re.fullmatch(r"[0-9a-f]{40,64}", revision):
            raise RuntimeError("Unexpected tokenizer cache revision")
        for name in ("tokenizer.json", "tokenizer_config.json", "special_tokens_map.json",
                     "vocab.json", "merges.txt", "config.json"):
            path = tokenizer / "snapshots" / revision / name
            if path.is_file():
                if not path.resolve().is_relative_to(runtime):
                    raise RuntimeError("Cached tokenizer asset escaped project runtime")
                files[name] = hashlib.sha256(path.read_bytes()).hexdigest()
    browsers = runtime / "ms-playwright"
    report = {"generated_utc": datetime.now(timezone.utc).isoformat(),
        "python_version": sys.version, "python_executable": sys.executable,
        "machine": platform.machine(), "system": platform.system(), "kernel_release": platform.release(),
        "runtime": str(runtime), "packages": {name: metadata.version(name) for name in (
            "browsergym-core", "browsergym-experiments", "browsergym-webarena", "libwebarena",
            "playwright", "greenlet", "openai", "torch", "transformers", "tokenizers", "nltk")},
        "tokenizer": {"proxy": "Qwen/Qwen3-0.6B", "cached_revision": revision,
                      "asset_sha256": files, "approximate_for_qwen37": True},
        "cached_browser_builds": sorted(p.name for p in browsers.iterdir() if p.is_dir() and not p.name.startswith(".")),
        "diagnostics_separate_from_experiment_venv": str(runtime / "diagnostics/venv"),
        "limits": "Does not pin the remote Qwen alias to a provider-internal weight revision; no API key or environment dump is saved."}
    (root / "runtime_snapshot.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps({"python_version": platform.python_version(), "tokenizer_revision": revision,
                      "tokenizer_assets": len(files), "browser_builds": report["cached_browser_builds"]}))


if __name__ == "__main__":
    main()
