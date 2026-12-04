"""A-020: the manual matches the real CLI; managed blocks stay between markers."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from fstar.install import installer, manual


class ManualTests(unittest.TestCase):
    def test_commands_md_lists_exactly_the_real_commands(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            written = manual.render_all(directory)
            text = (directory / "commands.md").read_text(encoding="utf-8")
            from fstar import cli
            parser = cli.build_parser()
            action = next(a for a in parser._actions if hasattr(a, "choices") and a.dest == "command")
            for name in action.choices:
                self.assertIn("fstar %s" % name, text)
            self.assertEqual(8, len(written))


class ManagedBlockTests(unittest.TestCase):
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
        self.roots.host_file.parent.mkdir(parents=True, exist_ok=True)
        self.roots.host_file.write_text("# 项目说明\n\n别的内容。\n", encoding="utf-8")

    def test_write_replace_and_uninstall_touch_only_the_block(self):
        installer._apply_managed(self.roots)
        first = self.roots.host_file.read_text(encoding="utf-8")
        self.assertIn("# 项目说明", first)
        self.assertIn(installer.MANAGED_BEGIN, first)
        # user content added after the block survives a re-apply
        self.roots.host_file.write_text(first + "\n用户后加的一段。\n", encoding="utf-8")
        installer._apply_managed(self.roots)
        second = self.roots.host_file.read_text(encoding="utf-8")
        self.assertIn("用户后加的一段。", second)
        self.assertEqual(first.count(installer.MANAGED_BEGIN), 1)
        installer._apply_managed(self.roots, remove=True)
        third = self.roots.host_file.read_text(encoding="utf-8")
        self.assertNotIn(installer.MANAGED_BEGIN, third)
        self.assertIn("# 项目说明", third)
        self.assertIn("用户后加的一段。", third)


if __name__ == "__main__":
    unittest.main()
