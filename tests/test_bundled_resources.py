"""A-017: exactly 3 role cards and 6 skills, each skill at most 3 KB."""
from __future__ import annotations

import unittest
from pathlib import Path

from fstar.skills.registry import MAX_SKILL_BYTES, ROLES, SKILLS, validate_resources

ROOT = Path(__file__).resolve().parents[1] / "src" / "fstar"


class BundledResourceTests(unittest.TestCase):
    def test_inventory_is_exactly_three_roles_and_six_skills(self):
        self.assertEqual(("clarify", "plan", "work", "archive", "create", "bug"), SKILLS)
        self.assertEqual(("research", "check", "implement"), ROLES)

    def test_bundled_layout_validates(self):
        problems = validate_resources(ROOT)
        self.assertEqual([], problems)

    def test_every_skill_under_3kb_and_names_its_use(self):
        for name in SKILLS:
            skill = ROOT / "skills" / "resources" / ("fstar-%s" % name) / "SKILL.md"
            self.assertLessEqual(skill.stat().st_size, MAX_SKILL_BYTES, name)
            text = skill.read_text(encoding="utf-8")
            self.assertIn("description:", text, name)

    def test_check_card_requires_the_review_line(self):
        card = (ROOT / "agents" / "resources" / "fstar-check.md").read_text(encoding="utf-8")
        self.assertIn("FSTAR-REVIEW", card)

    def test_merged_skills_and_roles_are_gone(self):
        for gone in ("fstar-continue", "fstar-debug", "fstar-execute", "fstar-help",
                     "fstar-init", "fstar-learn", "fstar-check"):
            self.assertFalse((ROOT / "skills" / "resources" / gone).exists(), gone)
        for gone in ("fstar-editor.md", "fstar-learn.md", "fstar-steward.md"):
            self.assertFalse((ROOT / "agents" / "resources" / gone).exists(), gone)


if __name__ == "__main__":
    unittest.main()
