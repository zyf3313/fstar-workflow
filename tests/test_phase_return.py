"""A-002: return moves back with a reason and the user's words; later confirmations go stale."""
from __future__ import annotations

import unittest

from fstar.core import confirm, phases
from fstar.core.models import DomainError, transition
from tests.v2_fixtures import Project


class PhaseReturnTests(unittest.TestCase):
    def setUp(self):
        self.project = Project()
        self.addCleanup(self.project.cleanup)
        self.task, self.dir = self.project.task()
        self.project.confirm(self.task, self.dir, "prd.需求")
        self.project.confirm(self.task, self.dir, "prd.验收标准")
        transition(self.task, "plan")
        (self.dir / "plan.md").write_text("# 计划\n", encoding="utf-8")
        self.project.confirm(self.task, self.dir, "plan")
        transition(self.task, "work")

    def test_return_to_plan_keeps_clarify_confirmations(self):
        result = phases.return_to(self.task, "plan", reason="计划要改", quote="退回计划", subtask=False)
        self.assertEqual(self.task["phase"], "plan")
        self.assertEqual(result["stale"], ["plan"])
        self.assertFalse(confirm.latest(self.task, "prd.需求")["stale"])

    def test_return_to_clarify_stales_everything_after(self):
        result = phases.return_to(self.task, "clarify", reason="需求理解错了", quote="退回澄清", subtask=False)
        self.assertEqual(set(result["stale"]), {"prd.需求", "prd.验收标准", "plan"})
        self.assertEqual(self.task["events"][-1]["type"], "return")

    def test_forward_or_same_phase_refused(self):
        for target in ("work", "accept"):
            with self.assertRaises(DomainError) as caught:
                phases.return_to(self.task, target, reason="x", quote="y", subtask=False)
            self.assertEqual(caught.exception.status, 3)

    def test_reason_and_quote_required(self):
        with self.assertRaises(DomainError) as caught:
            phases.return_to(self.task, "plan", reason="", quote="好", subtask=False)
        self.assertEqual(caught.exception.code, "reason_required")
        with self.assertRaises(DomainError) as caught:
            phases.return_to(self.task, "plan", reason="计划要改", quote="", subtask=False)
        self.assertEqual(caught.exception.code, "quote_required")

    def test_archive_phase_task_can_be_reopened(self):
        transition(self.task, "accept"); transition(self.task, "archive")
        self.assertIsNotNone(self.task["completedAt"])
        phases.return_to(self.task, "work", reason="上线前发现问题", quote="重新打开", subtask=False)
        self.assertEqual(self.task["phase"], "work")
        self.assertIsNone(self.task["completedAt"])

    def test_return_clears_review(self):
        self.task["review"] = {"at": "2026-12-04T00:00:02Z", "verdict": "pass", "summary": "ok"}
        phases.return_to(self.task, "plan", reason="计划要改", quote="退回", subtask=False)
        self.assertIsNone(self.task["review"])
