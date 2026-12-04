"""Bundled skill inventory: 6 skills, 3 role cards (design 5.20, A-017).

The 0.14 content machinery is gone; validation here only checks the
published layout so the installer (S14) and the package test (A-032) share
one source of truth.
"""
from __future__ import annotations

import re
from pathlib import Path

SKILLS = ("clarify", "plan", "work", "archive", "create", "bug")
ROLES = ("research", "check", "implement")
MAX_SKILL_BYTES = 3072
_FRONTMATTER = re.compile(r"\A---\nname:\s*(\S+)\ndescription:\s*(.+?)\n---\n", re.S)


def validate_resources(root: Path) -> list:
    """Check the resolved resource root; returns a list of problems."""
    problems = []
    for name in SKILLS:
        skill = root / "skills" / "resources" / ("fstar-%s" % name) / "SKILL.md"
        if not skill.is_file():
            problems.append("missing skill: %s" % skill)
            continue
        size = skill.stat().st_size
        if size > MAX_SKILL_BYTES:
            problems.append("skill too large (%d > %d): %s" % (size, MAX_SKILL_BYTES, skill))
        match = _FRONTMATTER.match(skill.read_text(encoding="utf-8"))
        if not match or match.group(1) != "fstar-%s" % name:
            problems.append("bad frontmatter: %s" % skill)
    extra = sorted(p.name for p in (root / "skills" / "resources").glob("fstar-*")
                   if p.is_dir() and p.name[6:] not in SKILLS) if (root / "skills").is_dir() else []
    if extra:
        problems.append("unexpected skills: %s" % ", ".join(extra))
    if not (root / "skills" / "resources").is_dir():
        problems.append("missing skills/resources directory")
    for name in ROLES:
        card = root / "agents" / "resources" / ("fstar-%s.md" % name)
        if not card.is_file():
            problems.append("missing role card: %s" % card)
    extra_roles = sorted(p.name for p in (root / "agents" / "resources").glob("fstar-*.md")
                         if p.name[6:-3] not in ROLES) if (root / "agents").is_dir() else []
    if extra_roles:
        problems.append("unexpected role cards: %s" % ", ".join(extra_roles))
    return problems
