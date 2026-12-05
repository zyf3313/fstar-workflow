"""Acceptance commands: run them, record them, judge them (design 5.10, ADR-004).

Each acceptance criterion is one line in prd.md:

    - A-001 结果 → `command`
    - A-002 结果 → api: `command`        (multi-repo)
    - A-003 结果 → 由你判断               (judged by the user)

A run passes when every command exits 0. A recorded pass stops counting as
soon as the files changed since the run's base differ from what was run.
"""
from __future__ import annotations

import re
import subprocess
import time
from pathlib import Path
from typing import Callable, Dict, List, Optional

from . import gitinfo
from .fingerprint import section
from .models import DomainError, now_iso

MANUAL = "由你判断"
TAIL = 2000
_LINE = re.compile(r"^\s*-\s+(?P<id>[A-Z]+-\d+)\s+(?P<result>.+?)\s*→\s*(?P<target>.+?)\s*$")
_REPO_CMD = re.compile(r"^(?P<repo>[A-Za-z0-9_-]+):\s*`(?P<cmd>[^`]+)`$")
_CMD = re.compile(r"^`(?P<cmd>[^`]+)`$")


def parse_criteria(text: str) -> List[dict]:
    """Criteria lines of a ``## 验收标准`` body (or a whole prd.md)."""
    body = section(text, "验收标准")
    body = text if body is None else body
    found, seen = [], set()
    for line in body.splitlines():
        match = _LINE.match(line)
        if not match:
            continue
        cid, target = match.group("id"), match.group("target").strip()
        if cid in seen:
            raise DomainError("duplicate_criterion", "Acceptance criterion id appears twice", {"id": cid})
        seen.add(cid)
        entry = {"id": cid, "result": match.group("result").strip(), "repo": None, "command": None, "manual": False}
        if target == MANUAL:
            entry["manual"] = True
        elif _REPO_CMD.match(target):
            hit = _REPO_CMD.match(target)
            entry["repo"], entry["command"] = hit.group("repo"), hit.group("cmd")
        elif _CMD.match(target):
            entry["command"] = _CMD.match(target).group("cmd")
        else:
            raise DomainError("invalid_criterion", "A criterion ends with `command`, repo: `command` or 由你判断",
                              {"id": cid, "line": line.strip()})
        found.append(entry)
    return found


def criteria_ids(prd: Path) -> List[str]:
    try:
        return [c["id"] for c in parse_criteria(prd.read_text(encoding="utf-8"))]
    except OSError:
        return []


def run_command(command: str, cwd: Path, timeout: int) -> dict:
    started = time.monotonic()
    try:
        result = subprocess.run(["/bin/sh", "-c", command], cwd=str(cwd), capture_output=True,
                                text=True, timeout=timeout)
        code, output = result.returncode, (result.stdout or "") + (result.stderr or "")
    except subprocess.TimeoutExpired as exc:
        code = 124
        output = ((exc.stdout or b"").decode("utf-8", "replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")) + "\n[timeout after %ss]" % timeout
    except OSError as exc:
        code, output = 127, str(exc)
    return {"exit": code, "ms": int((time.monotonic() - started) * 1000), "tail": output[-TAIL:]}


def _repo_roots(task: dict, project_root: Path) -> Dict[Optional[str], Path]:
    roots: Dict[Optional[str], Path] = {None: project_root}
    for repo in task.get("repos") or []:
        roots[repo["name"]] = Path(repo["path"]).expanduser()
    return roots


def _bases(roots: Dict[Optional[str], Path]) -> Dict[str, str]:
    bases = {}
    for name, root in roots.items():
        head = (gitinfo.git(["rev-parse", "HEAD"], root) or "").strip()
        if head:
            bases[name or ""] = head
    return bases


def _digests(roots: Dict[Optional[str], Path], bases: Dict[str, str], exclude: Dict[Optional[str], List[str]]) -> Dict[str, str]:
    result = {}
    for name, root in roots.items():
        base = bases.get(name or "")
        if base:
            result[name or ""] = gitinfo.content_digest(root, base, exclude=exclude.get(name, []))
    return result


