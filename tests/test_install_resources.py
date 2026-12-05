"""A real install copies the 6 skill directories and 3 role cards (dev.6 regression).

Earlier tests only exercised the remove branch, which returns before any copy,
so `fstar install` failing on the first skill directory went unnoticed.
"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from fstar.install import installer
from fstar.skills.registry import ROLES, SKILLS


class InstallResourcesTests(unittest.TestCase):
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

    def test_install_copies_skill_directories_and_role_cards(self):
        result = installer.install(self.roots, hosts=["claude"])
        self.assertTrue(result["installed"])
        for name in SKILLS:
            self.assertTrue((self.roots.skills / ("fstar-%s" % name) / "SKILL.md").is_file(), name)
        for name in ROLES:
            self.assertTrue((self.roots.agents / ("fstar-%s.md" % name)).is_file(), name)
        settings = json.loads(self.roots.settings.read_text(encoding="utf-8"))
        self.assertEqual(sorted(installer.HOOK_EVENTS.values()), sorted(settings["hooks"]))
        self.assertTrue((self.user / "manual" / "commands.md").is_file())

    def test_second_install_keeps_everything_and_reports_kept(self):
        installer.install(self.roots, hosts=["claude"])
        plan = installer._plan_resources(self.roots)
        self.assertEqual([], plan["created"])
        self.assertEqual([], plan["modified"])
        self.assertEqual(len(SKILLS) + len(ROLES), len(plan["kept"]))
        installer.install(self.roots, hosts=["claude"])  # must not raise

    def test_user_edited_skill_is_not_overwritten(self):
        installer.install(self.roots, hosts=["claude"])
        skill = self.roots.skills / "fstar-clarify" / "SKILL.md"
        skill.write_text("my own edits\n", encoding="utf-8")
        plan = installer._plan_resources(self.roots)
        self.assertIn("skills/fstar-clarify", plan["modified"])
        installer.install(self.roots, hosts=["claude"])
        self.assertEqual("my own edits\n", skill.read_text(encoding="utf-8"))

    def test_uninstall_removes_unmodified_skill_directories(self):
        installer.install(self.roots, hosts=["claude"])
        result = installer.uninstall(self.roots)
        self.assertTrue(result["uninstalled"])
        for name in SKILLS:
            self.assertFalse((self.roots.skills / ("fstar-%s" % name)).exists(), name)


if __name__ == "__main__":
    unittest.main()
