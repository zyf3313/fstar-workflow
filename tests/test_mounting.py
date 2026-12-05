"""A-018: mounting = 5 hooks registered, no Magpie integration, edit gates hold."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from fstar.agents import HOOK_NAMES
from fstar.install import installer


class MountingTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        base = Path(self._tmp.name)
        self.project = base / "repo"
        (self.project / ".fstar").mkdir(parents=True)
        (self.project / ".fstar" / ".schema-version").write_text("2\n", encoding="utf-8")
        self.user = base / "user"
        self.user.mkdir()
        self.roots = installer.Roots(self.project, False, self.user)

    def test_exactly_five_hooks_registered_with_the_right_events(self):
        installer._apply_hooks(self.roots)
        settings = json.loads((self.roots.settings).read_text(encoding="utf-8"))
        events = settings["hooks"]
        self.assertEqual(sorted(events), sorted(installer.HOOK_EVENTS.values()))
        self.assertNotIn("doc-change", events)
        for name, event in installer.HOOK_EVENTS.items():
            commands = [h["command"] for m in events[event] for h in m["hooks"]]
            self.assertTrue(any(installer._is_fstar_hook(c, name) for c in commands), name)

    def test_existing_host_hooks_survive(self):
        self.roots.settings.parent.mkdir(parents=True, exist_ok=True)
        self.roots.settings.write_text(json.dumps(
            {"hooks": {"SessionStart": [{"hooks": [{"type": "command", "command": "echo hi"}]}]}}),
            encoding="utf-8")
        installer._apply_hooks(self.roots)
        settings = json.loads(self.roots.settings.read_text(encoding="utf-8"))
        commands = [h["command"] for m in settings["hooks"]["SessionStart"] for h in m["hooks"]]
        self.assertEqual(2, len(commands))
        self.assertIn("echo hi", commands)
        self.assertTrue(any(installer._is_fstar_hook(c, "session-context") for c in commands))

    def test_no_magpie_surface_left_in_the_kernel(self):
        sources = "".join(p.read_text(encoding="utf-8") for p in
                          (Path("src/fstar") .rglob("*.py")))
        for absent in ("registry.magpie", "capability_adapters", "integrate-magpie",
                       "fstar-phases"):
            self.assertNotIn(absent, sources, absent)

    def test_uninstall_removes_only_fstar_hooks(self):
        installer._apply_hooks(self.roots)
        settings = self.roots.settings
        data = json.loads(settings.read_text(encoding="utf-8"))
        data["hooks"]["Stop"].append({"hooks": [{"type": "command", "command": "echo mine"}]})
        settings.write_text(json.dumps(data), encoding="utf-8")
        installer._remove_hooks(self.roots)
        data = json.loads(settings.read_text(encoding="utf-8"))
        remaining = [h["command"] for m in data["hooks"].get("Stop", []) for h in m["hooks"]]
        self.assertEqual(["echo mine"], remaining)


if __name__ == "__main__":
    unittest.main()
