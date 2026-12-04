"""A-010: verify runs each command, exit 0 passes, timeout fails, edits stale a pass."""
from __future__ import annotations

import unittest

from fstar.core import verify
from fstar.core.models import DomainError
from tests.v2_fixtures import Project, git, git_repo

PRD = """## 验收标准

- A-001 成功 → `true`
- A-002 失败 → `exit 3`
- A-003 看界面 → 由你判断
"""


class VerifyTests(unittest.TestCase):
    def setUp(self):
        self.project = Project()
        self.addCleanup(self.project.cleanup)
        git_repo(self.project.root, "feat/x")
        self.task, self.dir = self.project.task()

    def test_parse(self):
        criteria = verify.parse_criteria(PRD)
        self.assertEqual([c["id"] for c in criteria], ["A-001", "A-002", "A-003"])
        self.assertTrue(criteria[2]["manual"])
        with self.assertRaises(DomainError):
            verify.parse_criteria("## 验收标准\n\n- A-001 写错了 → 去跑测试\n")
        with self.assertRaises(DomainError):
            verify.parse_criteria("## 验收标准\n\n- A-001 一 → `true`\n- A-001 二 → `true`\n")

    def test_exit_codes_decide(self):
        result = verify.run(self.task, verify.parse_criteria(PRD), project_root=self.project.root, timeout=10, task_dir=self.dir)
        self.assertFalse(result["passed"])
        self.assertEqual(result["failed"], ["A-002"])
        self.assertEqual(self.task["verify"]["manual"], ["A-003"])

    def test_timeout_counts_as_failure(self):
        criteria = verify.parse_criteria("## 验收标准\n\n- A-001 慢 → `sleep 5`\n")
        result = verify.run(self.task, criteria, project_root=self.project.root, timeout=1, task_dir=self.dir)
        self.assertEqual(self.task["verify"]["results"][0]["exit"], 124)
        self.assertFalse(result["passed"])

    def test_pass_goes_stale_after_code_change_but_not_task_docs(self):
        criteria = verify.parse_criteria("## 验收标准\n\n- A-001 成功 → `true`\n")
        verify.run(self.task, criteria, project_root=self.project.root, timeout=10, task_dir=self.dir)
        self.assertTrue(verify.state(self.task, criteria, project_root=self.project.root, task_dir=self.dir)["passed"])
        (self.dir / "prd.md").write_text("改了任务文档\n", encoding="utf-8")
        self.assertTrue(verify.state(self.task, criteria, project_root=self.project.root, task_dir=self.dir)["passed"])
        (self.project.root / "app.py").write_text("print(1)\n", encoding="utf-8")
        self.assertEqual(verify.state(self.task, criteria, project_root=self.project.root, task_dir=self.dir)["reason"], "changed_since_run")

    def test_commit_after_verify_keeps_pass(self):
        criteria = verify.parse_criteria("## 验收标准\n\n- A-001 成功 → `true`\n")
        (self.project.root / "app.py").write_text("print(1)\n", encoding="utf-8")
        verify.run(self.task, criteria, project_root=self.project.root, timeout=10, task_dir=self.dir)
        git("add", "app.py", cwd=self.project.root)
        git("commit", "-q", "-m", "app", cwd=self.project.root)
        self.assertTrue(verify.state(self.task, criteria, project_root=self.project.root, task_dir=self.dir)["passed"])

    def test_changed_command_needs_rerun(self):
        criteria = verify.parse_criteria("## 验收标准\n\n- A-001 成功 → `true`\n")
        verify.run(self.task, criteria, project_root=self.project.root, timeout=10, task_dir=self.dir)
        changed = verify.parse_criteria("## 验收标准\n\n- A-001 成功 → `true && true`\n")
        self.assertEqual(verify.state(self.task, changed, project_root=self.project.root, task_dir=self.dir)["reason"], "criteria_changed")

    def test_only_merges_with_previous_results(self):
        criteria = verify.parse_criteria("## 验收标准\n\n- A-001 一 → `true`\n- A-002 二 → `true`\n")
        verify.run(self.task, criteria, project_root=self.project.root, timeout=10, task_dir=self.dir)
        result = verify.run(self.task, criteria, project_root=self.project.root, timeout=10, task_dir=self.dir, only=["A-002"])
        self.assertTrue(result["passed"])
        self.assertEqual(len(self.task["verify"]["results"]), 2)
