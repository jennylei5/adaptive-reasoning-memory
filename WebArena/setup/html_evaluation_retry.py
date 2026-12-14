"""One same-parameter retry for a read-only HTML evaluator's page-load timeout."""
from datetime import datetime, timezone
from functools import wraps
import json
import os
from pathlib import Path
import time
from urllib.parse import urlsplit

from playwright.sync_api import TimeoutError as PlaywrightTimeout


def eligible(config_file, page):
    try:
        config = json.loads(Path(config_file).read_text())
        targets = config["eval"]["program_html"]
        if len(targets) != 1:
            return False
        target = targets[0]
        location = urlsplit(target["url"])
        return bool(location.scheme in {"http", "https"} and location.netloc == urlsplit(page.url).netloc
            and set(target) == {"url", "locator", "required_contents"}
            and target["required_contents"]
            and not (set(target["required_contents"]) - {"must_include", "exact_match"})
            and (not target["locator"] or target["locator"].startswith(("document.", "[...document."))))
    except (OSError, ValueError, KeyError, TypeError):
        return False


def record(event):
    usage = os.environ.get("QWEN_USAGE_LOG")
    if not usage:
        return
    path = Path(usage).parent / "html_evaluation_retries.jsonl"
    with path.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps({"utc": datetime.now(timezone.utc).isoformat(),
            "task": os.environ.get("RB_CURRENT_TASK"), "navigation_timeout_ms": 10000,
            "actor_replayed": False, "task_actions_added": 0, **event}) + "\n")


def install_html_retry(evaluators, *, sleep=time.sleep, logger=record):
    cls = evaluators.HTMLContentEvaluator
    original = cls.__call__
    if getattr(original, "_rb_html_retry", False):
        return

    @wraps(original)
    def wrapped(self, trajectory, config_file, page, client=None):
        can_retry = eligible(config_file, page)
        for attempt in range(2):
            existing = list(page.context.pages)
            try:
                score = original(self, trajectory, config_file, page, client)
                if attempt:
                    logger({"state": "recovered", "score": float(score), "attempt": attempt + 1})
                return score
            except PlaywrightTimeout as error:
                known = str(error).startswith("Page.goto: Timeout 10000ms exceeded.")
                if not can_retry or not known:
                    raise
                logger({"state": "exhausted" if attempt else "waiting_to_retry_same_evaluation",
                        "attempt": attempt + 1, "delay_seconds": 0 if attempt else 15})
                if attempt:
                    raise
                # Only the failed evaluator's newly-created tab is discarded.
                # Existing tabs, including the actor's live page, remain intact.
                for created in list(page.context.pages):
                    if all(created is not old for old in existing):
                        created.close()
                sleep(15)
    wrapped._rb_html_retry = True
    cls.__call__ = wrapped
