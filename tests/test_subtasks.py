"""A-006: subtasks are directories one level deep; parent waits for them; archive moves them."""
from __future__ import annotations

import unittest

from fstar.core import confirm
from fstar.core.models import DomainError, transition
from fstar.core.tasks import TaskService
from tests.v2_fixtures import Project


class SubtaskTests(unittest.TestCase):
    def setUp(self):
        self.project = Project()
        self.addCleanup(self.project.cleanup)
        self.service = TaskService(self.project.store, git_info=lambda p: {"branch": "feat/x", "base": "main", "worktree": "", "commit": "c"})
        self.parent = self.service.create(name="refund", title="退款", mode="full")
        self.dir = self.project.store.tasks_root / "refund"

    def move_parent(self, *phases):
        task, directory = self.service.load("refund")
        for phase in phases:
            transition(task, phase)
        self.service.save(directory, task)

    def test_fix_subtask_only_in_accept(self):
        with self.assertRaises(DomainError) as caught:
            self.service.create(name="qa-1", title="修", mode="fix", parent="refund", fix=True)
        self.assertEqual(caught.exception.code, "fix_subtask_phase")
        self.move_parent("plan", "work", "accept")
        created = self.service.create(name="qa-1", title="修", mode="fix", parent="refund", fix=True)
        self.assertTrue((self.dir / "subtasks" / "qa-1" / "task.json").is_file())
        self.assertNotIn("git", created["task"])

    def test_no_nesting_below_subtask(self):
        self.move_parent("plan", "work", "accept")
        self.service.create(name="qa-1", title="修", mode="fix", parent="refund", fix=True)
        with self.assertRaises(DomainError) as caught:
            self.service.create(name="qa-2", title="再修", mode="fix", parent="qa-1", fix=True)
        self.assertEqual(caught.exception.code, "nesting_forbidden")

    def test_deliverable_subtask_not_created_by_hand(self):
        with self.assertRaises(DomainError) as caught:
            self.service.create(name="api", title="接口", mode="full", parent="refund")
        self.assertEqual(caught.exception.code, "subtask_from_plan")

    def test_parent_summary_reports_unfinished_children(self):
        self.move_parent("plan", "work", "accept")
        self.service.create(name="qa-1", title="修", mode="fix", parent="refund", fix=True)
        summary = self.service.child_summary(self.dir)
        self.assertEqual([(c["name"], c["done"]) for c in summary], [("qa-1", False)])

    def test_plan_creates_deliverable_subtasks(self):
        (self.dir / "plan.md").write_text(
            "<!-- fstar:step id=S01 kind=item parallel=no covers=A-001 files=a.py depends=- -->\n"
            "<!-- fstar:step id=S02 kind=subtask name=report parallel=no covers=- files=- depends=S01 -->\n",
            encoding="utf-8")
        task, directory = self.service.load("refund")
        created = self.service.subtasks_from_plan(task, directory, stamp="2026-12-04T00:00:00Z")
        self.assertEqual(created, ["report"])
        child = self.project.store._read_path(directory / "subtasks" / "report" / "task.json")
        self.assertEqual((child["mode"], child["phase"]), ("full", "clarify"))

    def test_archive_moves_children_together(self):
        self.move_parent("plan", "work", "accept")
        self.service.create(name="qa-1", title="修", mode="fix", parent="refund", fix=True)
        child, child_dir = self.service.children(self.dir)[0]
        child["completedAt"] = "2026-12-04T00:00:05Z"
        self.service.save(child_dir, child)
        self.move_parent("archive")
        result = self.service.archive("refund")
        self.assertFalse(self.dir.exists())
        archived = self.project.store.archive_root / "2026-12" / "refund" / "subtasks" / "qa-1" / "task.json"
        self.assertTrue(archived.is_file(), result)

    def test_drop_and_revive(self):
        with self.assertRaises(DomainError):
            self.service.drop("refund", reason="", quote="不做了")
        self.service.drop("refund", reason="需求取消", quote="不做了")
        task, _ = self.service.load("refund")
        self.assertIsNotNone(task["dropped"])
        self.service.drop("refund", reason="", quote="还是做", revive=True)
        task, _ = self.service.load("refund")
        self.assertIsNone(task["dropped"])
