"""A-014 + A-018(edit part): pre-tool gates by phase, mode and dispatch range."""
from __future__ import annotations

import unittest

from fstar.agents import gates
from tests.hook_fixtures import HookCase


class PreToolGateTests(HookCase):
    def test_no_mode_no_task_denies_edits(self):
        decision = gates.decide(self.store, self.payload(
            tool_name="Edit", tool_input={"file_path": str(self.project.root / "src/a.py")}))
        self.assertEqual("deny", decision["permissionDecision"])
        self.assertIn("未选模式", decision["reason"])

    def test_clarify_denies_writes_outside_task_directory(self):
        self.project.task("refund")
        decision = gates.decide(self.store, self.payload(
            tool_name="Edit", tool_input={"file_path": str(self.project.root / "src/a.py")}))
        self.assertEqual("deny", decision["permissionDecision"])
        self.assertIn("clarify", decision["reason"])
        inside = gates.decide(self.store, self.payload(
            tool_name="Write", tool_input={"file_path": str(self.store.tasks_root / "refund" / "prd.md")}))
        self.assertEqual({}, inside)

    def test_plan_denies_dispatching_implement(self):
        self.project.task("refund")
        task = self.store.read("refund")
        task["phase"] = "plan"
        self.store.write(self.store.tasks_root / "refund", task)
        decision = gates.decide(self.store, self.payload(
            tool_name="Task", tool_input={"subagent_type": "fstar-implement", "prompt": "做"}))
        self.assertEqual("deny", decision["permissionDecision"])

    def test_work_edits_stay_inside_the_dispatch_file_range(self):
        self.project.task("refund")
        task = self.store.read("refund")
        task["phase"] = "work"
        self.store.write(self.store.tasks_root / "refund", task)
        gates._register_dispatch(self.store, self.payload(),
                                 files=["src/a.py"])
        denied = gates.decide(self.store, self.payload(
            tool_name="Edit", tool_input={"file_path": str(self.project.root / "src/b.py")}))
        self.assertEqual("deny", denied["permissionDecision"])
        self.assertIn("文件范围", denied["reason"])
        allowed = gates.decide(self.store, self.payload(
            tool_name="Edit", tool_input={"file_path": str(self.project.root / "src/a.py")}))
        self.assertEqual({}, allowed)

    def test_review_line_parsing(self):
        self.assertEqual(("pass", "FSTAR-REVIEW: pass"),
                         gates.review_from("复核完\n\nFSTAR-REVIEW: pass"))
        verdict, note = gates.review_from("FSTAR-REVIEW: issues 还有两个")
        self.assertEqual("issues", verdict)
        verdict, note = gates.review_from("没有结论行")
        self.assertEqual("none", verdict)

    def test_skill_and_read_are_only_recorded(self):
        self.project.task("refund")
        decision = gates.decide(self.store, self.payload(
            tool_name="Skill", tool_input={"command": "grill-me"}))
        self.assertEqual({}, decision)
        used = gates.used_summary(self.store)
        self.assertIn("Skill:grill-me", used)
        self.assertEqual("", gates.used_summary(self.store))


if __name__ == "__main__":
    unittest.main()
