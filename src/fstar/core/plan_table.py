"""plan.md step annotations (design 6.5, C-177).

Each step heading is preceded by one machine-readable comment:

    <!-- fstar:step id=S04 kind=item parallel=yes covers=A-001,A-002 files=src/a.py depends=S03 -->

Everything else in plan.md is prose for people and the AI.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import List

from .models import DomainError, valid_name

_STEP = re.compile(r"<!--\s*fstar:step\s+(?P<body>.*?)\s*-->")
_ID = re.compile(r"^S\d{2,}$")
KEYS = {"id", "kind", "parallel", "covers", "files", "depends", "name"}


def _list(value: str) -> List[str]:
    return [] if value in ("", "-") else [part for part in value.split(",") if part]


def parse(text: str) -> List[dict]:
    steps = []
    for match in _STEP.finditer(text):
        fields = {}
        for token in match.group("body").split():
            if "=" not in token:
                raise DomainError("invalid_plan_step", "A step annotation is written as key=value", {"token": token})
            key, value = token.split("=", 1)
            if key not in KEYS:
                raise DomainError("invalid_plan_step", "Unknown key in a step annotation", {"key": key})
            fields[key] = value
        for key in ("id", "kind", "parallel", "covers", "files", "depends"):
            if key not in fields:
                raise DomainError("invalid_plan_step", "A step annotation is missing %s" % key, {"step": fields.get("id")})
        if not _ID.match(fields["id"]):
            raise DomainError("invalid_plan_step", "Step id is S followed by digits", {"id": fields["id"]})
        if fields["kind"] not in ("item", "subtask") or fields["parallel"] not in ("yes", "no"):
            raise DomainError("invalid_plan_step", "kind is item|subtask and parallel is yes|no", {"step": fields["id"]})
        name = fields.get("name") or fields["id"].lower()
        if fields["kind"] == "subtask" and not valid_name(name):
            raise DomainError("invalid_plan_step", "Subtask name is not a safe directory name", {"step": fields["id"], "name": name})
        steps.append({"id": fields["id"], "kind": fields["kind"], "parallel": fields["parallel"] == "yes",
                      "covers": _list(fields["covers"]), "files": _list(fields["files"]),
                      "depends": _list(fields["depends"]), "name": name})
    return steps


def load(plan_path: Path) -> List[dict]:
    try:
        return parse(plan_path.read_text(encoding="utf-8"))
    except OSError:
        return []


def problems(steps: List[dict], criteria: List[str]) -> List[dict]:
    """Coverage, reference and cycle problems, each with what to fix."""
    found: List[dict] = []
    ids = [s["id"] for s in steps]
    duplicates = sorted({i for i in ids if ids.count(i) > 1})
    if duplicates:
        found.append({"check": "plan_table", "reason": "duplicate_step", "steps": duplicates})
    known = set(criteria)
    unknown = sorted({c for s in steps for c in s["covers"] if c not in known})
    if unknown:
        found.append({"check": "plan_table", "reason": "unknown_criteria", "criteria": unknown})
    covered = {c for s in steps for c in s["covers"]}
    uncovered = [c for c in criteria if c not in covered]
    if uncovered:
        found.append({"check": "plan_table", "reason": "uncovered_criteria", "criteria": uncovered})
    graph = {s["id"]: s["depends"] for s in steps}
    missing = sorted({d for deps in graph.values() for d in deps if d not in graph})
    if missing:
        found.append({"check": "plan_table", "reason": "unknown_dependency", "steps": missing})
    state, cycle = {}, []

    def visit(node, trail):
        if state.get(node) == 1:
            cycle.extend(trail[trail.index(node):] + [node])
            return True
        if state.get(node) == 2 or node not in graph:
            return False
        state[node] = 1
        for dep in graph[node]:
            if visit(dep, trail + [node]):
                return True
        state[node] = 2
        return False

    for node in graph:
        if not cycle and visit(node, []):
            break
    if cycle:
        found.append({"check": "plan_table", "reason": "dependency_cycle", "steps": cycle})
    names = [s["name"] for s in steps if s["kind"] == "subtask"]
    clashes = sorted({n for n in names if names.count(n) > 1})
    if clashes:
        found.append({"check": "plan_table", "reason": "duplicate_subtask_name", "names": clashes})
    return found


def step_for_path(steps: List[dict], step_id: str) -> dict:
    for step in steps:
        if step["id"] == step_id:
            return step
    raise DomainError("unknown_step", "No such step in plan.md", {"step": step_id})
