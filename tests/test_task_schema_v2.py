"""A-005: the 0.15 task schema holds exactly the documented fields."""
from __future__ import annotations

import unittest

from fstar.core.models import (FIELDS, DomainError, new_task, transition,
                               legacy_view, validate_task)

GIT = {"branch": "feat/x", "base": "main", "worktree": "/r", "commit": "abc"}


class TaskSchemaV2Tests(unittest.TestCase):
    def test_new_task_has_only_documented_fields(self):
        task = new_task("refund", "退款流程", "full", now="2026-12-04T00:00:00Z", git=GIT)
        self.assertEqual(set(task), set(FIELDS) & set(task))
        self.assertLessEqual(set(task), set(FIELDS))
        self.assertIn("git", task)
        self.assertEqual(task["phase"], "clarify")

    def test_old_fields_are_rejected(self):
        task = new_task("refund", "退款流程", "full", now="2026-12-04T00:00:00Z", git=GIT)
        task["children"] = []
        with self.assertRaises(DomainError) as caught:
            validate_task(task)
        self.assertIn("children", caught.exception.details["fields"])

    def test_subtask_has_no_git_block(self):
        task = new_task("api-refund", "退款接口", "full", now="2026-12-04T00:00:00Z", subtask=True)
        self.assertNotIn("git", task)
        task["git"] = GIT
        with self.assertRaises(DomainError):
            validate_task(task, subtask=True)

    def test_phase_sequence_depends_on_mode(self):
        task = new_task("fix-one", "修一个", "fix", now="2026-12-04T00:00:00Z", git=GIT)
        transition(task, "work", now="2026-12-04T00:00:01Z")
        transition(task, "accept", now="2026-12-04T00:00:02Z")
        transition(task, "archive", now="2026-12-04T00:00:03Z")
        self.assertEqual(task["phase"], "archive")
        self.assertIsNotNone(task["completedAt"])

    def test_phases_advance_one_step(self):
        task = new_task("refund", "退款流程", "full", now="2026-12-04T00:00:00Z", git=GIT)
        with self.assertRaises(DomainError):
            transition(task, "work")

    def test_legacy_view_keeps_only_readable_fields(self):
        view = legacy_view({"name": "old", "title": "旧任务", "branch": "feat/o",
                            "createdAt": "2026-01-01T00:00:00Z", "phase": "completed",
                            "children": [], "lease": None})
        self.assertEqual(view["name"], "old")
        self.assertEqual(view["branch"], "feat/o")
        self.assertNotIn("children", view)
