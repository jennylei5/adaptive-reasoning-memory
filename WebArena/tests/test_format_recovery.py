import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import patch

PROJECT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("format_recovery", PROJECT / "WebArena/setup/recover_formats.py")
recovery = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(recovery)


class FormatRecoveryTests(unittest.TestCase):
    def setUp(self):
        cache = PROJECT / ".cache/tests"
        cache.mkdir(parents=True, exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=cache)
        self.root = Path(self.temp.name).resolve()
        assert self.root.is_relative_to(PROJECT)
        self.addCleanup(self.temp.cleanup)
        self.output = self.root / "results/full/reasoningbank"
        self.source = self.root / "source/baseline/WebArena"
        self.error = f'File "{self.source}/memory_format.py"\nValueError: Memory item is missing Content.\n'
        self.write("results/full/reasoningbank/manifest.json", {"created_utc": "test-run", "settings": {"task_ids": [1]}})
        self.write("results/full/reasoningbank/webarena.1.stages.json", {"inference": True, "self_judge": True})
        raw = self.output / "webarena.1/memory_extractions/raw.md"
        raw.parent.mkdir(parents=True)
        raw.write_text("Saved original response", encoding="utf-8")
        logfile = self.root / "logs/full-reasoningbank-test.log"
        logfile.parent.mkdir()
        logfile.write_text(self.error, encoding="utf-8")
        self.status = {"state": "error", "pid": 99999}
        self.history = {}

    def write(self, name, value):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value), encoding="utf-8")

    def test_replay_then_original_sampling_commits_and_resumes_without_reset(self):
        def run(command, **kwargs):
            if "launch-worker" in command:
                return SimpleNamespace(returncode=0, stdout='{"pid": 42}', stderr="")
            if "--replay" in command:
                return SimpleNamespace(returncode=1, stdout="", stderr=self.error)
            memory = self.output / "memory"
            memory.mkdir()
            (memory / "shopping_admin.jsonl").write_text('{"task_id":"1"}\n')
            (memory / "shopping_admin_embeddings.jsonl").write_text('{"id":"1"}\n')
            return SimpleNamespace(returncode=0, stdout="committed", stderr="")

        with patch.object(recovery, "exited", return_value=True), \
             patch.object(recovery.subprocess, "run", side_effect=run) as subprocess:
            self.assertTrue(recovery.recover_once(self.root, self.status, self.history))
            self.assertFalse(recovery.recover_once(self.root, self.status, self.history))
        self.assertEqual(subprocess.call_count, 3)
        commands = [call.args[0] for call in subprocess.call_args_list]
        self.assertIn("--replay", commands[0])
        self.assertNotIn("--replay", commands[1])
        self.assertIn("--resume", commands[2])
        self.assertTrue(all("Reset" not in command for command in commands))
        self.assertEqual(self.history["test-run:1"]["state"], "resumed")
        self.assertEqual(self.history["test-run:1"]["new_sampling_attempts"], 1)

    def test_unknown_helper_error_never_causes_new_sampling_or_resume(self):
        result = SimpleNamespace(returncode=1, stdout="", stderr="APIConnectionError: unavailable")
        with patch.object(recovery, "exited", return_value=True), \
             patch.object(recovery.subprocess, "run", return_value=result) as subprocess:
            recovery.recover_once(self.root, self.status, self.history)
        subprocess.assert_called_once()
        self.assertIn("--replay", subprocess.call_args.args[0])
        self.assertEqual(self.history["test-run:1"]["state"], "needs_agent_repair")

    def test_format_resampling_has_persistent_two_sample_bound(self):
        result = SimpleNamespace(returncode=1, stdout="", stderr=self.error)
        with patch.object(recovery, "exited", return_value=True), \
             patch.object(recovery.subprocess, "run", return_value=result) as subprocess:
            recovery.recover_once(self.root, self.status, self.history)
            loaded = recovery.read(self.root / "logs/format_recovery_history.json")
            self.assertFalse(recovery.recover_once(self.root, self.status, loaded))
        self.assertEqual(subprocess.call_count, 3)  # One replay and at most two new samples.
        self.assertEqual(loaded["test-run:1"]["new_sampling_attempts"], 2)


if __name__ == "__main__":
    unittest.main()
