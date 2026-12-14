"""Lossless, audited field-label adapter around a frozen strict parser."""
import hashlib
import importlib.util
import json
from pathlib import Path


def install_label_adapter(module, destination):
    local = Path(__file__).resolve().parent / "memory_format.py"
    normalizer_file = local if local.exists() else Path(__file__).resolve().parents[1] / "memory_format.py"
    spec = importlib.util.spec_from_file_location("rb_canonical_field_labels", normalizer_file)
    normalizer = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(normalizer)
    original = module.parse_memory_items
    destination = Path(destination)

    def parse(text, max_items=3):
        canonical = normalizer.normalize_memory_labels(text)
        items = original(canonical, max_items=max_items)
        if canonical != text:
            destination.mkdir(parents=True, exist_ok=True)
            raw_hash = hashlib.sha256(text.encode()).hexdigest()
            normalized_hash = hashlib.sha256(canonical.encode()).hexdigest()
            (destination / f"{raw_hash[:12]}-normalized.md").write_text(canonical, encoding="utf-8")
            with (destination / "field_label_events.jsonl").open("a", encoding="utf-8") as log:
                log.write(json.dumps({"raw_sha256": raw_hash, "canonical_sha256": normalized_hash,
                    "action": "normalize_field_labels_only", "items": len(items),
                    "normalizer_sha256": hashlib.sha256(normalizer_file.read_bytes()).hexdigest()}) + "\n")
        return items

    module.parse_memory_items = parse
