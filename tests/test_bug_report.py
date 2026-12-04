"""A-021: bug reports are redacted; without gh they land in inbox/bugs."""
from __future__ import annotations

import unittest
from pathlib import Path

from fstar.core import bug
from tests.v2_fixtures import Project, git_repo


class RedactionTests(unittest.TestCase):
    def test_redacts_the_sensitive_samples(self):
        sample = ("/home/alice/proj token=abc123XYZ456def789 key=hunter2 "
                  "alice@example.com 192.168.1.23 myhost.internal "
                  "deadbeefdeadbeefdeadbeefdeadbeef ghp_16charstoken1234 "
                  "/Users/bob/code")
        out = bug.redact(sample)
        for absent in ("alice", "bob", "example.com", "192.168.1.23", "myhost",
                       "deadbeef", "ghp_", "hunter2", "abc123XYZ456"):
            self.assertNotIn(absent, out, absent)
        self.assertIn("~", out)
        self.assertIn("<token>", out)
        self.assertIn("<redacted>", out)

    def test_normal_text_survives(self):
        text = "fstar 0.15.0 在 work 阶段 verify 超时，命令是 python3 -m unittest"
        self.assertEqual(text, bug.redact(text))


class BugReportTests(unittest.TestCase):
    def setUp(self):
        self.project = Project()
        self.addCleanup(self.project.cleanup)
        git_repo(self.project.root)

    def test_collect_and_save_without_gh(self):
        report = bug.collect(self.project.store)
        self.assertIn("version", report)
        markdown = bug.render(report, "在 /home/dave/repo 里 verify 直接超时")
        self.assertNotIn("dave", markdown)
        saved = bug.save(markdown, self.project.user)
        self.assertTrue(Path(saved["path"]).is_file())
        self.assertIn("issues/new", saved["link"])

    def test_submit_needs_the_users_words(self):
        from fstar.core.models import DomainError
        report = bug.collect(self.project.store)
        markdown = bug.render(report, "x")
        with self.assertRaises(DomainError) as caught:
            bug.submit(markdown, quote="  ")
        self.assertEqual("quote_required", caught.exception.code)

    def test_submit_uses_gh_and_returns_the_url(self):
        calls = []

        def fake_runner(args, **kwargs):
            calls.append(args)

            class R:
                returncode = 0
                stdout = "https://github.com/zyf3313/fstar-workflow/issues/7\n"
                stderr = ""
            return R()

        report = bug.collect(self.project.store)
        result = bug.submit(bug.render(report, "现象"), quote="可以提交", runner=fake_runner)
        self.assertTrue(result["submitted"])
        self.assertEqual(["gh", "issue", "create"], calls[0][:3])


if __name__ == "__main__":
    unittest.main()
