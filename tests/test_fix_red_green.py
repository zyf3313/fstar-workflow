"""A-011: a fix records a failing baseline first; afterwards verify must pass."""
from __future__ import annotations

import unittest

from fstar.core import verify
from fstar.core.models import DomainError
from tests.v2_fixtures import Project, git_repo


class FixRedGreenTests(unittest.TestCase):
    def setUp(self):
        self.project = Project()
        self.addCleanup(self.project.cleanup)
        git_repo(self.project.root, "feat/x")
        self.task, self.dir = self.project.task("bug-1", mode="fix")
        self.flag = self.project.root / "fixed"
        self.criteria = verify.parse_criteria("## 验收标准\n\n- A-001 回归 → `test -f fixed`\n")

    def test_baseline_must_fail(self):
        result = verify.run(self.task, self.criteria, project_root=self.project.root, timeout=10, task_dir=self.dir, baseline=True)
        self.assertEqual(result["failed"], ["A-001"])
        self.assertEqual(self.task["verify"]["baseline"]["failed"], ["A-001"])

    def test_green_baseline_refused(self):
        self.flag.write_text("y\n", encoding="utf-8")
        with self.assertRaises(DomainError) as caught:
            verify.run(self.task, self.criteria, project_root=self.project.root, timeout=10, task_dir=self.dir, baseline=True)
        self.assertEqual(caught.exception.code, "baseline_not_red")

    def test_red_then_green_keeps_baseline(self):
        verify.run(self.task, self.criteria, project_root=self.project.root, timeout=10, task_dir=self.dir, baseline=True)
        self.flag.write_text("y\n", encoding="utf-8")
        result = verify.run(self.task, self.criteria, project_root=self.project.root, timeout=10, task_dir=self.dir)
        self.assertTrue(result["passed"])
        self.assertIn("baseline", self.task["verify"])
