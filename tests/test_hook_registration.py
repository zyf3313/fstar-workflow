"""A-012: exactly the five designed hooks, no doc-change."""
from __future__ import annotations

import unittest

from fstar.agents import HOOK_NAMES


class HookRegistrationTests(unittest.TestCase):
    def test_exactly_five_designed_hooks(self):
        self.assertEqual(sorted(HOOK_NAMES),
                         sorted(["session-context", "prompt-context", "pre-tool",
                                 "worker-result", "turn-end"]))

    def test_doc_change_is_gone(self):
        self.assertNotIn("doc-change", HOOK_NAMES)

    def test_unknown_hook_refused(self):
        from fstar.agents.hooks import main
        self.assertEqual(2, main(["nope"]))


if __name__ == "__main__":
    unittest.main()
