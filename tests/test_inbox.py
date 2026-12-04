"""A-024: candidates go to ~/.fstar/inbox/<project>.md, one line each."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from fstar.core import inbox
from fstar.core.models import DomainError


class InboxTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.user = Path(self.tmp.name)

    def test_add_to_project_file(self):
        line = inbox.add(self.user, quote="以后都先跑 lint", project="fstar-workflow", task="refund",
                         scene="讨论提交流程", today="2026-12-04")
        path = self.user / "inbox" / "fstar-workflow.md"
        self.assertEqual(path.read_text(encoding="utf-8").strip(), line)
        self.assertIn('原话："以后都先跑 lint"', line)

    def test_everywhere_goes_to_all(self):
        inbox.add(self.user, quote="所有项目都用中文", project="p", everywhere=True, today="2026-12-04")
        self.assertTrue((self.user / "inbox" / "_all.md").is_file())
        self.assertEqual(len(inbox.items(self.user, project="p")), 1)

    def test_quote_required(self):
        with self.assertRaises(DomainError):
            inbox.add(self.user, quote="  ", project="p")

    def test_remove(self):
        inbox.add(self.user, quote="一", project="p", today="2026-12-04")
        inbox.add(self.user, quote="二", project="p", today="2026-12-04")
        inbox.remove(self.user, project="p", line=1)
        self.assertEqual([i["text"].split("原话：")[1][:3] for i in inbox.items(self.user, project="p")], ['"二"'])
        with self.assertRaises(DomainError):
            inbox.remove(self.user, project="p", line=9)


class GlobalInboxScopeTests(unittest.TestCase):
    """Archive gating: another project's global candidates never block (review CONFIRMED 6)."""

    def test_all_md_does_not_block_this_project(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            inbox.add(root, quote="别的项目的话", project=None, everywhere=True, today="2026-12-04")
            inbox.add(root, quote="本项目的话", project="proj", today="2026-12-04")
            self.assertTrue(inbox.has_open(root, "proj"))
            inbox.remove(root, project="proj", line=1)
            self.assertFalse(inbox.has_open(root, "proj"))