def _exclusions(task_dir: Optional[Path], project_root: Path) -> Dict[Optional[str], List[str]]:
    """Task documents never count as code changes for verification freshness."""
    if task_dir is None:
        return {}
    excluded = []
    inside = gitinfo.relative_inside(task_dir, project_root)
    if inside:
        excluded.append(inside)
    # Sibling subtasks and the parent write their own task.json during
    # accept; none of the data root counts as product code.
    for parent in Path(task_dir).resolve().parents:
        if parent.name == "tasks":
            data_root = gitinfo.relative_inside(parent.parent, project_root)
            if data_root:
                excluded.append(data_root)
            break
    return {None: excluded} if excluded else {}


def run(holder: dict, criteria: List[dict], *, project_root: Path, timeout: int,
        task_dir: Optional[Path] = None, only: Optional[List[str]] = None,
        baseline: bool = False, runner: Callable = run_command, now: Optional[str] = None) -> dict:
    """Run the criteria commands and record the outcome on ``holder`` (task or mode state)."""
    if not criteria:
        raise DomainError("no_criteria", "There are no acceptance criteria to run", status=3)
    roots = _repo_roots(holder, project_root)
    unknown = sorted({c["repo"] for c in criteria if c["repo"] and c["repo"] not in roots})
    if unknown:
        raise DomainError("unknown_repo", "A criterion names a repo the task does not declare", {"repos": unknown}, status=3)
    selected = [c for c in criteria if not c["manual"] and (not only or c["id"] in only)]
    if only and not selected:
        raise DomainError("no_matching_criterion", "No runnable criterion matches --only", {"only": only})
    results = []
    for criterion in selected:
        outcome = runner(criterion["command"], roots[criterion["repo"]], timeout)
        results.append({"id": criterion["id"], "repo": criterion["repo"] or "", "command": criterion["command"], **outcome})
    stamp = now or now_iso()
    previous = holder.get("verify") or {}
    if baseline:
        failed = [r["id"] for r in results if r["exit"] != 0]
        if not failed:
            raise DomainError("baseline_not_red", "The regression check passes before the fix, so it does not reproduce the problem",
                              {"results": [{"id": r["id"], "exit": r["exit"]} for r in results]}, status=3)
        record = dict(previous) if previous else {"results": []}
        record["baseline"] = {"at": stamp, "failed": failed}
        record.setdefault("at", stamp)
        holder["verify"] = record
        return {"baseline": True, "failed": failed, "results": results}
    merged = {r["id"]: r for r in (previous.get("results") or [])} if only else {}
    merged.update({r["id"]: r for r in results})
    bases = _bases(roots)
    record = {
        "at": stamp,
        "results": [merged[c["id"]] for c in criteria if c["id"] in merged],
        "manual": [c["id"] for c in criteria if c["manual"]],
        "bases": bases,
        "digests": _digests(roots, bases, _exclusions(task_dir, project_root)),
    }
    if previous.get("baseline"):
        record["baseline"] = previous["baseline"]
    holder["verify"] = record
    failed = [r["id"] for r in record["results"] if r["exit"] != 0]
    return {"passed": not failed and len(record["results"]) == len([c for c in criteria if not c["manual"]]),
            "failed": failed, "results": results}


def state(holder: dict, criteria: List[dict], *, project_root: Path, task_dir: Optional[Path] = None) -> dict:
    """Whether the recorded run still proves every runnable criterion."""
    record = holder.get("verify") or {}
    if not record.get("results"):
        return {"passed": False, "reason": "not_run"}
    by_id = {r["id"]: r for r in record["results"]}
    runnable = [c for c in criteria if not c["manual"]]
    missing = [c["id"] for c in runnable if c["id"] not in by_id or by_id[c["id"]].get("command") != c["command"]]
    if missing:
        return {"passed": False, "reason": "criteria_changed", "failed": missing}
    failed = [c["id"] for c in runnable if by_id[c["id"]]["exit"] != 0]
    if failed:
        return {"passed": False, "reason": "failed", "failed": failed}
    roots = _repo_roots(holder, project_root)
    current = _digests(roots, record.get("bases") or {}, _exclusions(task_dir, project_root))
    if current != (record.get("digests") or {}):
        return {"passed": False, "reason": "changed_since_run"}
    return {"passed": True, "manual": record.get("manual") or []}
