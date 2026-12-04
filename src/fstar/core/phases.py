"""Phase engine: exit checks, next and return (design 5.4, ADR-001).

The phase of a task changes only here. `next` runs every exit check of the
current phase and either advances one step or reports all problems at once;
`return_to` moves back with the user's words and marks later confirmations
stale. Hooks never change phases.
"""
from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Callable, List, Optional

from . import confirm
from .fingerprint import section
from .models import (MODE_PHASES, PHASE_ORDER, SUBTASK_PHASES, DomainError,
                     event, now_iso, transition)

BLOCKING_MARK = "**阻塞：**"


def sequence(task: dict, subtask: bool) -> tuple:
    return (SUBTASK_PHASES if subtask else MODE_PHASES)[task["mode"]]


def clarify_items(task: dict) -> List[str]:
    first = "prd.诊断" if task["mode"] == "fix" else "prd.需求"
    return [first, "prd.验收标准"]


def plan_items(task_dir: Path) -> List[str]:
    items = ["plan"] if (task_dir / "plan.md").is_file() else []
    if (task_dir / "design.md").is_file():
        items.append("design")
    return items


def blocking_open(prd: Path) -> bool:
    """True when the 待定 section names a blocking question (anything but 无)."""
    try:
        body = section(prd.read_text(encoding="utf-8"), "待定")
    except OSError:
        return False
    if not body:
        return False
    for line in body.splitlines():
        if BLOCKING_MARK in line:
            rest = line.split(BLOCKING_MARK, 1)[1].strip().rstrip("。.")
            return rest not in ("", "无")
    return False


def _confirm_problems(task: dict, task_dir: Path, project_root: Path, items: List[str]) -> list:
    fingerprints = {item: confirm.current_fingerprint(item, task_dir, project_root) for item in items}
    return confirm.missing(task, items, fingerprints)


