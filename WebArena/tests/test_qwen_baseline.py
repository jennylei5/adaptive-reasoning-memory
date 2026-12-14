"""Offline regression checks for protocol-critical Qwen baseline behavior."""
import json
import os
from pathlib import Path
import sys
import tempfile
import subprocess
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
import qwen_backend as backend
import memory_management as memory
from memory_format import parse_memory_items
from summarize_results import summarize
import pipeline_memory as pipeline
from trajectory_response import extract_response
from trajectory_storage import finalize_trajectory


class ChatTests(unittest.TestCase):
    def response(self, content="OK", reason="stop"):
        return NS(choices=[NS(message=NS(content=content, reasoning_content="internal"),
                              finish_reason=reason)])

    def test_chat_preserves_settings_and_uses_final_content(self):
        client = Mock()
        client.chat.completions.create.return_value = self.response()
        with patch.object(backend, "get_client", return_value=client), \
                patch.dict(os.environ, {"QWEN_ENABLE_THINKING": "true"}, clear=True):
            content, _ = backend.chat([{"role": "user", "content": "x"}],
                                      temperature=0.7, max_tokens=65536)
        self.assertEqual(content, "OK")
        arguments = client.chat.completions.create.call_args.kwargs
        self.assertEqual(arguments["temperature"], 0.7)
        self.assertEqual(arguments["max_tokens"], 65536)
        self.assertTrue(arguments["extra_body"]["enable_thinking"])

    def test_truncated_or_reasoning_only_response_is_not_a_result(self):
        for response in (self.response(reason="length"), self.response(content=None)):
            client = Mock()
            client.chat.completions.create.return_value = response
            with patch.object(backend, "get_client", return_value=client), \
                    patch.dict(os.environ, {}, clear=True), self.assertRaises(RuntimeError):
                backend.chat([{"role": "user", "content": "x"}])

    def test_embedding_preserves_input_order_and_checks_dimension(self):
        client = Mock()
        client.embeddings.create.return_value = NS(data=[
            NS(index=1, embedding=[0., 1.]), NS(index=0, embedding=[1., 0.])])
        with patch.object(backend, "get_client", return_value=client), \
                patch.dict(os.environ, {"QWEN_EMBEDDING_DIMENSIONS": "2"}, clear=True):
            self.assertEqual(backend.embed(["a", "b"]), [[1., 0.], [0., 1.]])
            client.embeddings.create.return_value.data[0].embedding = [1.]
            with self.assertRaises(RuntimeError):
                backend.embed(["a", "b"])


