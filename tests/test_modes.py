"""A-003: the mode table and upgrade-only switching."""
from __future__ import annotations

import unittest

from fstar.core import modes
from fstar.core.models import DomainError
from tests.v2_fixtures import Project


class ModeTests(unittest.TestCase):
    def setUp(self):
        self.project = Project()
        self.addCleanup(self.project.cleanup)
        self.store = self.project.store

    def test_table_matches_design(self):
        self.assertEqual(modes.TABLE["discuss"]["phases"], ("clarify",))
        self.assertEqual(modes.TABLE["quick"]["phases"], ("clarify", "work", "accept"))
        self.assertEqual(modes.TABLE["fix"]["phases"], ("clarify", "work", "accept", "archive"))
        self.assertEqual(modes.TABLE["full"]["phases"], ("clarify", "plan", "work", "accept", "archive"))
        self.assertFalse(modes.TABLE["quick"]["task"])
        self.assertTrue(modes.TABLE["fix"]["task"])

    def test_upgrade_needs_quote_and_downgrade_refused(self):
        modes.set_mode(self.store, "discuss")
        with self.assertRaises(DomainError) as caught:
            modes.set_mode(self.store, "quick")
        self.assertEqual(caught.exception.code, "quote_required")
        state = modes.set_mode(self.store, "quick", quote="改成快速")
        self.assertEqual(state["mode"], "quick")
        with self.assertRaises(DomainError) as caught:
            modes.set_mode(self.store, "discuss")
        self.assertEqual(caught.exception.code, "mode_downgrade_forbidden")

    def test_quick_runs_clarify_work_accept_then_clears(self):
        modes.set_mode(self.store, "quick", goal="修错字", criteria=["页面没有错字 => true"])
        with self.assertRaises(DomainError):
            modes.next_phase(self.store, verify_ok=lambda v: True)
        state = modes.load(self.store)
        from fstar.core import confirm
        confirm.record(state, "goal", "可以", modes.goal_fingerprint(state))
        modes.save(self.store, state)
        self.assertEqual(modes.next_phase(self.store, verify_ok=lambda v: True)["phase"], "work")
        with self.assertRaises(DomainError):
            modes.next_phase(self.store, verify_ok=lambda v: False)
        self.assertEqual(modes.next_phase(self.store, verify_ok=lambda v: True)["phase"], "accept")
        state = modes.load(self.store)
        confirm.record(state, "accept", "好", "fp")
        modes.save(self.store, state)
        self.assertTrue(modes.next_phase(self.store, verify_ok=lambda v: True)["done"])
        self.assertIsNone(modes.load(self.store))

    def test_goal_locked_after_clarify(self):
        modes.set_mode(self.store, "quick", goal="修错字", criteria=["没错字 => true"])
        state = modes.load(self.store)
        state["phase"] = "work"
        modes.save(self.store, state)
        with self.assertRaises(DomainError) as caught:
            modes.set_mode(self.store, "quick", goal="改别的")
        self.assertEqual(caught.exception.code, "goal_locked")

    def test_task_modes_cannot_advance_without_task(self):
        modes.set_mode(self.store, "fix")
        with self.assertRaises(DomainError) as caught:
            modes.next_phase(self.store, verify_ok=lambda v: True)
        self.assertEqual(caught.exception.code, "task_required")

    def test_criterion_format(self):
        self.assertTrue(modes.parse_criterion("界面清楚 => 由你判断", 1)["manual"])
        with self.assertRaises(DomainError):
            modes.parse_criterion("没有箭头", 1)
