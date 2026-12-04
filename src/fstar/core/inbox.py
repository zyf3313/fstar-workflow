"""Knowledge candidates (design 5.12, C-093, C-097).

During a conversation the AI only records a candidate: one line with the
date, the task, the user's words and what was happening. Candidates are
turned into knowledge at archive time, with the user's confirmation.
"""
from __future__ import annotations

import re
from datetime import date
from pathlib import Path
from typing import List, Optional

from .models import DomainError

_LINE = re.compile(r"^- \d{4}-\d{2}-\d{2} · ")


def _path(user_root: Path, project: Optional[str], everywhere: bool) -> Path:
    name = "_all" if everywhere else (project or "_none")
    if not re.fullmatch(r"[A-Za-z0-9._-]+", name):
        raise DomainError("invalid_project_name", "Project name is not a safe file name", {"project": name})
    return user_root / "inbox" / ("%s.md" % name)


def add(user_root: Path, *, quote: str, project: Optional[str], task: Optional[str] = None,
        scene: str = "", everywhere: bool = False, today: Optional[str] = None) -> str:
    text = (quote or "").strip().replace("\n", " ")
    if not text:
        raise DomainError("quote_required", "A candidate records the user's own words", status=3)
    path = _path(user_root, project, everywhere)
    path.parent.mkdir(parents=True, exist_ok=True)
    line = '- %s · 任务 %s · 原话："%s" · 场景：%s' % (today or date.today().isoformat(), task or "-",
                                                     text, (scene or "-").replace("\n", " "))
    with path.open("a", encoding="utf-8") as stream:
        stream.write(line + "\n")
    return line


def items(user_root: Path, *, project: Optional[str], include_all: bool = True) -> List[dict]:
    found = []
    sources = [(_path(user_root, project, False), False)]
    if include_all:
        sources.append((_path(user_root, None, True), True))
    for path, everywhere in sources:
        if not path.is_file():
            continue
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            if _LINE.match(line):
                found.append({"file": str(path), "line": number, "text": line, "all": everywhere})
    return found


def remove(user_root: Path, *, project: Optional[str], line: int, everywhere: bool = False) -> str:
    path = _path(user_root, project, everywhere)
    if not path.is_file():
        raise DomainError("candidate_missing", "There are no candidates here", {"file": str(path)})
    lines = path.read_text(encoding="utf-8").splitlines()
    if line < 1 or line > len(lines) or not _LINE.match(lines[line - 1]):
        raise DomainError("candidate_missing", "No candidate on that line", {"file": str(path), "line": line})
    removed = lines.pop(line - 1)
    path.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
    return removed


def has_open(user_root: Path, project: Optional[str]) -> bool:
    """Only this project's candidates gate its archive; _all.md never does."""
    return bool(items(user_root, project=project, include_all=False))
