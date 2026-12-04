"""A-013: budget-bounded injection with the fixed state-block format."""
from __future__ import annotations

import re
import unittest

from fstar.agents import inject
from fstar.core import knowledge
from fstar.core import paths
from tests.hook_fixtures import HookCase

STATE_BLOCK = re.compile(r'<fstar-state mode="(\w+)" phase="(\w+)"( task="(\w+)")?>\n'
                         r"status: .+\nallowed: .+\nexit: .+\nnext: .+\n</fstar-state>")


class InjectionTests(HookCase):
    def _seed_heavy_knowledge(self, count=10, body_chars=1200):
        directory = paths.user_knowledge_path(self.user)
        directory.mkdir(parents=True, exist_ok=True)
        for index in range(count):
            meta = {"trigger": "always", "description": "第 %d 条常驻规则" % index,
                    "source": "conversation:test"}
            (directory / ("rule-%d.md" % index)).write_text(
                knowledge.render(meta, "规则 %d：" % index + "字" * body_chars), encoding="utf-8")
        auto = paths.knowledge_path(self.store.fstar_root)
        auto.mkdir(parents=True, exist_ok=True)
        for index in range(4):
            meta = {"trigger": "auto", "description": "自动规则 %d 的描述" % index,
                    "source": "conversation:test"}
            (auto / ("auto-%d.md" % index)).write_text(knowledge.render(meta, "正文"), encoding="utf-8")

    def test_state_block_format_and_next_hint(self):
        self.project.task("refund")
        from fstar.core.tasks import TaskService
        service = TaskService(self.store)
        bundle = inject.assemble(self.store, service, config={})
        self.assertIsNotNone(STATE_BLOCK.search(bundle["text"]), "state block format wrong")
        self.assertIn("next:", bundle["text"])
        self.assertTrue(bundle["text"].startswith("<fstar-state"))

    def test_worst_case_stays_under_the_host_cap(self):
        self._seed_heavy_knowledge()
        self.project.task("refund")
        from fstar.core.tasks import TaskService
        service = TaskService(self.store)
        bundle = inject.assemble(self.store, service, config={})
        self.assertLessEqual(len(bundle["text"]), inject.BUDGET)
        self.assertTrue(bundle["degraded"], "heavy content must degrade instead of overflowing")
        for title in bundle["degraded"]:
            self.assertTrue(any(title in part for part in bundle["text"].split("\n\n")),
                            "degraded segment %s keeps at least its title" % title)

    def test_prompt_context_is_one_line_when_unchanged(self):
        self.project.task("refund")
        document = self.run_hook("prompt-context", self.payload())
        text = document["hookSpecificOutput"]["additionalContext"]
        second = self.run_hook("prompt-context", self.payload())
        line = second["hookSpecificOutput"]["additionalContext"]
        self.assertEqual(1, len(line.splitlines()))
        self.assertIn("refund", line)
        self.assertGreater(len(text), len(line))


if __name__ == "__main__":
    unittest.main()
