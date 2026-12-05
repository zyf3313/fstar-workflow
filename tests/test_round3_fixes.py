"""Round-3 live-session findings: T-008 dispatch gate, T-004 path hint."""
from __future__ import annotations

import unittest
from unittest import mock

from fstar.agents import gates
from tests.hook_fixtures import HookCase


class DispatchGateTests(HookCase):
    def setUp(self):
        super().setUp()
        memory_patcher = mock.patch.object(gates, "memory",
                                           return_value={"total": 16000, "available": 8000})
        memory_patcher.start()
        self.addCleanup(memory_patcher.stop)

    def test_clarify_denies_every_editor_agent(self):
        self.project.task("refund")
        for agent in ("fstar-implement", "general-purpose", "fstar-editor"):
            with self.subTest(agent=agent):
                decision = gates.decide(self.store, self.payload(
                    tool_name="Task", tool_input={"subagent_type": agent, "prompt": "做"}))
                self.assertEqual("deny", decision.get("permissionDecision"), agent)
                self.assertIn("fstar", decision["reason"])

    def test_clarify_allows_read_only_research(self):
        self.project.task("refund")
        decision = gates.decide(self.store, self.payload(
            tool_name="Task", tool_input={"subagent_type": "fstar-research", "prompt": "查资料"}))
        self.assertNotIn("permissionDecision", decision)

    def test_work_still_allows_implement(self):
        self.project.task("refund")
        task = self.store.read("refund")
        task["phase"] = "work"
        self.store.write(self.store.tasks_root / "refund", task)
        decision = gates.decide(self.store, self.payload(
            tool_name="Task", tool_input={"subagent_type": "fstar-implement", "prompt": "改 src/a.py"}))
        self.assertNotIn("permissionDecision", decision)


class PathHintTests(HookCase):
    def _seed(self):
        from fstar.core import knowledge, paths
        user_dir = paths.user_knowledge_path(self.user)
        user_dir.mkdir(parents=True, exist_ok=True)
        meta = {"trigger": "path", "paths": "src/**", "description": "src 下的规则",
                "source": "conversation:test"}
        (user_dir / "src-rule.md").write_text(knowledge.render(meta, "PATHRULE 标记正文"), encoding="utf-8")
        return user_dir

    def test_read_matching_path_injects_the_rule(self):
        self._seed()
        decision = gates.decide(self.store, self.payload(
            tool_name="Read", tool_input={"file_path": str(self.project.root / "src" / "a.py")}))
        context = (decision.get("hookSpecificOutput") or {}).get("updatedInput") or {}
        self.assertIn("PATHRULE 标记正文", context.get("additionalContext", ""))
        self.assertEqual("allow", (decision.get("hookSpecificOutput") or {}).get("permissionDecision"))

    def test_read_outside_the_pattern_gets_nothing(self):
        self._seed()
        decision = gates.decide(self.store, self.payload(
            tool_name="Read", tool_input={"file_path": str(self.project.root / "docs" / "b.md")}))
        self.assertEqual({}, decision)


if __name__ == "__main__":
    unittest.main()
