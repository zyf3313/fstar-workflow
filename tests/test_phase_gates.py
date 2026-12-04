"""A-001: five phases, one step at a time, exit checks refuse with reasons."""
from __future__ import annotations

import unittest

from fstar.core import confirm, phases
from fstar.core.models import DomainError, transition
from tests.v2_fixtures import Project


def problems_of(error):
    return {(p["check"], p.get("item"), p["reason"]) for p in error.details["problems"]}


class PhaseGateTests(unittest.TestCase):
    def setUp(self):
        self.project = Project()
        self.addCleanup(self.project.cleanup)
        self.task, self.dir = self.project.task()

    def ctx(self, **overrides):
        values = dict(store=self.project.store, task=self.task, task_dir=self.dir,
                      project_root=self.project.root, subtask=False)
        values.update(overrides)
        return phases.Context(**values)

    def refuse(self, ctx):
        with self.assertRaises(DomainError) as caught:
            phases.next_phase(ctx)
        self.assertEqual(caught.exception.code, "exit_check_failed")
        self.assertEqual(caught.exception.status, 3)
        return problems_of(caught.exception)

    def test_clarify_needs_both_confirmations(self):
        found = self.refuse(self.ctx())
        self.assertIn(("confirm", "prd.需求", "not_confirmed"), found)
        self.assertIn(("confirm", "prd.验收标准", "not_confirmed"), found)

    def test_clarify_passes_with_current_confirmations(self):
        self.project.confirm(self.task, self.dir, "prd.需求")
        self.project.confirm(self.task, self.dir, "prd.验收标准")
        self.assertEqual(phases.next_phase(self.ctx())["to"], "plan")

    def test_edit_after_confirm_invalidates(self):
        self.project.confirm(self.task, self.dir, "prd.需求")
        self.project.confirm(self.task, self.dir, "prd.验收标准")
        prd = self.dir / "prd.md"
        prd.write_text(prd.read_text(encoding="utf-8").replace("第一条需求", "改过的需求"), encoding="utf-8")
        self.assertIn(("confirm", "prd.需求", "changed_since_confirmed"), self.refuse(self.ctx()))

    def test_blocking_question_refuses(self):
        self.project.confirm(self.task, self.dir, "prd.需求")
        self.project.confirm(self.task, self.dir, "prd.验收标准")
        prd = self.dir / "prd.md"
        prd.write_text(prd.read_text(encoding="utf-8").replace("**阻塞：** 无。", "**阻塞：** 接口用哪个版本"), encoding="utf-8")
        self.assertIn(("open_questions", None, "blocking_question"), self.refuse(self.ctx()))

    def test_changes_outside_task_refuse_in_clarify(self):
        self.project.confirm(self.task, self.dir, "prd.需求")
        self.project.confirm(self.task, self.dir, "prd.验收标准")
        found = self.refuse(self.ctx(dirty=lambda: ["src/app.py"]))
        self.assertIn(("workspace", None, "changes_outside_task"), found)

    def test_changes_inside_task_are_allowed(self):
        self.project.confirm(self.task, self.dir, "prd.需求")
        self.project.confirm(self.task, self.dir, "prd.验收标准")
        rel = str(self.dir.relative_to(self.project.root))
        self.assertEqual(phases.next_phase(self.ctx(dirty=lambda: [rel + "/prd.md"]))["to"], "plan")

    def test_fix_uses_diagnosis_sections(self):
        task, directory = self.project.task("bug-1", mode="fix")
        ctx = phases.Context(store=self.project.store, task=task, task_dir=directory,
                             project_root=self.project.root, subtask=False)
        with self.assertRaises(DomainError) as caught:
            phases.next_phase(ctx)
        self.assertIn(("confirm", "prd.诊断", "not_confirmed"), problems_of(caught.exception))
        self.project.confirm(task, directory, "prd.诊断")
        self.project.confirm(task, directory, "prd.验收标准")
        self.assertEqual(phases.next_phase(ctx)["to"], "work")

    def test_plan_needs_a_document_and_its_confirmation(self):
        transition(self.task, "plan")
        self.assertIn(("plan", None, "no_plan_or_design"), self.refuse(self.ctx()))
        (self.dir / "plan.md").write_text("# 计划\n\nS01 做事\n", encoding="utf-8")
        self.assertIn(("confirm", "plan", "not_confirmed"), self.refuse(self.ctx()))
        self.project.confirm(self.task, self.dir, "plan")
        found = self.refuse(self.ctx(plan_problems=lambda: [{"check": "plan_table", "reason": "uncovered"}]))
        self.assertIn(("plan_table", None, "uncovered"), found)
        self.assertEqual(phases.next_phase(self.ctx())["to"], "work")

    def test_work_needs_verify_review_and_commit_plan(self):
        transition(self.task, "plan"); transition(self.task, "work")
        found = self.refuse(self.ctx())
        self.assertIn(("verify", None, "not_run"), found)
        self.assertIn(("review", None, "no_passing_review"), found)
        self.assertIn(("confirm", "commit-plan", "not_confirmed"), found)
        self.task["review"] = {"at": "2026-12-04T00:00:02Z", "verdict": "pass", "summary": "ok"}
        entry = confirm.record(self.task, "commit-plan", "好", "fp")
        entry["keep"] = ["notes.txt"]
        passed = lambda: {"passed": True}
        found = self.refuse(self.ctx(verify_state=passed, dirty=lambda: ["src/app.py", "notes.txt"]))
        self.assertIn(("workspace", None, "uncommitted_changes"), found)
        self.assertEqual(phases.next_phase(self.ctx(verify_state=passed, dirty=lambda: ["notes.txt"]))["to"], "accept")

    def test_fix_work_needs_red_baseline(self):
        task, directory = self.project.task("bug-2", mode="fix")
        transition(task, "work")
        ctx = phases.Context(store=self.project.store, task=task, task_dir=directory,
                             project_root=self.project.root, subtask=False,
                             verify_state=lambda: {"passed": True})
        confirm.record(task, "commit-plan", "好", "fp")
        with self.assertRaises(DomainError) as caught:
            phases.next_phase(ctx)
        self.assertIn(("baseline", None, "no_red_baseline"), problems_of(caught.exception))
        task["verify"] = {"at": "2026-12-04T00:00:02Z", "results": [], "baseline": {"failed": ["A-001"]}}
        self.assertEqual(phases.next_phase(ctx)["to"], "accept")

    def test_accept_waits_for_subtasks_and_user(self):
        for step in ("plan", "work", "accept"):
            transition(self.task, step)
        passed = lambda: {"passed": True}
        found = self.refuse(self.ctx(verify_state=passed, children=lambda: [{"name": "qa-1", "done": False}]))
        self.assertIn(("confirm", "accept", "not_confirmed"), found)
        self.assertIn(("subtasks", None, "unfinished"), found)
        confirm.record(self.task, "accept", "验收通过", "fp")
        self.assertEqual(phases.next_phase(self.ctx(verify_state=passed))["to"], "archive")

    def test_project_exit_check_runs_last(self):
        self.project.confirm(self.task, self.dir, "prd.需求")
        self.project.confirm(self.task, self.dir, "prd.验收标准")
        found = self.refuse(self.ctx(config={"exit_checks": {"clarify": "exit 7"}}))
        self.assertIn(("exit_check", None, "failed"), found)

    def test_cannot_skip_phases(self):
        with self.assertRaises(DomainError):
            transition(self.task, "work")

    def test_no_next_after_last_phase(self):
        for step in ("plan", "work", "accept", "archive"):
            transition(self.task, step)
        with self.assertRaises(DomainError) as caught:
            phases.next_phase(self.ctx())
        self.assertEqual(caught.exception.code, "no_next_phase")
