"""Generate local metadata from the SAME task catalog used by BrowserGym."""
import argparse
import hashlib
from importlib import metadata, resources
import json
import os
from pathlib import Path


def catalog():
    if metadata.version("libwebarena") != "0.0.4":
        raise RuntimeError("Expected original libwebarena==0.0.4")
    source = resources.files("webarena").joinpath("test.raw.json").read_text()
    for site in ("SHOPPING_ADMIN", "SHOPPING", "REDDIT", "GITLAB", "WIKIPEDIA", "MAP", "HOMEPAGE"):
        source = source.replace(f"__{site}__", os.environ[f"WA_{site}"])
    return json.loads(source)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--website", choices=("shopping_admin", "reddit"), default="shopping_admin")
    args = parser.parse_args()
    import nltk
    destination = Path(os.environ["NLTK_DATA"])
    destination.mkdir(parents=True, exist_ok=True)
    nltk.data.path[:] = [str(destination)]
    try:
        nltk.data.find("tokenizers/punkt_tab/english/")
    except LookupError:
        nltk.download("punkt_tab", download_dir=str(destination), quiet=True, raise_on_error=True)
    # The original evaluator tokenizes one-character reference answers.
    nltk.word_tokenize("1")
    tasks = catalog()
    target = Path(os.getenv("RB_CONFIG_DIR", str(Path(__file__).resolve().parents[1] / "config_files")))
    target.mkdir(parents=True, exist_ok=True)
    for task in tasks:
        path = target / f"{task['task_id']}.json"
        if path.exists():
            if json.loads(path.read_text(encoding="utf-8-sig")) != task:
                raise RuntimeError(f"Existing task differs from the original catalog: {path}")
            continue
        path.write_text(json.dumps(task, ensure_ascii=False, indent=2), encoding="utf-8")
    expected_counts = {"shopping_admin": 182, "reddit": 106}
    selected = [task for task in tasks if task["sites"] == [args.website]]
    if len(selected) != expected_counts[args.website]:
        raise RuntimeError(f"Unexpected {args.website} task count: {len(selected)}")
    print(f"Original catalog: {len(tasks)} tasks; single-site {args.website}: {len(selected)}")
    print("Task catalog SHA256:", hashlib.sha256(json.dumps(tasks, sort_keys=True).encode()).hexdigest())


if __name__ == "__main__":
    main()
