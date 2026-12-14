"""Transparent memory-response capture; the caller receives the original tuple."""
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4


def install_memory_capture(registry, model, destination):
    original = registry[model]
    destination = Path(destination)

    class Capture(original):
        def one_step_chat(self, *args, **kwargs):
            response = super().one_step_chat(*args, **kwargs)
            destination.mkdir(parents=True, exist_ok=True)
            name = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid4().hex[:8] + ".md"
            (destination / name).write_text(response[0], encoding="utf-8")
            return response

    registry[model] = Capture
