"""Capture must preserve response bytes, parameters and response object identity."""
import importlib.util
from pathlib import Path
import tempfile
import unittest

HERE = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("memory_capture", HERE / "setup/captured_clients.py")
capture = importlib.util.module_from_spec(spec)
spec.loader.exec_module(capture)


class CaptureTests(unittest.TestCase):
    def test_raw_capture_preserves_response_and_call_parameters(self):
        cache = HERE.parent / ".cache/tests"
        cache.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=cache) as directory:
            assert Path(directory).resolve().is_relative_to(cache.resolve())
            result = ('# Memory Item 1\n**Title:** unchanged\n中文 (text)', object())
            calls = []

            class Client:
                def __init__(self, model_name=None):
                    self.model_name = model_name

                def one_step_chat(self, *args, **kwargs):
                    calls.append((args, kwargs))
                    return result

            registry = {"model": Client}
            capture.install_memory_capture(registry, "model", directory)
            actual = registry["model"](model_name="model").one_step_chat("trajectory", system_msg="prompt", temperature=1.0)
            self.assertIs(actual, result)
            self.assertEqual(calls, [(("trajectory",), {"system_msg": "prompt", "temperature": 1.0})])
            files = list(Path(directory).glob("*.md"))
            self.assertEqual(len(files), 1)
            self.assertEqual(files[0].read_text(encoding="utf-8"), result[0])
