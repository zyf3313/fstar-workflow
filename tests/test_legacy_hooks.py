"""Upgrading from 0.14: old hook registrations are removed and stay harmless."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from fstar.agents.hooks import main as hook_main
from fstar.install import installer

OLD = "/opt/npm/lib/node_modules/fstar-workflow/bin/fstar-hook.cjs"


def settings_014():
    return {"hooks": {
        "PreToolUse": [{"matcher": "Task|Agent", "hooks": [{"type": "command", "command": OLD + " worker-context"}]},
                       {"matcher": "*", "hooks": [{"type": "command", "command": "dcc hook pre-tool-use"}]}],
        "PostToolUse": [{"matcher": "Edit|Write", "hooks": [{"type": "command", "command": OLD + " doc-change"}]}],
        "SessionStart": [{"hooks": [{"type": "command", "command": OLD + " session-context"}]}]},
        "model": "opus"}


class LegacyHookTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.path = Path(self._tmp.name) / "settings.json"
        self.path.write_text(json.dumps(settings_014()), encoding="utf-8")

    def test_remove_keeps_foreign_hooks_and_other_keys(self):
        self.assertEqual(3, installer.legacy_hook_count(self.path))
        self.assertEqual(3, installer.remove_legacy_hooks(self.path))
        data = json.loads(self.path.read_text(encoding="utf-8"))
        commands = [h["command"] for ev in data["hooks"].values() for m in ev for h in m["hooks"]]
        self.assertEqual(["dcc hook pre-tool-use"], commands)
        self.assertEqual("opus", data["model"])
        self.assertEqual(0, installer.remove_legacy_hooks(self.path))

    def test_apply_hooks_replaces_014_registrations(self):
        roots = installer.Roots(None, False, Path(self._tmp.name) / "user")
        roots.settings = self.path
        installer._apply_hooks(roots)
        data = json.loads(self.path.read_text(encoding="utf-8"))
        commands = [h["command"] for ev in data["hooks"].values() for m in ev for h in m["hooks"]]
        self.assertFalse(any("fstar-hook.cjs" in c for c in commands))
        self.assertIn("dcc hook pre-tool-use", commands)
        for name in installer.HOOK_EVENTS:
            self.assertTrue(any(installer._is_fstar_hook(c, name) for c in commands), name)

    def test_old_hook_names_exit_zero(self):
        # exit 2 from PreToolUse would block every Task/Agent call
        self.assertEqual(0, hook_main(["worker-context"]))
        self.assertEqual(0, hook_main(["doc-change"]))
        self.assertEqual(2, hook_main(["nonsense"]))


if __name__ == "__main__":
    unittest.main()
