import gzip
import json
from pathlib import Path
import pickle
import sys
import tempfile
from types import SimpleNamespace
import unittest

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
from model_failures import certify, verified, MESSAGE
from summarize_results import summarize


class ModelFailureTests(unittest.TestCase):
    def setUp(self):
        cache = HERE.parent / ".cache/tests"
        cache.mkdir(parents=True, exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=cache)
        self.root = Path(self.temp.name).resolve()
        assert self.root.is_relative_to(HERE.parent.resolve())
        self.addCleanup(self.temp.cleanup)
        self.task = self.root / "webarena.114"
        self.task.mkdir()
        self.summary = {"err_msg": MESSAGE, "cum_reward": 0.0, "n_steps": 3,
            "stack_trace": "/source/agents/legacy/agent.py\n/source/agents/legacy/utils/llm_utils.py"}
        self.write_summary()
        (self.task / "trajectory_complete.json").write_text("{}")
        self.write_final()

    def write_summary(self):
        (self.task / "summary_info.json").write_text(json.dumps(self.summary), encoding="utf-8")

    def write_final(self, retries=6, action=None):
        with gzip.open(self.task / "step_3.pkl.gz", "wb") as stream:
            pickle.dump(SimpleNamespace(action=action, agent_info={"action": action, "err_msg": MESSAGE, "n_retry": retries}), stream)

    def test_zero_reward_model_exhaustion_preserves_raw_and_counts_as_failure(self):
        original = (self.task / "summary_info.json").read_bytes()
        self.assertTrue(certify(self.task))
        self.assertTrue(verified(self.task))
        self.assertEqual(original, (self.task / "summary_info.json").read_bytes())
        (self.root / "manifest.json").write_text('{"settings":{"task_ids":[114]}}')
        (self.root / "webarena.114.stages.json").write_text('{"complete":true}')
        result = summarize(self.root)
        self.assertTrue(result["complete"])
        self.assertEqual(result["failure_count"], 1)
        self.assertEqual(result["failed_average_steps"], 3)
        self.assertEqual(result["model_failure_task_ids"], [114])

    def test_transport_or_unsupported_positive_reward_is_never_certified(self):
        for error, reward in (("APIConnectionError", 0), (MESSAGE, 1)):
            self.summary.update(err_msg=error, cum_reward=reward)
            self.write_summary()
            self.assertFalse(certify(self.task))
        self.assertFalse((self.task / "model_failure.json").exists())

    def test_claimed_exhaustion_requires_final_agent_retry_evidence(self):
        self.write_final(retries=5)
        self.assertFalse(certify(self.task))
        self.write_final(retries=6, action="click('1')")
        self.assertFalse(certify(self.task))

    def test_changed_summary_or_evidence_invalidates_acceptance(self):
        self.assertTrue(certify(self.task))
        self.summary["n_steps"] = 4
        self.write_summary()
        self.assertFalse(verified(self.task))


if __name__ == "__main__":
    unittest.main()
