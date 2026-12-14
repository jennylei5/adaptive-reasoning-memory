import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from evaluation_recovery import certify, verified, FILES, KIND
from summarize_results import summarize


class EvaluationRecoveryTests(unittest.TestCase):
    def setUp(self):
        cache = Path(__file__).resolve().parents[2] / ".cache/tests"
        cache.mkdir(parents=True, exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=cache)
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.task = self.root / "webarena.547"
        self.task.mkdir()
        summary = {"n_steps": 15, "cum_reward": 0,
            "err_msg": "Page.goto: Timeout 10000ms exceeded.",
            "stack_trace": "post_step\nHTMLContentEvaluator.__call__"}
        (self.task / "summary_info.json").write_text(json.dumps(summary))
        for name in FILES - {"summary_info.json"}:
            (self.task / name).write_text("original evidence")
        self.path = self.task / "evaluation_recovery/20261204T141900Z.json"
        self.path.parent.mkdir()
        self.record = {"task_id": 547, "n_steps": 15, "kind": KIND, "state": "evaluated",
            "reward": 1, "terminated": True, "actor_replayed": False, "website_reset": False,
            "agent_calls": 0, "task_actions_added": 0, "navigation_timeout_ms": 10000,
            "sha256": {name: hashlib.sha256((self.task / name).read_bytes()).hexdigest() for name in FILES}}
        self.write()

    def write(self):
        self.path.write_text(json.dumps(self.record))

    def test_terminal_original_grading_counts_and_preserves_raw(self):
        raw = (self.task / "summary_info.json").read_bytes()
        self.assertTrue(certify(self.task, self.path))
        self.assertEqual(verified(self.task)["reward"], 1)
        self.assertEqual((self.task / "summary_info.json").read_bytes(), raw)
        (self.root / "manifest.json").write_text('{"settings":{"task_ids":[547]}}')
        (self.root / "webarena.547.stages.json").write_text('{"complete":true}')
        result = summarize(self.root)
        self.assertTrue(result["complete"])
        self.assertEqual(result["success_count"], 1)
        self.assertEqual(result["successful_average_steps"], 15)
        self.assertEqual(result["evaluation_recovery_task_ids"], [547])

    def test_nonterminal_failure_or_extra_actor_action_is_not_accepted(self):
        for key, value in (("reward", 0), ("terminated", False), ("actor_replayed", True),
                           ("task_actions_added", 1), ("navigation_timeout_ms", 60000)):
            original = self.record[key]
            self.record[key] = value
            self.write()
            self.assertFalse(certify(self.task, self.path))
            self.record[key] = original

    def test_unknown_error_or_changed_raw_invalidates_recovery(self):
        self.assertTrue(certify(self.task, self.path))
        (self.task / "step_15.pkl.gz").write_text("changed evidence")
        self.assertIsNone(verified(self.task))

    def test_record_mutation_and_path_escape_are_rejected(self):
        self.assertTrue(certify(self.task, self.path))
        self.record["reward"] = 0
        self.write()
        self.assertIsNone(verified(self.task))
        marker = self.task / "evaluation_recovery.json"
        marker.write_text(json.dumps({"kind": KIND, "record": "../outside.json"}))
        self.assertIsNone(verified(self.task))

    def test_second_inspected_case_keeps_its_own_eleven_steps(self):
        task = self.root / "webarena.548"
        task.mkdir()
        summary = {"n_steps": 11, "cum_reward": 0, "err_msg": "Page.goto: Timeout 10000ms exceeded.",
                   "stack_trace": "post_step HTMLContentEvaluator.__call__"}
        (task / "summary_info.json").write_text(json.dumps(summary))
        for name in ("step_10.pkl.gz", "step_11.pkl.gz", "trajectory_complete.json"):
            (task / name).write_text("original")
        record = dict(self.record, task_id=548, n_steps=11)
        record["sha256"] = {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in task.iterdir()}
        path = task / "evaluation_recovery/20261204T143000Z.json"
        path.parent.mkdir()
        path.write_text(json.dumps(record))
        self.assertTrue(certify(task, path))
        self.assertEqual(verified(task)["n_steps"], 11)


if __name__ == "__main__":
    unittest.main()
