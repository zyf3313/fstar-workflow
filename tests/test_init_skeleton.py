"""A-040: init creates only the skeleton and never overwrites content."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from fstar.core.paths import init_skeleton, read_schema


class InitSkeletonTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.data = Path(self.tmp.name) / ".fstar"

    def test_creates_only_skeleton(self):
        init_skeleton(self.data, "pid-1")
        self.assertEqual(read_schema(self.data), 2)
        knowledge = sorted(p.name for p in (self.data / "knowledge").iterdir())
        self.assertEqual(knowledge, ["index.md"])
        self.assertNotIn("待补", (self.data / "knowledge" / "index.md").read_text(encoding="utf-8"))

    def test_second_init_keeps_user_content(self):
        init_skeleton(self.data, "pid-1")
        entry = self.data / "knowledge" / "project.md"
        entry.write_text("用户写的\n", encoding="utf-8")
        init_skeleton(self.data, "pid-1")
        self.assertEqual(entry.read_text(encoding="utf-8"), "用户写的\n")
