"""A-022: entries load by trigger, paths, phases and agents; bad fields are refused."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from fstar.core import knowledge
from fstar.core.models import DomainError


def entry(directory: Path, name: str, front: str, body: str = "正文") -> None:
    directory.mkdir(parents=True, exist_ok=True)
    (directory / ("%s.md" % name)).write_text("---\n%s\nsource: \"用户原话\"\n---\n\n%s\n" % (front, body), encoding="utf-8")


class RuleLoadingTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.user = Path(self.tmp.name) / "user"
        entry(self.user, "no-main", "trigger: always")
        entry(self.user, "api-style", "trigger: auto\ndescription: 写接口时的约定")
        entry(self.user, "java", "trigger: path\npaths: \"**/*.java\"")
        entry(self.user, "secret", "trigger: manual")
        entry(self.user, "work-only", "trigger: always\nphases: work")
        entry(self.user, "check-only", "trigger: always\nagents: fstar-check")

    def names(self, result, key):
        return sorted(e.name for e in result[key])

    def test_triggers(self):
        result = knowledge.load(self.user, None, phase="clarify", touched=["src/A.java"])
        self.assertEqual(self.names(result, "always"), ["no-main"])
        self.assertEqual(self.names(result, "auto"), ["api-style"])
        self.assertEqual(self.names(result, "path"), ["java"])

    def test_path_entry_needs_a_match(self):
        result = knowledge.load(self.user, None, phase="clarify", touched=["src/a.py"])
        self.assertEqual(result["path"], [])

    def test_phase_and_agent_filters(self):
        work = knowledge.load(self.user, None, phase="work")
        self.assertIn("work-only", self.names(work, "always"))
        check = knowledge.load(self.user, None, phase="clarify", agent="fstar-check")
        self.assertIn("check-only", self.names(check, "always"))
        self.assertNotIn("check-only", self.names(knowledge.load(self.user, None, phase="clarify"), "always"))

    def test_invalid_fields_refused(self):
        for front in ("trigger: sometimes", "trigger: auto", "trigger: path", "trigger: always\nphases: review",
                      "trigger: always\ncolor: red"):
            bad = Path(self.tmp.name) / ("bad-%d" % abs(hash(front)))
            entry(bad, "x", front)
            with self.assertRaises(DomainError):
                knowledge.entries(bad, None)

    def test_source_required(self):
        bad = Path(self.tmp.name) / "nosource"
        bad.mkdir()
        (bad / "x.md").write_text("---\ntrigger: always\n---\n\n正文\n", encoding="utf-8")
        with self.assertRaises(DomainError):
            knowledge.entries(bad, None)
