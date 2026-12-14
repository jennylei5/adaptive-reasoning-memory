"""One small same-model access probe; never print the API key or prompt text."""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys

PROJECT = Path(__file__).resolve().parents[2]
ROOT = PROJECT / "experiment_results/admin_20261204_0155/attempt02"


def main():
    source = ROOT / "source/baseline/WebArena"
    sys.path.insert(0, str(source))
    if not os.environ.get("DASHSCOPE_API_KEY"):
        os.environ["DASHSCOPE_API_KEY"] = (Path(os.environ["RB_RUNTIME_DIR"]) / "api_key").read_text().strip()
    os.environ["QWEN_USAGE_LOG"] = str(ROOT / "logs/model-access-probe-usage.jsonl")
    os.environ["RB_CURRENT_TASK"] = "access_probe"
    from qwen_backend import chat
    result = {"utc": datetime.now(timezone.utc).isoformat(), "model": os.environ["QWEN_LLM_MODEL"],
              "base_url": os.environ["QWEN_BASE_URL"]}
    try:
        _, response = chat([{"role": "user", "content": "Reply with only OK."}],
            temperature=0.7, max_tokens=65536, role="model_access_probe")
        result.update(state="ok", returned_model=response.model)
    except Exception as error:
        result.update(state="error", error_type=type(error).__name__, status_code=getattr(error, "status_code", None))
        body = getattr(error, "body", None)
        if isinstance(body, dict):
            result["error_code"] = body.get("code")
    with (ROOT / "logs/model_access_checks.jsonl").open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(result) + "\n")
    print(json.dumps(result))


if __name__ == "__main__":
    main()
