import importlib.util
from pathlib import Path
import unittest
from unittest.mock import patch

from agents.legacy import dynamic_prompting as prompts

SPEC = importlib.util.spec_from_file_location("lazy_diff_adapter",
    Path(__file__).resolve().parents[1] / "setup/lazy_diff.py")
adapter = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(adapter)


class LazyDiffTests(unittest.TestCase):
    def setUp(self):
        self.original = prompts.Diff
        adapter.install_lazy_diff(prompts)
        self.lazy = prompts.Diff
        self.addCleanup(setattr, prompts, "Diff", self.original)

    def test_visible_output_and_every_shrunk_output_match_exactly(self):
        for previous, new in (("", "new"), ("same", "same"),
                              ("line A\nold B\nend", "line A\nnew B\nadded\nend")):
            old = self.original(previous, new, prefix="prefix", max_line_diff=4)
            lazy = self.lazy(previous, new, prefix="prefix", max_line_diff=4)
            for _ in range(5):
                self.assertEqual(old.prompt.encode(), lazy.prompt.encode())
                old.shrink()
                lazy.shrink()

    def test_hidden_large_input_never_runs_diff_even_when_shrunk(self):
        with patch.object(prompts, "diff", side_effect=AssertionError("Invisible diff must not run")):
            lazy = self.lazy("old repeated row\n" * 10000, "new repeated row\n" * 10000,
                             visible=lambda: False)
            for _ in range(20):
                self.assertEqual(lazy.prompt, "")
                lazy.shrink()

    def test_dynamic_visibility_still_produces_original_output_and_caches_once(self):
        flag = [False]
        old = self.original("a\nb", "a\nc", visible=lambda: flag[0])
        with patch.object(prompts, "diff", wraps=prompts.diff) as diff:
            lazy = self.lazy("a\nb", "a\nc", visible=lambda: flag[0])
            self.assertEqual(lazy.prompt, old.prompt)
            diff.assert_not_called()
            flag[0] = True
            self.assertEqual(lazy.prompt, old.prompt)
            lazy.shrink()
            old.shrink()
            self.assertEqual(lazy.prompt, old.prompt)
            diff.assert_called_once()
            flag[0] = False
            self.assertEqual(lazy.prompt, old.prompt)

    def test_complete_history_text_matches_with_both_visible_and_hidden_diffs(self):
        observations = [{"pruned_html": f"<p>{word}</p>", "axtree_txt": f"button {word}",
                         "last_action_error": ""} for word in ("old", "new", "last")]
        for visible in (False, True):
            flags = prompts.Flags(use_diff=visible, use_html=True, use_ax_tree=True)
            prompts.Diff = self.original
            old = prompts.History(observations, ["click('1')", "click('2')"], [None, None],
                                  ["thought 1", "thought 2"], flags)
            prompts.Diff = self.lazy
            lazy = prompts.History(observations, ["click('1')", "click('2')"], [None, None],
                                   ["thought 1", "thought 2"], flags)
            for _ in range(20):
                self.assertEqual(old.prompt.encode(), lazy.prompt.encode())
                old.shrink()
                lazy.shrink()


if __name__ == "__main__":
    unittest.main()
