"""A resume must preserve the original website and avoid rerunning inference."""
import argparse
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("rb_overnight", HERE / "setup/overnight.py")
overnight = importlib.util.module_from_spec(spec)
spec.loader.exec_module(overnight)


class ResumeTests(unittest.TestCase):
    def setUp(self):
        directory = HERE.parent / ".cache/tests"
        directory.mkdir(parents=True, exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=directory)
        self.root = Path(self.temp.name).resolve()
        assert self.root.is_relative_to(directory.resolve())
        self.addCleanup(self.temp.cleanup)
        output = self.root / "results/full/reasoningbank"
        output.mkdir(parents=True)
        (output / "manifest.json").write_text("{}")
        environments = self.root / "environments"
        environments.mkdir()
        (environments / "full-reasoningbank.json").write_text(json.dumps(
            {"container_id": "c-original", "image_id": "i-original"}))
        self.args = argparse.Namespace(method="reasoningbank", stage="full", deadline=None, resume=True)
        self.env = {"DASHSCOPE_API_KEY": "offline-test-value", "QWEN_LLM_MODEL": "qwen3.7-flash"}

    def test_rejects_changed_website_before_any_reset_or_api_call(self):
        with patch.object(overnight, "frozen_source", return_value=HERE), \
             patch.object(overnight, "key_environment", return_value=self.env), \
             patch.object(overnight.subprocess, "check_output", return_value="c-reset i-original true"), \
             patch.object(overnight, "checked") as checked:
            with self.assertRaisesRegex(RuntimeError, "Website container changed"):
                overnight.worker(self.args, self.root)
        checked.assert_not_called()

    def test_resume_keeps_website_and_passes_checkpoint_flag(self):
        with patch.object(overnight, "frozen_source", return_value=HERE), \
             patch.object(overnight, "key_environment", return_value=self.env), \
             patch.object(overnight.subprocess, "check_output", return_value="c-original i-original true"), \
             patch.object(overnight, "checked") as checked:
            overnight.worker(self.args, self.root)
        commands = [call.args[0] for call in checked.call_args_list]
        self.assertFalse(any(command[0] in {"powershell.exe", "docker"} for command in commands))
        pipeline = [command for command in commands if any(str(arg).endswith(("pipeline_memory.py", "capture_pipeline.py")) for arg in command)]
        self.assertEqual(len(pipeline), 1)
        self.assertIn("--resume", pipeline[0])


if __name__ == "__main__":
    unittest.main()