class MemoryTests(unittest.TestCase):
    def setUp(self):
        cache = HERE.parent / ".cache/tests"
        cache.mkdir(parents=True, exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=cache)
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "embeddings.jsonl"
        environment = patch.dict(os.environ, {"QWEN_EMBEDDING_DIMENSIONS": "2"}, clear=True)
        environment.start()
        self.addCleanup(environment.stop)

    def write_rows(self, rows):
        self.path.write_text("".join(json.dumps({"id": str(tid), "text": "query",
                            "model": "qwen3.7-text-embedding", "embedding": vector}) + "\n"
                            for tid, vector in rows), encoding="utf-8")

    def test_top_one_experience_excludes_current_and_uncommitted_memories(self):
        self.write_rows([(1, [1., 0.]), (2, [0.8, 0.2]), (3, [0., 1.])])
        before = self.path.read_bytes()
        bank = [{"task_id": "1", "memory_items": ["a", "b", "c"]},
                {"task_id": "3", "memory_items": ["d"]}]
        import torch
        with patch.object(memory, "embed_query_with_qwen", return_value=torch.tensor([[1., 0.]])):
            result = memory.select_memory(1, bank, "query", task_id="1", cache_path=self.path)
        self.assertEqual(result, [bank[1]])
        self.assertEqual(self.path.read_bytes(), before)

    def test_empty_bank_makes_no_embedding_request(self):
        with patch.object(memory, "embed_query_with_qwen") as embed:
            self.assertEqual(memory.select_memory(1, [], "query", cache_path=self.path), [])
        embed.assert_not_called()

    def test_cache_commit_is_idempotent_and_refuses_mixed_models(self):
        import torch
        with patch.object(memory, "embed_query_with_qwen", return_value=torch.tensor([[1., 0.]])) as embed:
            memory.cache_task_query("query", "1", self.path)
            memory.cache_task_query("query", "1", self.path)
            self.assertEqual(embed.call_count, 1)
        with patch.dict(os.environ, {"QWEN_EMBEDDING_MODEL": "different-model"}):
            with self.assertRaises(ValueError):
                memory.select_memory(1, [{"task_id": "1"}], "query", cache_path=self.path)

    def test_extraction_keeps_all_three_complete_items(self):
        items = [f"# Memory Item {i}\n## Title T{i}\n## Description When\n## Content Steps" for i in range(1, 4)]
        self.assertEqual(parse_memory_items("\n\n".join(items)), items)
        with self.assertRaises(ValueError):
            parse_memory_items("\n\n".join(items + [items[0]]))
        with self.assertRaises(ValueError):
            parse_memory_items("# Memory Item 1\n## Title Missing fields")

    def test_unlabelled_title_is_normalized_without_rewriting_strategy(self):
        raw = '# Memory Item 1\n## Review filters\n## Description When searching\n## Content Keep the requested date range.'
        self.assertEqual(parse_memory_items(raw), [raw.replace('## Review filters', '## Title Review filters')])
        with self.assertRaises(ValueError):
            parse_memory_items('# Memory Item 1\n## Description When searching\n## Content Steps')
        with self.assertRaises(ValueError):
            parse_memory_items('# Memory Item 1\n## First heading\n## Second heading\n## Description When searching\n## Content Steps')

    def test_field_label_case_does_not_change_body_case(self):
        raw = '# Memory Item 1\n## title Date ranges\n## DESCRIPTION Query Q1\n## content Keep Q1, q1 and MM/DD/YYYY unchanged.'
        expected = raw.replace('## title', '## Title').replace('## DESCRIPTION', '## Description').replace('## content', '## Content')
        self.assertEqual(parse_memory_items(raw), [expected])

    def test_unlabelled_content_requires_unambiguous_three_inline_fields(self):
        raw = '# Memory Item 1\n## Submit stalled filters\n## Description When a filter stalls\n## Clear and retype the value, then press Enter.'
        expected = raw.replace('## Submit', '## Title Submit').replace('## Clear', '## Content Clear')
        self.assertEqual(parse_memory_items(raw), [expected])
        for ambiguous in (
            '# Memory Item 1\n## Title T\n## Description D',
            raw + '\n## Another unlabelled section',
            raw.replace('## Description When a filter stalls', '## Description'),
            raw.replace('## Description When a filter stalls', '## Description D\nExtra description paragraph'),
        ):
            with self.assertRaises(ValueError):
                parse_memory_items(ambiguous)

    def test_metrics_use_benchmark_reward_and_mark_partial_runs(self):
        root = Path(self.temp.name)
        (root / "manifest.json").write_text(json.dumps({"settings": {"task_ids": [0, 1, 2]}}))
        for tid, reward, steps in ((0, 1, 5), (1, 0, 30)):
            task = root / f"webarena.{tid}"
            task.mkdir()
            (task / "summary_info.json").write_text(json.dumps(
                {"cum_reward": reward, "n_steps": steps, "err_msg": None}))
            (task / "qwen3.7-flash_autoeval.json").write_text('[{"rm": true}]')
            (root / f"webarena.{tid}.stages.json").write_text('{"complete": true}')
        metrics = summarize(root)
        self.assertFalse(metrics["complete"])
        self.assertEqual(metrics["missing_task_ids"], [2])
        self.assertEqual(metrics["success_rate_percent"], 50)
        self.assertEqual(metrics["successful_average_steps"], 5)
        self.assertEqual(metrics["failed_average_steps"], 30)

    def test_no_memory_pipeline_never_judges_or_extracts(self):
        root = Path(self.temp.name) / "no-memory-run"

        def inference(arguments, environment):
            result = root / "webarena.0"
            result.mkdir()
            (result / "summary_info.json").write_text('{"err_msg": null, "cum_reward": 0, "n_steps": 30}')

        argv = ["pipeline_memory.py", "--website", "shopping_admin", "--memory_mode", "no_memory",
                "--output_dir", str(root)]
        with patch.object(sys, "argv", argv), \
                patch.object(pipeline, "selected_tasks", return_value=[{"task_id": 0}]), \
                patch.object(pipeline.metadata, "version", return_value="test-version"), \
                patch.object(pipeline, "run_stage", side_effect=inference) as run:
            pipeline.main()
        self.assertEqual(run.call_count, 1)
        self.assertEqual(run.call_args.args[0][0], "run.py")
        self.assertNotIn("--memory_path", run.call_args.args[0])
        state = json.loads((root / "webarena.0.stages.json").read_text())
        self.assertTrue(state["complete"])
        self.assertNotIn("memory", state)

    def test_inference_error_stops_before_memory_is_written(self):
        root = Path(self.temp.name) / "failed-run"
        argv = ["pipeline_memory.py", "--website", "shopping_admin", "--memory_mode", "reasoningbank",
                "--output_dir", str(root)]
        with patch.object(sys, "argv", argv), \
                patch.object(pipeline, "selected_tasks", return_value=[{"task_id": 0}]), \
                patch.object(pipeline.metadata, "version", return_value="test-version"), \
                patch.object(pipeline, "run_stage", side_effect=subprocess.CalledProcessError(1, "run.py")) as run:
            with self.assertRaises(subprocess.CalledProcessError):
                pipeline.main()
        self.assertEqual(run.call_count, 1)
        self.assertFalse((root / "webarena.0.stages.json").exists())
        self.assertFalse((root / "memory/shopping_admin.jsonl").exists())

    def test_independent_config_directories_keep_website_urls_separate(self):
        root = Path(self.temp.name)
        for port in (18020, 18021):
            config = root / str(port)
            config.mkdir()
            (config / "0.json").write_text(json.dumps({"task_id": 0, "sites": ["shopping_admin"],
                "intent": "Same task", "start_url": f"http://localhost:{port}/admin"}))
            with patch.dict(os.environ, {"RB_CONFIG_DIR": str(config)}):
                task = pipeline.selected_tasks("shopping_admin")[0]
                self.assertEqual(task["start_url"], f"http://localhost:{port}/admin")

    def test_overnight_deadline_prevents_starting_a_new_task(self):
        root = Path(self.temp.name) / "deadline-run"
        argv = ["pipeline_memory.py", "--website", "shopping_admin", "--memory_mode", "no_memory",
                "--output_dir", str(root)]
        with patch.object(sys, "argv", argv), \
                patch.dict(os.environ, {"RB_DEADLINE_UTC": "2000-01-01T00:00:00+00:00"}), \
                patch.object(pipeline, "selected_tasks", return_value=[{"task_id": 0}]), \
                patch.object(pipeline.metadata, "version", return_value="test-version"), \
                patch.object(pipeline, "run_stage") as run:
            with self.assertRaises(SystemExit):
                pipeline.main()
        run.assert_not_called()
        self.assertTrue((root / "deadline_reached.json").exists())

    def test_final_response_keeps_parentheses_and_decodes_keywords(self):
        self.assertEqual(extract_response('send_msg_to_user(text="Result (2022): done")'), "Result (2022): done")
        self.assertEqual(extract_response('click("1")\nsend_msg_to_user("a\\nb")'), "a\nb")

    def test_completed_episode_survives_ntfs_rename_denial(self):
        root = Path(self.temp.name)
        source, target = root / "temporary-episode", root / "webarena.0"
        source.mkdir()
        (source / "summary_info.json").write_text('{"n_steps": 1}')
        (source / "step_0.pkl.gz").write_bytes(b"preserve-exact-bytes")
        with patch.object(Path, "rename", side_effect=PermissionError), patch("trajectory_storage.time.sleep"):
            finalize_trajectory(source, target)
        self.assertTrue(source.exists())
        self.assertEqual((target / "step_0.pkl.gz").read_bytes(), b"preserve-exact-bytes")
        self.assertTrue((target / "trajectory_complete.json").exists())


if __name__ == "__main__":
    unittest.main()
