"""A-008: a branch with an open top-level task suggests a subtask; main/master never groups."""
from __future__ import annotations

import unittest

from fstar.core.models import DomainError
from fstar.core.tasks import TaskService
from tests.v2_fixtures import Project


class BranchGroupingTests(unittest.TestCase):
    def setUp(self):
        self.project = Project()
        self.addCleanup(self.project.cleanup)

    def service(self, branch):
        return TaskService(self.project.store, git_info=lambda p: {"branch": branch, "base": "main", "worktree": "", "commit": "c"})

    def test_second_task_on_feature_branch_is_refused_with_suggestion(self):
        self.service("feat/refund").create(name="refund", title="退款", mode="full")
        with self.assertRaises(DomainError) as caught:
            self.service("feat/refund").create(name="refund-ui", title="页面", mode="full")
        self.assertEqual(caught.exception.code, "branch_has_task")
        self.assertEqual(caught.exception.details["task"], "refund")

    def test_top_flag_overrides(self):
        self.service("feat/refund").create(name="refund", title="退款", mode="full")
        self.service("feat/refund").create(name="other", title="另一个", mode="full", top=True)
        self.assertEqual(len(self.service("x").top_level()), 2)

    def test_default_branches_never_group(self):
        for branch in ("main", "master"):
            svc = self.service(branch)
            svc.create(name="a-" + branch, title="一", mode="full")
            svc.create(name="b-" + branch, title="二", mode="full")
        self.assertEqual(len(self.service("x").top_level()), 4)

    def test_dropped_or_archived_task_does_not_capture_branch(self):
        svc = self.service("feat/refund")
        svc.create(name="refund", title="退款", mode="full")
        svc.drop("refund", reason="取消", quote="不做了")
        svc.create(name="refund-2", title="重来", mode="full")

    def test_locate_by_branch(self):
        self.service("feat/refund").create(name="refund", title="退款", mode="full")
        hits = self.service("x").locate(branch="feat/refund")
        self.assertEqual([h["name"] for h in hits], ["refund"])
