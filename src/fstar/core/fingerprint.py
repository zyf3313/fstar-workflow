"""Section fingerprints: what a confirmation is bound to (design 6.10).

A confirmation records the fingerprint of the part of the file the user
approved. The execution record never participates, so appending to it cannot
invalidate an earlier approval; editing the requirements or the acceptance
criteria does.
"""
from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Iterable, Optional

EXECUTION_HEADING = "执行记录"
_H2 = re.compile(r"^##\s+(.+?)\s*$")
_TEST_MODULE = re.compile(r"tests[./]([A-Za-z0-9_]+)")
_NODE_TEST = re.compile(r"node\s+--test\s+(\S+)")


def section(text: str, heading: str) -> Optional[str]:
    """The body of one ``## heading`` section, without the heading line."""
    lines = text.splitlines()
    start = None
    for index, line in enumerate(lines):
        match = _H2.match(line)
        if match and match.group(1).strip() == heading:
            start = index + 1
            break
    if start is None:
        return None
    end = len(lines)
    for index in range(start, len(lines)):
        if _H2.match(lines[index]):
            end = index
            break
    body = "\n".join(line.rstrip() for line in lines[start:end]).strip("\n")
    return body


def digest(payload: str) -> str:
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def section_fingerprint(path: Path, heading: str) -> Optional[str]:
    if heading == EXECUTION_HEADING:
        return None  # never bound: the record grows after approval
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return None
    body = section(text, heading)
    return None if body is None else digest(body)


def commands_in(criteria_text: str) -> list:
    """Command strings of ``- A-NNN result → `command``` lines."""
    found = []
    for line in criteria_text.splitlines():
        if "→" not in line:
            continue
        tail = line.split("→", 1)[1].strip()
        match = re.match(r"^`([^`]+)`\s*$", tail) or re.match(r"^[A-Za-z0-9_-]+:\s*`([^`]+)`\s*$", tail)
        if match:
            found.append(match.group(1))
    return found


def test_files(command: str, project_root: Path) -> list:
    """Test files a command can be seen to run; unrecognised ones are ignored."""
    paths = []
    for module in _TEST_MODULE.findall(command):
        candidate = project_root / "tests" / (module.replace(".", "/") + ".py")
        if candidate.is_file():
            paths.append(candidate)
    for raw in _NODE_TEST.findall(command):
        candidate = (project_root / raw).resolve()
        if candidate.is_file():
            paths.append(candidate)
    return paths


def criteria_fingerprint(path: Path, project_root: Path) -> Optional[str]:
    """Acceptance criteria heading plus the commands and test files it names."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return None
    body = section(text, "验收标准")
    if body is None:
        return None
    parts = [body]
    for command in commands_in(body):
        parts.append(command)
        for test in test_files(command, project_root):
            try:
                parts.append(digest(test.read_text(encoding="utf-8")))
            except OSError:
                parts.append("missing")
    return digest("\n".join(parts))


def headings(text: str) -> Iterable[str]:
    for line in text.splitlines():
        match = _H2.match(line)
        if match:
            yield match.group(1).strip()
