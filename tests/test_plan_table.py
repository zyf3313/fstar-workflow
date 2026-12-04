"""A-007: plan.md step annotations parse and are checked before leaving plan."""
from __future__ import annotations

import unittest

from fstar.core import plan_table
from fstar.core.models import DomainError

PLAN = """# 规划

<!-- fstar:step id=S01 kind=item parallel=no covers=A-001 files=src/a.py depends=- -->
**S01 第一步**

<!-- fstar:step id=S02 kind=item parallel=yes covers=A-002,A-003 files=src/b.py,tests/test_b.py depends=S01 -->
**S02 第二步**

<!-- fstar:step id=S03 kind=subtask name=report parallel=no covers=- files=- depends=S02 -->
**S03 报表**
"""


def reasons(found):
    return {p["reason"] for p in found}


class PlanTableTests(unittest.TestCase):
    def test_parse(self):
        steps = plan_table.parse(PLAN)
        self.assertEqual([s["id"] for s in steps], ["S01", "S02", "S03"])
        self.assertEqual(steps[1]["files"], ["src/b.py", "tests/test_b.py"])
        self.assertTrue(steps[1]["parallel"])
        self.assertEqual((steps[2]["kind"], steps[2]["name"]), ("subtask", "report"))

    def test_full_coverage_passes(self):
        self.assertEqual(plan_table.problems(plan_table.parse(PLAN), ["A-001", "A-002", "A-003"]), [])

    def test_uncovered_and_unknown(self):
        found = plan_table.problems(plan_table.parse(PLAN), ["A-001", "A-002", "A-004"])
        self.assertIn("uncovered_criteria", reasons(found))
        self.assertIn("unknown_criteria", reasons(found))

    def test_cycle_and_unknown_dependency(self):
        text = PLAN.replace("depends=- -->\n**S01", "depends=S03 -->\n**S01")
        self.assertIn("dependency_cycle", reasons(plan_table.problems(plan_table.parse(text), ["A-001", "A-002", "A-003"])))
        text = PLAN.replace("depends=S01", "depends=S09")
        self.assertIn("unknown_dependency", reasons(plan_table.problems(plan_table.parse(text), ["A-001", "A-002", "A-003"])))

    def test_bad_annotations_rejected(self):
        for bad in ("<!-- fstar:step id=X1 kind=item parallel=no covers=- files=- depends=- -->",
                    "<!-- fstar:step id=S01 kind=thing parallel=no covers=- files=- depends=- -->",
                    "<!-- fstar:step id=S01 kind=item parallel=no covers=- files=- -->",
                    "<!-- fstar:step id=S01 kind=item parallel=no covers=- files=- depends=- color=red -->"):
            with self.assertRaises(DomainError):
                plan_table.parse(bad)
