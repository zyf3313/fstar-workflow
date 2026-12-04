"""A-041: a project entry overrides a user entry of the same name and says where it came from."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from fstar.core import knowledge
from tests.test_rule_loading import entry


class PrecedenceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name)
        self.user, self.project = base / "user", base / "project"
        entry(self.user, "commit-style", "trigger: always", "用户级写法")
        entry(self.project, "commit-style", "trigger: always", "项目级写法")
        entry(self.user, "only-user", "trigger: always", "只在用户级")

    def test_project_wins(self):
        loaded = {e.name: e for e in knowledge.load(self.user, self.project)["always"]}
        self.assertEqual(loaded["commit-style"].body, "项目级写法")
        self.assertEqual(loaded["commit-style"].level, "project")
        self.assertEqual(loaded["only-user"].level, "user")
