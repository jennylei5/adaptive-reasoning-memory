import importlib.util
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock
from playwright.sync_api import TimeoutError as PlaywrightTimeout

SPEC = importlib.util.spec_from_file_location("html_retry_adapter",
    Path(__file__).resolve().parents[1] / "setup/html_evaluation_retry.py")
adapter = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(adapter)


class HtmlRetryTests(unittest.TestCase):
    def setUp(self):
        cache = Path(__file__).resolve().parents[2] / ".cache/tests"
        cache.mkdir(parents=True, exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=cache)
        self.addCleanup(self.temp.cleanup)
        self.config = Path(self.temp.name) / "task.json"
        self.data = {"eval": {"program_html": [{"url": "http://localhost:18021/admin/product/1",
            "locator": "document.body.textContent", "required_contents": {"must_include": ["x"]}}]}}
        self.config.write_text(json.dumps(self.data))
        self.context = SimpleNamespace(pages=[])
        self.page = SimpleNamespace(url="http://localhost:18021/admin", context=self.context)
        self.context.pages.append(self.page)
        self.sleep, self.log = Mock(), Mock()

    def install(self, effect):
        call = Mock(side_effect=effect)
        class Evaluator:
            def __call__(instance, *args):
                return call(*args)
        module = SimpleNamespace(HTMLContentEvaluator=Evaluator)
        adapter.install_html_retry(module, sleep=self.sleep, logger=self.log)
        return Evaluator(), call

    def test_same_inputs_retry_preserves_actor_and_only_closes_orphan(self):
        orphan = SimpleNamespace(close=Mock())
        def effect(*args):
            if len(call.mock_calls) == 1:
                self.context.pages.append(orphan)
                raise PlaywrightTimeout("Page.goto: Timeout 10000ms exceeded.")
            return 1.0
        evaluator, call = self.install(effect)
        trajectory = [{}, {"answer": "whatever"}]
        self.assertEqual(evaluator(trajectory, self.config, self.page), 1)
        self.assertEqual(call.call_args_list[0], call.call_args_list[1])
        self.assertIs(call.call_args_list[1].args[2], self.page)
        orphan.close.assert_called_once()
        self.sleep.assert_called_once_with(15)
        self.assertEqual(self.log.call_args.args[0]["state"], "recovered")

    def test_nonterminal_score_is_returned_unchanged(self):
        evaluator, _ = self.install([PlaywrightTimeout("Page.goto: Timeout 10000ms exceeded."), 0])
        self.assertEqual(evaluator([], self.config, self.page), 0)

    def test_two_load_failures_stop_without_extra_attempts(self):
        evaluator, call = self.install(PlaywrightTimeout("Page.goto: Timeout 10000ms exceeded."))
        with self.assertRaises(PlaywrightTimeout):
            evaluator([], self.config, self.page)
        self.assertEqual(call.call_count, 2)
        self.sleep.assert_called_once_with(15)
        self.assertEqual(self.log.call_args.args[0]["state"], "exhausted")

    def test_other_timeouts_and_unapproved_targets_are_not_retried(self):
        for error in (PlaywrightTimeout("Locator.click: Timeout 10000ms exceeded."), RuntimeError("unknown")):
            evaluator, call = self.install(error)
            with self.assertRaises(type(error)):
                evaluator([], self.config, self.page)
            self.assertEqual(call.call_count, 1)
        self.data["eval"]["program_html"][0]["prep_actions"] = ["click()"]
        self.config.write_text(json.dumps(self.data))
        evaluator, call = self.install(PlaywrightTimeout("Page.goto: Timeout 10000ms exceeded."))
        with self.assertRaises(PlaywrightTimeout):
            evaluator([], self.config, self.page)
        self.assertEqual(call.call_count, 1)