def _run_exit_check(command: str, cwd: Path, timeout: int) -> Optional[dict]:
    try:
        result = subprocess.run(["/bin/sh", "-c", command], cwd=str(cwd), capture_output=True,
                                text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return {"check": "exit_check", "command": command, "reason": "timeout"}
    except OSError as exc:
        return {"check": "exit_check", "command": command, "reason": "cannot_run", "detail": str(exc)}
    if result.returncode != 0:
        return {"check": "exit_check", "command": command, "reason": "failed",
                "exit": result.returncode, "tail": (result.stdout + result.stderr)[-1000:]}
    return None


class Context:
    """Everything the exit checks need, injected so tests can fake git and verify."""

    def __init__(self, *, store, task: dict, task_dir: Path, project_root: Path, subtask: bool,
                 config: Optional[dict] = None,
                 dirty: Optional[Callable[[], list]] = None,
                 verify_state: Optional[Callable[[], dict]] = None,
                 plan_problems: Optional[Callable[[], list]] = None,
                 children: Optional[Callable[[], list]] = None,
                 inbox_open: Optional[Callable[[], bool]] = None,
                 repo_dirty: Optional[Callable[[], dict]] = None):
        self.store, self.task, self.task_dir = store, task, task_dir
        self.project_root, self.subtask = project_root, subtask
        self.config = config or {}
        self.dirty = dirty or (lambda: [])
        self.verify_state = verify_state or (lambda: {"passed": False, "reason": "not_run"})
        self.plan_problems = plan_problems or (lambda: [])
        self.children = children or (lambda: [])
        self.inbox_open = inbox_open or (lambda: False)
        self.repo_dirty = repo_dirty or (lambda: {})

    def task_relative(self) -> str:
        try:
            return str(self.task_dir.resolve().relative_to(self.project_root.resolve()))
        except ValueError:
            return ""


def _outside_task(ctx: Context) -> list:
    inside = ctx.task_relative()
    outside = [path for path in ctx.dirty() if not (inside and (path == inside or path.startswith(inside + "/")))]
    return [{"check": "workspace", "reason": "changes_outside_task", "paths": outside}] if outside else []


def exit_problems(ctx: Context) -> list:
    task, phase = ctx.task, ctx.task["phase"]
    problems: list = []
    if task.get("dropped"):
        return [{"check": "dropped", "reason": "task_is_dropped"}]
    if phase == "clarify":
        problems += _confirm_problems(task, ctx.task_dir, ctx.project_root, clarify_items(task))
        if blocking_open(ctx.task_dir / "prd.md"):
            problems.append({"check": "open_questions", "reason": "blocking_question"})
        problems += _outside_task(ctx)
    elif phase == "plan":
        items = plan_items(ctx.task_dir)
        if not items:
            problems.append({"check": "plan", "reason": "no_plan_or_design"})
        problems += _confirm_problems(task, ctx.task_dir, ctx.project_root, items)
        problems += ctx.plan_problems()
        problems += _outside_task(ctx)
    elif phase == "work":
        state = ctx.verify_state()
        if not state.get("passed"):
            problems.append({"check": "verify", "reason": state.get("reason", "not_passed"),
                             "failed": state.get("failed", [])})
        if task["mode"] == "fix" and not (task.get("verify") or {}).get("baseline"):
            problems.append({"check": "baseline", "reason": "no_red_baseline"})
        if task["mode"] == "full" and not ctx.subtask:
            review = task.get("review") or {}
            if review.get("verdict") != "pass":
                problems.append({"check": "review", "reason": "no_passing_review"})
        for repo, paths in (ctx.repo_dirty() or {}).items():
            if paths:
                problems.append({"check": "workspace", "reason": "dirty_repo",
                                 "repo": repo, "paths": paths[:20]})
        if not ctx.subtask:
            entry = confirm.latest(task, "commit-plan")
            keep = set((entry or {}).get("keep") or [])
            if not entry or entry.get("stale"):
                problems.append({"check": "confirm", "item": "commit-plan", "reason": "not_confirmed"})
            else:
                leftover = [p for p in ctx.dirty() if p not in keep and not p.startswith(ctx.task_relative() + "/")]
                if leftover:
                    problems.append({"check": "workspace", "reason": "uncommitted_changes", "paths": leftover})
    elif phase == "accept":
        entry = confirm.latest(task, "accept")
        if not entry or entry.get("stale"):
            problems.append({"check": "confirm", "item": "accept", "reason": "not_confirmed"})
        pending = [c["name"] for c in ctx.children() if not c.get("done")]
        if pending:
            problems.append({"check": "subtasks", "reason": "unfinished", "names": pending})
        state = ctx.verify_state()
        if not state.get("passed"):
            problems.append({"check": "verify", "reason": state.get("reason", "not_passed"),
                             "failed": state.get("failed", [])})
    elif phase == "archive":
        if ctx.inbox_open():
            problems.append({"check": "knowledge", "reason": "candidates_unhandled"})
    command = (ctx.config.get("exit_checks") or {}).get(phase)
    if command and not problems:
        timeout = ctx.config.get("verify_timeout") or 600
        failure = _run_exit_check(command, ctx.project_root, timeout)
        if failure:
            problems.append(failure)
    return problems


def next_phase(ctx: Context, *, now: Optional[str] = None) -> dict:
    task = ctx.task
    phases = sequence(task, ctx.subtask)
    position = phases.index(task["phase"])
    if position + 1 >= len(phases):
        raise DomainError("no_next_phase", "This task has no further phase; use `fstar archive` or `fstar accept`",
                          {"phase": task["phase"]}, status=3)
    problems = exit_problems(ctx)
    if problems:
        raise DomainError("exit_check_failed", "Cannot leave %s yet" % task["phase"],
                          {"phase": task["phase"], "problems": problems}, status=3)
    target = phases[position + 1]
    transition(task, target, now=now, subtask=ctx.subtask)
    return {"from": phases[position], "to": target}


def return_to(task: dict, target: str, *, reason: str, quote: str, subtask: bool,
              now: Optional[str] = None) -> dict:
    phases = sequence(task, subtask)
    if target not in phases:
        raise DomainError("invalid_phase", "That phase is not part of this task", {"phase": target, "allowed": list(phases)})
    if PHASE_ORDER[target] >= PHASE_ORDER[task["phase"]]:
        raise DomainError("return_forbidden", "return only moves to an earlier phase",
                          {"from": task["phase"], "to": target}, status=3)
    if not (reason or "").strip():
        raise DomainError("reason_required", "return needs a reason (--reason)", status=3)
    stamp = now or now_iso()
    confirm.record(task, "return", quote, confirm.digest("%s>%s|%s" % (task["phase"], target, reason)), now=stamp)
    stale = confirm.invalidate_from(task, target)
    previous = task["phase"]
    task["phase"] = target
    task["completedAt"] = None
    if target in ("clarify", "plan", "work"):
        task["review"] = None
    event(task, "return", now=stamp, **{"from": previous, "to": target, "reason": reason.strip()})
    return {"from": previous, "to": target, "stale": stale}
