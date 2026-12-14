"""Read the saved actions and their element labels for one project episode."""
import argparse
import gzip
import json
from pathlib import Path
import pickle
import re
import sys

PROJECT = Path(__file__).resolve().parents[2]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("episode", type=Path)
    args = parser.parse_args()
    episode = args.episode.resolve()
    if not episode.is_relative_to(PROJECT / "experiment_results"):
        raise RuntimeError("Only this project's recorded episodes may be inspected")
    if not episode.is_dir():
        raise FileNotFoundError(episode)
    sys.path.insert(0, str(PROJECT / "WebArena"))
    previous = None
    for path in sorted(episode.glob("step_*.pkl.gz"), key=lambda p: int(p.name.split('_')[1].split('.')[0])):
        with gzip.open(path, "rb") as stream:
            step = pickle.load(stream)
        obs = getattr(step, "obs", None) or {}
        action = getattr(step, "action", None)
        record = {"file": path.name, "action": action, "url": obs.get("url"),
                  "reward": getattr(step, "reward", None),
                  "terminated": getattr(step, "terminated", None),
                  "truncated": getattr(step, "truncated", None)}
        # BrowserGym stores the action chosen from this step's observation.
        ids = re.findall(r"(?:click|fill)\(['\"]([^'\"]+)", action or "")
        tree = obs.get("axtree_txt", "")
        if not isinstance(tree, str):
            tree = str(tree)
        record["action_element_labels"] = [line for line in tree.splitlines()
            if any(re.search(r"\[" + re.escape(bid) + r"\]", line) for bid in ids)]
        print(json.dumps(record, ensure_ascii=False, default=str))
        previous = step


if __name__ == "__main__":
    main()
