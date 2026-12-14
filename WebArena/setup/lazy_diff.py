"""Defer legacy webpage diff work until that diff is actually displayed.

The rendered text is byte-identical to the legacy Diff, including visibility
changes and shrinking. Hidden diff contents are never passed to the model.
"""


def install_lazy_diff(module):
    original = module.Diff
    if getattr(original, "_reasoningbank_lazy_diff", False):
        return

    class LazyDiff(original):
        _reasoningbank_lazy_diff = True

        def __init__(self, previous, new, prefix="", max_line_diff=20,
                     shrink_speed=2, visible=True):
            module.Shrinkable.__init__(self, visible=visible)
            self.max_line_diff = max_line_diff
            self.shrink_speed = shrink_speed
            self.prefix = prefix
            self._diff_inputs = (previous, new)
            self._diff_result = None

        def _ensure_diff(self):
            if self._diff_result is None:
                self._diff_result = module.diff(*self._diff_inputs)
                self._diff_inputs = None
            return self._diff_result

        @property
        def header(self):
            return self._ensure_diff()[0]

        @property
        def diff_lines(self):
            return self._ensure_diff()[1]

        @property
        def prompt(self):
            return self._prompt if self.is_visible else ""

    module.Diff = LazyDiff
