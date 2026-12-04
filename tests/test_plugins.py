"""A-019: PLUGIN.md cards parse, detect read-only, hint per phase, and scripts need trust."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from fstar.core.models import DomainError
from fstar.plugins import cards

CARD = """---
name: codegraph
description: 代码知识图谱
cli: codegraph --version
mcp: codegraph
phases: clarify,plan
install: https://example.invalid/codegraph
---

## clarify
查代码结构先用 codegraph_explore。

## plan
改动前用 codegraph_impact 看影响面。
"""


def write(directory: Path, name: str, text: str) -> Path:
    path = directory / name / "PLUGIN.md"
    path.parent.mkdir(parents=True)
    path.write_text(text, encoding="utf-8")
    return path


class PluginTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name)
        self.user, self.project, self.home = base / "user", base / "project", base / "home"
        write(self.user, "codegraph", CARD)

    def test_parse(self):
        card = cards.load_cards(None, self.user)["codegraph"]
        self.assertEqual(card.phases(), ["clarify", "plan"])
        self.assertIn("codegraph_explore", card.sections["clarify"])

    def test_invalid_cards(self):
        for bad in ("---\nname: x\n---\n", "---\nname: x\ndescription: d\n---\n",
                    "---\nname: x\ndescription: d\ncli: x\nphases: review\n---\n",
                    "---\nname: x\ndescription: d\ncli: x\ncolor: red\n---\n"):
            with self.assertRaises(DomainError):
                cards.parse_card(bad, Path("PLUGIN.md"))

    def test_project_card_overrides_user(self):
        write(self.project, "codegraph", CARD.replace("代码知识图谱", "项目版"))
        loaded = cards.load_cards(self.project, self.user)
        self.assertEqual((loaded["codegraph"].meta["description"], loaded["codegraph"].level), ("项目版", "project"))

    def test_any_form_counts_as_installed(self):
        card = cards.load_cards(None, self.user)["codegraph"]
        self.assertEqual(cards.detect(card, home=self.home, cli=lambda c: False, mcp=lambda n: True)["via"], ["mcp"])
        self.assertFalse(cards.detect(card, home=self.home, cli=lambda c: False, mcp=lambda n: False)["installed"])

    def test_mcp_detected_from_config_with_gateway_prefix(self):
        self.home.mkdir()
        (self.home / ".claude.json").write_text('{"mcpServers": {"magpie__codegraph": {}}}', encoding="utf-8")
        card = cards.load_cards(None, self.user)["codegraph"]
        self.assertEqual(cards.detect(card, home=self.home, cli=lambda c: False)["via"], ["mcp"])

    def test_skill_detected_from_directory(self):
        card = cards.parse_card("---\nname: g\ndescription: d\nskill: grill-me\nphases: clarify\n---\n\n## clarify\n先追问。\n", Path("PLUGIN.md"))
        (self.home / ".claude" / "skills" / "grill-me").mkdir(parents=True)
        (self.home / ".claude" / "skills" / "grill-me" / "SKILL.md").write_text("x", encoding="utf-8")
        self.assertTrue(cards.detect(card, home=self.home, cli=lambda c: False)["installed"])

    def test_hints_only_for_installed_and_phase(self):
        loaded = cards.load_cards(None, self.user)
        cache = Path(self.tmp.name) / "plugins.json"
        results = cards.installed(loaded, cache, detector=lambda c: {"name": c.name, "installed": True, "via": ["cli"], "level": c.level})
        self.assertEqual([h["name"] for h in cards.phase_hints(loaded, results, "clarify")], ["codegraph"])
        self.assertEqual(cards.phase_hints(loaded, results, "work"), [])
        self.assertEqual(cards.phase_hints(loaded, {"codegraph": {"installed": False}}, "clarify"), [])
        self.assertTrue(cache.is_file())
        again = cards.installed(loaded, cache, detector=lambda c: self.fail("should use cache"))
        self.assertTrue(again["codegraph"]["installed"])

    def test_scripts_need_trust_and_refingerprint(self):
        card = cards.load_cards(None, self.user)["codegraph"]
        scripts = card.directory / "scripts"
        scripts.mkdir()
        script = scripts / "check.sh"
        script.write_text("#!/bin/sh\necho ok\n", encoding="utf-8")
        script.chmod(0o755)
        trust = Path(self.tmp.name) / "trust.json"
        with self.assertRaises(DomainError) as caught:
            cards.run_script(card, "check.sh", trust_path=trust)
        self.assertEqual(caught.exception.code, "plugin_script_untrusted")
        cards.trust_script(card, "check.sh", quote="可以运行", trust_path=trust)
        self.assertTrue(cards.run_script(card, "check.sh", trust_path=trust)["ok"])
        script.write_text("#!/bin/sh\necho changed\n", encoding="utf-8")
        with self.assertRaises(DomainError) as caught:
            cards.run_script(card, "check.sh", trust_path=trust)
        self.assertEqual(caught.exception.code, "plugin_script_changed")

    def test_script_timeout_degrades(self):
        card = cards.load_cards(None, self.user)["codegraph"]
        (card.directory / "scripts").mkdir()
        slow = card.directory / "scripts" / "slow.sh"
        slow.write_text("#!/bin/sh\nsleep 5\n", encoding="utf-8")
        slow.chmod(0o755)
        trust = Path(self.tmp.name) / "trust.json"
        cards.trust_script(card, "slow.sh", quote="可以", trust_path=trust)
        self.assertEqual(cards.run_script(card, "slow.sh", trust_path=trust, timeout=1)["reason"], "timeout")

    def test_script_outside_scripts_refused(self):
        card = cards.load_cards(None, self.user)["codegraph"]
        (card.directory / "scripts").mkdir()
        with self.assertRaises(DomainError):
            cards.trust_script(card, "../PLUGIN.md", quote="可以", trust_path=Path(self.tmp.name) / "t.json")
