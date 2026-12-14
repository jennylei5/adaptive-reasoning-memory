"""Audit saved experimental artifacts without importing the model runtime."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from evaluation_recovery import verified as verified_evaluation_recovery


def digest(data):
    return hashlib.sha256(data).hexdigest()


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def records(path):
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def label_change_only(before, after):
    """Independently inspect every changed line; never compare model meaning."""
    old, new = before.splitlines(keepends=True), after.splitlines(keepends=True)
    if len(old) != len(new):
        return False
    for left, right in zip(old, new):
        if left == right:
            continue
        case_label = re.sub(r"^(##[ \t]+)(title|description|content)\b",
                            lambda match: match.group(1) + match.group(2).capitalize(), left, flags=re.I)
        if right == case_label:
            continue
        title = re.match(r"^(##[ \t]+)([^\r\n]+)(\r?\n)?$", left)
        if title and any(right == title.group(1) + label + " " + title.group(2) + (title.group(3) or "")
                         for label in ("Title", "Content")):
            continue
        return False
    return True


def audit(root):
    checks = []
    methods = {}
    full_manifest = root / "source/baseline/source_manifest.json"
    if full_manifest.exists():
        snapshot = full_manifest.parent / "WebArena"
        changed = [name for name, expected in read(full_manifest)["sha256"].items()
                   if not (snapshot / name).exists() or digest((snapshot / name).read_bytes()) != expected]
        checks.append({"check": "entire_frozen_baseline_snapshot", "passed": not changed, "mismatches": changed})
    for method in ("reasoningbank", "no_memory"):
        output = root / "results/full" / method
        manifest = output / "manifest.json"
        if not manifest.exists():
            continue
        settings = read(manifest)["settings"]
        frozen = root / "source/baseline/WebArena"
        changed = [name for name, expected in settings["source_sha256"].items()
                   if not (frozen / name).exists() or digest((frozen / name).read_bytes()) != expected]
        checks.append({"check": f"{method}:frozen_source_hashes", "passed": not changed, "mismatches": changed})
        completed = {p.name.split(".")[1] for p in output.glob("webarena.*.stages.json") if read(p).get("complete")}
        bank = records(output / "memory/shopping_admin.jsonl")
        cache = records(output / "memory/shopping_admin_embeddings.jsonl")
        if method == "reasoningbank":
            bank_ids = [str(row["task_id"]) for row in bank]
            cache_ids = [str(row["id"]) for row in cache]
            checks.extend([
                {"check": "unique_memory_experiences", "passed": len(bank_ids) == len(set(bank_ids))},
                {"check": "unique_query_embeddings", "passed": len(cache_ids) == len(set(cache_ids))},
                {"check": "completed_tasks_have_memory_and_embedding",
                 "passed": completed <= set(bank_ids) & set(cache_ids)},
                {"check": "embedding_model_dimensions", "passed": all(
                    row.get("model") == settings["embedding_model"] and
                    len(row["embedding"]) == int(settings["embedding_dimensions"]) for row in cache)},
                {"check": "embeddings_finite_nonzero", "passed": all(
                    all(math.isfinite(value) for value in row["embedding"]) and
                    any(value != 0 for value in row["embedding"]) for row in cache)},
                {"check": "one_to_three_complete_items_per_experience", "passed": all(
                    1 <= len(row["memory_items"]) <= 3 and all(
                        all(re.search(rf"(?m)^##\s+{field}\b", item) for field in ("Title", "Description", "Content"))
                        for item in row["memory_items"]) for row in bank)},
                {"check": "query_cache_text_matches_experience", "passed": all(
                    any(str(entry["task_id"]) == str(row["id"]) and entry["query"] == row["text"] for entry in bank)
                    for row in cache)},
            ])
        else:
            checks.append({"check": "no_memory_has_no_bank_or_online_self_judging",
                           "passed": not bank and not cache and not list(output.glob("webarena.*/*_autoeval.json"))})
        methods[method] = {"completed": len(completed), "bank_experiences": len(bank),
                           "query_embeddings": len(cache), "items": sum(len(row["memory_items"]) for row in bank)}
        for marker in output.glob("webarena.*/evaluation_recovery.json"):
            checks.append({"check": f"{method}:{marker.parent.name}_official_evaluation_recovery",
                           "passed": verified_evaluation_recovery(marker.parent) is not None})

    events = []
    for path in sorted((root / "results/full/reasoningbank").glob("webarena.*/memory_extractions/field_label_events.jsonl")):
        raw_files = {digest(p.read_bytes()): p for p in path.parent.glob("*.md") if not p.name.endswith("-normalized.md")}
        for event in records(path):
            raw = raw_files.get(event["raw_sha256"])
            normalized = path.parent / f"{event['raw_sha256'][:12]}-normalized.md"
            valid_hash = normalized.exists() and digest(normalized.read_bytes()) == event["canonical_sha256"]
            valid_change = bool(raw and valid_hash and label_change_only(
                raw.read_text(encoding="utf-8"), normalized.read_text(encoding="utf-8")))
            events.append({"task": path.parent.parent.name, "raw_sha256": event["raw_sha256"],
                           "raw_found": bool(raw), "normalized_hash_valid": valid_hash,
                           "strategy_wording_preserved": valid_change})
    checks.append({"check": "all_recorded_field_normalizations_change_labels_only",
                   "passed": all(event["strategy_wording_preserved"] for event in events), "events_checked": len(events)})
    for path in sorted((root / "aborted").glob("*/incident.json")):
        incident = read(path)
        episode = path.parent / f"webarena.{incident['task']}"
        mismatches = []
        for name, expected in incident.get("sha256", {}).items():
            target = (episode / name).resolve()
            if (not target.is_relative_to(episode.resolve()) or not target.is_file()
                    or digest(target.read_bytes()) != expected):
                mismatches.append(name)
        checks.append({"check": f"{incident['method']}:archived_incident_{incident['task']}_unchanged",
                       "passed": bool(incident.get("sha256")) and not mismatches, "mismatches": mismatches})
    report = {"generated_utc": datetime.now(timezone.utc).isoformat(), "snapshot_while_running": True,
              "all_checks_passed": all(row["passed"] for row in checks), "methods": methods,
              "checks": checks, "normalization_events": events,
              "limits": "Structural and byte-level audit only; does not establish memory correctness or experimental efficacy. Concurrent appends may require rerunning."}
    (root / "integrity_audit.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    args = parser.parse_args()
    result = audit(args.root.resolve())
    print(json.dumps({key: result[key] for key in ("generated_utc", "all_checks_passed", "methods", "checks")}, indent=2))
