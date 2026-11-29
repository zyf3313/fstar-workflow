"""fstar skills registry: bundled skill inventory and resource validation.

Moved from fstar.core.content as part of the package restructure (design
§2.3): validation logic lives in the same package as the data it validates
(the SKILL.md files under fstar/skills/resources). ROLES lives in
``fstar.agents``; templates and references remain in the package's
``resources/`` directory (pure assets, design §2.4).

The validator checks a *resolved resource root* (a user-side version cache or
the bundled copy), whose layout is the published cache contract:
``skills/fstar-*/SKILL.md``, ``agents/fstar-*.md``, ``templates/**``,
``references/*`` and ``runtime/*.md`` (design §2.7: source-side moves do not
change cache destinations).
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Sequence, Tuple

from ..core.content import ContentError, Diagnostic, load_mapping, extract_artifact
from ..agents import ROLES

SKILLS = ("init", "clarify", "plan", "execute", "check", "continue", "archive", "learn", "debug", "help")
TEMPLATES = (
    "task/plan.md", "task/clarify.md", "task/research.md", "task/check.md", "task/criteria.md",
    "scenarios/software/prd.md", "scenarios/software/design.md",
    "knowledge/rule.md", "knowledge/memory.md", "knowledge/spec.md", "entry/user-index.md", "entry/project-index.md",
)
REFERENCES = ("knowledge-format.md", "document-checklist.md", "technical-design-profiles.md")
PLACEHOLDER = re.compile(r"\{\{([^{}\r\n]*)\}\}")
ALLOWED_PLACEHOLDERS = re.compile(r"<!--\s*Allowed placeholders:\s*(.*?)\s*-->")
SNAKE_CASE = re.compile(r"^[a-z][a-z0-9_]*$")


def _frontmatter(text: str):
    if not text.startswith("---\n"):
        return {}, 1
    end = text.find("\n---\n", 4)
    if end < 0:
        return {}, 1
    values = {}
    for number, line in enumerate(text[4:end].splitlines(), 2):
        if ":" not in line:
            return {}, number
        key, value = line.split(":", 1)
        if key.strip() in values:
            return {}, number
        values[key.strip()] = value.strip().strip('"')
    return values, 0


def validate_links(resource_root: Path, paths: Sequence[Path]) -> Sequence[Diagnostic]:
    diagnostics = []
    root = resource_root.resolve()
    pattern = re.compile(r"\[[^]]*\]\(([^)]+)\)")
    for path in paths:
        text = path.read_text(encoding="utf-8")
        for match in pattern.finditer(text):
            target = match.group(1).split("#", 1)[0]
            if not target or "://" in target:
                continue
            candidate = (path.parent / target).resolve(strict=False)
            try:
                candidate.relative_to(root)
            except ValueError:
                diagnostics.append(_diag("LINK_OUTSIDE_ROOT", str(path), text, match.start(), "Link escapes resource root"))
                continue
            if not candidate.is_file():
                diagnostics.append(_diag("LINK_MISSING", str(path), text, match.start(), "Linked resource does not exist"))
    return tuple(diagnostics)


def _diag(code: str, path: str, text: str, offset: int, message: str) -> Diagnostic:
    return Diagnostic(code, path, text.count("\n", 0, max(offset, 0)) + 1, message)


def _placeholder_diagnostics(path: Path, text: str) -> Sequence[Diagnostic]:
    used = PLACEHOLDER.findall(text)
    if not used:
        return ()
    diagnostics = []
    for name in sorted(set(used)):
        if not SNAKE_CASE.match(name):
            diagnostics.append(Diagnostic("PLACEHOLDER_FORMAT", str(path), 1,
                                          "Placeholders must use {{snake_case_name}}: {{%s}}" % name))
    declaration = ALLOWED_PLACEHOLDERS.search(text)
    if not declaration:
        diagnostics.append(Diagnostic("PLACEHOLDER_DECLARATION", str(path), 1,
                                      "Template must declare its allowed placeholders in a leading comment"))
        return tuple(diagnostics)
    declared = set(PLACEHOLDER.findall(declaration.group(1)))
    for name in sorted(set(used) - declared):
        diagnostics.append(Diagnostic("PLACEHOLDER_UNDECLARED", str(path), 1,
                                      "Placeholder is not declared as allowed: {{%s}}" % name))
    return tuple(diagnostics)


def _mapping_diagnostics(root: Path) -> Sequence[Diagnostic]:
    diagnostics = []
    for path in sorted((root / "templates").rglob("*.mapping.yaml")):
        try:
            mapping = load_mapping(path)
        except ContentError as exc:
            diagnostics.append(Diagnostic(exc.code, str(exc.path or path), exc.line, exc.message))
            continue
        template = path.with_name(path.name[:-len(".mapping.yaml")] + ".md")
        if not template.is_file():
            continue
        extraction = extract_artifact(template.read_text(encoding="utf-8"), mapping, artifact=str(template))
        diagnostics.extend(extraction.diagnostics)
    return tuple(diagnostics)


def validate_resources(resource_root: Path, *, roles: Sequence[str] = ROLES) -> Sequence[Diagnostic]:
    diagnostics = []
    root = resource_root
    expected_skills = {root / "skills" / ("fstar-%s" % name) / "SKILL.md" for name in SKILLS}
    expected_roles = {root / "agents" / ("fstar-%s.md" % name) for name in roles}
    expected_templates = {root / "templates" / value for value in TEMPLATES}
    actual_skills = set((root / "skills").glob("*/SKILL.md")) if (root / "skills").exists() else set()
    actual_roles = set((root / "agents").glob("fstar-*.md")) if (root / "agents").exists() else set()
    actual_templates = {path for path in (root / "templates").rglob("*.md")} if (root / "templates").exists() else set()
    for path in sorted((expected_skills | expected_roles | expected_templates) - (actual_skills | actual_roles | actual_templates)):
        diagnostics.append(Diagnostic("RESOURCE_MISSING", str(path), 1, "Required resource is missing"))
    for path in sorted((actual_skills - expected_skills) | (actual_roles - expected_roles) | (actual_templates - expected_templates)):
        diagnostics.append(Diagnostic("RESOURCE_EXTRA", str(path), 1, "Unexpected resource in fixed inventory"))
    required_single = (root / "runtime" / "routing.md",) + tuple(root / "references" / name for name in REFERENCES)
    for path in required_single:
        if not path.is_file():
            diagnostics.append(Diagnostic("RESOURCE_MISSING", str(path), 1, "Required resource is missing"))
    descriptions = []
    for path in sorted(actual_skills | actual_roles):
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeError) as exc:
            diagnostics.append(Diagnostic("RESOURCE_READ", str(path), 1, str(exc)))
            continue
        front, line = _frontmatter(text)
        if line or not front.get("name") or not front.get("description"):
            diagnostics.append(Diagnostic("FRONTMATTER", str(path), line or 1, "name and description simple frontmatter are required"))
            continue
        if path in actual_skills and front["name"] != path.parent.name:
            diagnostics.append(Diagnostic("NAME_MISMATCH", str(path), 2, "Skill name must match its directory"))
        if path in actual_skills:
            descriptions.append(front["description"])
            if len(front["description"]) > 200:
                diagnostics.append(Diagnostic("DESCRIPTION_LIMIT", str(path), 3, "Skill description exceeds 200 characters"))
    if sum(map(len, descriptions)) > 2400:
        diagnostics.append(Diagnostic("DESCRIPTION_TOTAL", str(root / "skills"), 1, "Skill descriptions exceed 2400 characters"))
    text_paths = sorted(path for path in root.rglob("*.md") if path.is_file())
    diagnostics.extend(validate_links(root, text_paths))
    for path in sorted(actual_templates):
        diagnostics.extend(_placeholder_diagnostics(path, path.read_text(encoding="utf-8")))
    diagnostics.extend(_mapping_diagnostics(root))
    return tuple(diagnostics)
