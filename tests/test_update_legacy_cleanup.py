"""A-029: update removes only fstar-installed, unmodified 0.14 leftovers."""
from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from fstar.install import installer


class LegacyCleanupTests(unittest.TestCase):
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
        # a 0.14-era install: two untouched skills, one modified, one foreign
        for name in ("fstar-continue", "fstar-debug"):
            skill = self.roots.skills / name
            skill.mkdir(parents=True)
            (skill / "SKILL.md").write_text("0.14 content %s\n" % name, encoding="utf-8")
        touched = self.roots.skills / "fstar-execute"
        touched.mkdir(parents=True)
        (touched / "SKILL.md").write_text("0.14 content fstar-execute\n", encoding="utf-8")
        manifest = {"files": {}}
        for name in ("fstar-continue", "fstar-debug", "fstar-execute"):
            digest = hashlib.sha256((self.roots.skills / name / "SKILL.md").read_bytes()).hexdigest()
            manifest["files"]["skills/%s" % name] = digest
        self.roots.claude.mkdir(parents=True, exist_ok=True)
        self.roots.write_manifest(manifest)
        (touched / "SKILL.md").write_text("user edited this\n", encoding="utf-8")

    def test_plan_separates_removable_from_modified(self):
        plan = installer._legacy_cleanup_plan(self.roots)
        self.assertEqual(2, len(plan["removable"]))
        self.assertEqual([str(self.roots.skills / "fstar-execute")], plan["kept_modified"])

    def test_update_removes_only_the_unmodified(self):
        legacy = installer._legacy_cleanup_plan(self.roots)
        installer._legacy_cleanup_apply(self.roots, legacy)
        self.assertFalse((self.roots.skills / "fstar-continue").exists())
        self.assertFalse((self.roots.skills / "fstar-debug").exists())
        self.assertTrue((self.roots.skills / "fstar-execute").exists())

    def test_unowned_files_are_never_touched(self):
        foreign = self.roots.skills / "my-own-skill"
        foreign.mkdir(parents=True)
        (foreign / "SKILL.md").write_text("mine\n", encoding="utf-8")
        plan = installer._plan_resources(self.roots, remove=True)
        installer._apply_resources(self.roots, plan)
        self.assertTrue((foreign / "SKILL.md").is_file())


if __name__ == "__main__":
    unittest.main()
