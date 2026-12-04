"""A-018/A-005 helpers: section and criteria fingerprints behave as designed."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from fstar.core.fingerprint import (criteria_fingerprint, section,
                                    section_fingerprint)

PRD = """# 任务

## 目标

第一版。

## 验收标准

- A-001 跑通 → `PYTHONPATH=src python3 -m unittest tests.test_fingerprint`
- A-002 看界面 → 由你判断

## 执行记录

（执行中追加。）
"""


class FingerprintTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / "tests").mkdir()
        (self.root / "tests" / "test_fingerprint.py").write_text("# t\n", encoding="utf-8")
        self.prd = self.root / "prd.md"
        self.prd.write_text(PRD, encoding="utf-8")

    def test_section_extracts_body(self):
        self.assertEqual(section(PRD, "目标"), "第一版。")

    def test_execution_record_never_bound(self):
        self.assertIsNone(section_fingerprint(self.prd, "执行记录"))

    def test_requirement_change_invalidates(self):
        before = section_fingerprint(self.prd, "目标")
        self.prd.write_text(PRD.replace("第一版。", "第二版。"), encoding="utf-8")
        self.assertNotEqual(before, section_fingerprint(self.prd, "目标"))

    def test_appending_to_record_keeps_other_confirmations(self):
        before = section_fingerprint(self.prd, "验收标准"), criteria_fingerprint(self.prd, self.root)
        self.prd.write_text(PRD + "\n- 2026-12-04 追加一行。\n", encoding="utf-8")
        self.assertEqual(before, (section_fingerprint(self.prd, "验收标准"),
                                  criteria_fingerprint(self.prd, self.root)))

    def test_changed_command_or_test_invalidates_criteria(self):
        before = criteria_fingerprint(self.prd, self.root)
        self.prd.write_text(PRD.replace("tests.test_fingerprint", "tests.test_other"), encoding="utf-8")
        self.assertNotEqual(before, criteria_fingerprint(self.prd, self.root))
        self.prd.write_text(PRD, encoding="utf-8")
        (self.root / "tests" / "test_fingerprint.py").write_text("# changed\n", encoding="utf-8")
        self.assertNotEqual(before, criteria_fingerprint(self.prd, self.root))
