"""A-016: dispatch is refused below 15% free memory (floor 2 GB)."""
from __future__ import annotations

import unittest
from unittest import mock

from fstar.agents import gates
from tests.hook_fixtures import HookCase


class MemoryGuardTests(HookCase):
    def test_threshold_is_fifteen_percent_with_2gb_floor(self):
        with mock.patch.object(gates, "memory", return_value={"total": 16000, "available": 2400}):
            ok, reason = gates.memory_ok()
            self.assertTrue(ok)  # 2400 >= max(2400, 2048)
        with mock.patch.object(gates, "memory", return_value={"total": 16000, "available": 2399}):
            ok, reason = gates.memory_ok()
            self.assertFalse(ok)
            self.assertIn("2399", reason)
        with mock.patch.object(gates, "memory", return_value={"total": 8000, "available": 1199}):
            ok, reason = gates.memory_ok()
            self.assertFalse(ok)  # floor 2048 governs small machines
        with mock.patch.object(gates, "memory", return_value=None):
            self.assertEqual((True, None), gates.memory_ok())

    def test_low_memory_denies_dispatch(self):
        self.project.task("refund")
        with mock.patch.object(gates, "memory", return_value={"total": 16000, "available": 100}):
            decision = gates.decide(self.store, self.payload(
                tool_name="Task", tool_input={"subagent_type": "fstar-implement", "prompt": "做"}))
        self.assertEqual("deny", decision.get("permissionDecision"))
        self.assertIn("内存", decision["reason"])

    def test_healthy_memory_allows_dispatch(self):
        self.project.task("refund")
        task = self.store.read("refund")
        task["phase"] = "work"
        self.store.write(self.store.tasks_root / "refund", task)
        with mock.patch.object(gates, "memory", return_value={"total": 16000, "available": 8000}):
            decision = gates.decide(self.store, self.payload(
                tool_name="Task", tool_input={"subagent_type": "fstar-implement", "prompt": "做"}))
        self.assertEqual({}, decision.get("permissionDecision", {}) and decision)
        self.assertNotIn("permissionDecision", decision)


if __name__ == "__main__":
    unittest.main()
