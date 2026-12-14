"""No-network checks for the observer that resumes authorized baseline tasks."""
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

SPEC = importlib.util.spec_from_file_location("checkpoint_continuation",
    Path(__file__).resolve().parents[1] / "setup/continue_baselines.py")
observer = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(observer)


class ContinuationTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.write("continuation_policy.json", {"enabled": True})
        self.write("results/full/no_memory/metrics.json", {"complete": True, "completed": 182})
        self.write("logs/full-reasoningbank.status.json", {"state": "error", "pid": 123456789})
        self.write("results/full/reasoningbank/deadline_reached.json", {"utc": "test"})
        self.log = self.root / "logs/full-reasoningbank.log"
        self.log.write_text("Authorized overnight window ended; no new task started.", encoding="utf-8")

    def write(self, name, value):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value), encoding="utf-8")

    def stop_after_iteration(self, _seconds):
        self.write("continuation_policy.json", {"enabled": False})

    def test_graceful_dead_worker_resumes_once_without_reset_or_new_deadline(self):
        with patch.object(observer.os, "kill", side_effect=ProcessLookupError), \
             patch.object(observer.subprocess, "run") as run, \
             patch.object(observer.time, "sleep", side_effect=self.stop_after_iteration):
            observer.monitor(self.root)
        run.assert_called_once()
        command = run.call_args.args[0]
        self.assertIn("--resume", command)
        self.assertNotIn("--deadline", command)
        self.assertNotIn("Reset", command)
        event = json.loads((self.root / "logs/checkpoint_continuations.jsonl").read_text())
        self.assertFalse(event["website_reset"])
        self.assertEqual(event["method"], "reasoningbank")

    def test_unknown_error_with_old_deadline_marker_is_not_retried(self):
        self.log.write_text("A different extraction or browser error", encoding="utf-8")
        with patch.object(observer.os, "kill", side_effect=ProcessLookupError), \
             patch.object(observer.subprocess, "run") as run, \
             patch.object(observer.time, "sleep", side_effect=self.stop_after_iteration):
            observer.monitor(self.root)
        run.assert_not_called()

    def test_live_worker_is_not_duplicated(self):
        with patch.object(observer.os, "kill", return_value=None), \
             patch.object(observer.subprocess, "run") as run, \
             patch.object(observer.time, "sleep", side_effect=self.stop_after_iteration):
            observer.monitor(self.root)
        run.assert_not_called()

    def test_adaptive_eligibility_requires_both_complete_182_task_metrics(self):
        self.write("results/full/reasoningbank/metrics.json", {"complete": True, "completed": 182})
        with patch.object(observer.subprocess, "run") as run:
            observer.monitor(self.root)
        run.assert_not_called()
        self.assertTrue(json.loads((self.root / "both_baselines_complete.json").read_text())["adaptive_eligible"])


if __name__ == "__main__":
    unittest.main()
