"""A-023: the gate refuses missing source, bad fields, duplicates and an over-budget always set."""
from __future__ import annotations

import contextlib
import tempfile
import unittest
from pathlib import Path

from fstar.core import knowledge
from tests.test_rule_loading import entry


def item(name, body, trigger="always", level="user", action="create", **meta):
    data = {"trigger": trigger, "source": "用户原话"}
    data.update(meta)
    return {"name": name, "level": level, "action": action, "meta": data, "body": body}


class QualityGateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.user = Path(self.tmp.name) / "user"
        entry(self.user, "existing", "trigger: always", "提交前先跑完所有单元测试再推送")

    def gate(self, proposal, budget=1000):
        return knowledge.quality_gate(proposal, user_dir=self.user, project_dir=None, always_budget=budget,
                                      known_agents=["fstar-check", "fstar-implement", "fstar-research"])

    def codes(self, result):
        return {r["code"] for r in result["rejected"]}

    def test_good_entry_accepted(self):
        result = self.gate([item("lint", "改完代码先跑 lint")])
        self.assertEqual([a["name"] for a in result["accepted"]], ["lint"])
        self.assertEqual(result["rejected"], [])

    def test_missing_source_refused(self):
        proposal = [item("lint", "改完代码先跑 lint")]
        proposal[0]["meta"]["source"] = ""
        self.assertIn("knowledge_invalid", self.codes(self.gate(proposal)))

    def test_bad_agent_refused(self):
        self.assertIn("knowledge_invalid", self.codes(self.gate([item("x", "正文", agents="fstar-steward")])))

    def test_duplicate_name_and_similar_body_refused(self):
        self.assertIn("knowledge_duplicate", self.codes(self.gate([item("existing", "别的内容")])))
        self.assertIn("knowledge_duplicate", self.codes(self.gate([item("again", "提交前先跑完所有单元测试再推送")])))

    def test_always_budget(self):
        result = self.gate([item("big", "很" * 200)], budget=150)
        self.assertIn("knowledge_over_budget", self.codes(result))
        result = self.gate([item("big", "很" * 200, trigger="auto", description="何时用")], budget=150)
        self.assertEqual(result["rejected"], [])

    def test_long_auto_entry_warns(self):
        body = "\n".join("第 %d 行" % i for i in range(2100))
        result = self.gate([item("long", body, trigger="auto", description="何时用")])
        self.assertEqual(result["warnings"][0]["reason"], "too_long_to_read_at_once")

    def test_apply_writes_and_indexes(self):
        result = self.gate([item("lint", "改完代码先跑 lint")])
        knowledge.apply(result["accepted"], user_dir=self.user, project_dir=None, lock=contextlib.nullcontext)
        self.assertTrue((self.user / "lint.md").is_file())
        self.assertIn("[[lint]]", (self.user / "index.md").read_text(encoding="utf-8"))
        names = {e.name for e in knowledge.entries(self.user, None).values()}
        self.assertEqual(names, {"existing", "lint"})
