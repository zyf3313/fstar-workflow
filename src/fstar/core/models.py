"""Task data model: fstar workflow 0.15 (data schema 2).

The 0.14 model carried 26 fields plus 6 optional ones; 0.15 keeps only what
the phase engine, verification, knowledge and reporting actually read. See
`.fstar/tasks/fstar-1-0-refactor/design.md` 6.1 for the field table.
"""
from __future__ import annotations

import re
import uuid
from datetime import datetime
from typing import Any, Dict, Optional

SCHEMA_VERSION = 2

FIELDS = (
    "id", "name", "title", "mode", "phase", "category",
    "createdAt", "completedAt", "archivedAt",
    "git", "repos", "origin", "confirmations", "verify", "review",
    "agents", "events", "dropped", "plan", "agenda",
)
REQUIRED = ("id", "name", "title", "mode", "phase", "createdAt",
            "confirmations", "agents", "events")

MODES = ("fix", "full")
PHASES = ("clarify", "plan", "work", "accept", "archive")
PHASE_ORDER = {phase: index for index, phase in enumerate(PHASES)}
MODE_PHASES = {
    "full": ("clarify", "plan", "work", "accept", "archive"),
    "fix": ("clarify", "work", "accept", "archive"),
}
# A subtask inherits the parent's branch; it carries no git block.
SUBTASK_PHASES = {
    "full": ("clarify", "plan", "work", "accept"),
    "fix": ("clarify", "work", "accept"),
}
EVENT_TYPES = ("created", "mode", "phase", "confirm", "return",
               "accept", "drop", "revive", "archive")
STEP_STATES = ("todo", "doing", "done")

NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


class DomainError(Exception):
    """A rejected operation. `status` is the CLI exit code: 2 argument, 3 rule."""

    def __init__(self, code: str, message: str, details: Any = None, *, status: int = 2):
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details if details is not None else {}
        self.status = status

    def as_dict(self) -> Dict[str, Any]:
        return {"error": {"code": self.code, "message": self.message, "details": self.details}}


def valid_name(name: object) -> bool:
    return isinstance(name, str) and bool(NAME_RE.fullmatch(name)) and name not in {".", ".."}


def now_iso() -> str:
    return datetime.utcnow().replace(microsecond=0).isoformat() + "Z"


def _is_iso(value: object) -> bool:
    if not isinstance(value, str) or not value:
        return False
    try:
        datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return False
    return True


def _require(condition: bool, code: str, message: str, details: Any = None) -> None:
    if not condition:
        raise DomainError(code, message, details)


def _validate_confirmations(items: object) -> None:
    _require(isinstance(items, list), "invalid_confirmations", "confirmations must be an array")
    for item in items:
        _require(isinstance(item, dict), "invalid_confirmations", "each confirmation must be an object", {"item": item})
        for key in ("item", "fingerprint"):
            _require(isinstance(item.get(key), str) and bool(item[key]), "invalid_confirmations",
                     "confirmation requires %s" % key, {"item": item.get("item")})
        _require(isinstance(item.get("quote"), str), "invalid_confirmations",
                 "confirmation quote must be a string", {"item": item.get("item")})
        _require(_is_iso(item.get("at")), "invalid_confirmations",
                 "confirmation time must be ISO 8601", {"item": item.get("item")})


def validate_task(task: dict, *, subtask: bool = False) -> None:
    _require(isinstance(task, dict), "invalid_task", "task must be an object")
    unknown = set(task) - set(FIELDS)
    _require(not unknown, "invalid_task", "unknown task fields", {"fields": sorted(unknown)})
    missing = [key for key in REQUIRED if key not in task]
    _require(not missing, "invalid_task", "missing task fields", {"fields": missing})
    _require(valid_name(task["name"]), "invalid_name", "Task name must be a safe directory name", {"name": task["name"]})
    _require(isinstance(task["title"], str) and bool(task["title"].strip()), "invalid_title", "Task title must be non-empty")
    _require(task["mode"] in MODES, "invalid_mode", "mode must be fix or full", {"mode": task["mode"]})
    _require(task["phase"] in PHASES, "invalid_phase", "phase is invalid", {"phase": task["phase"]})
    allowed = (SUBTASK_PHASES if subtask else MODE_PHASES)[task["mode"]]
    _require(task["phase"] in allowed, "invalid_phase",
             "phase %s is not in the %s sequence" % (task["phase"], task["mode"]),
             {"phase": task["phase"], "allowed": list(allowed)})
    _require(_is_iso(task["createdAt"]), "invalid_time", "createdAt must be ISO 8601")
    for key in ("completedAt", "archivedAt"):
        value = task.get(key)
        _require(value is None or _is_iso(value), "invalid_time", "%s must be ISO 8601 or null" % key)
    category = task.get("category")
    _require(category is None or (isinstance(category, str) and bool(category.strip())),
             "invalid_category", "category must be a non-empty string or null")
    git = task.get("git")
    if not subtask:
        _require(isinstance(git, dict), "invalid_git", "a top-level task requires a git block")
        for key in ("branch", "base", "worktree", "commit"):
            _require(isinstance(git.get(key), str), "invalid_git", "git.%s must be a string" % key)
    else:
        _require(git is None, "invalid_git", "a subtask inherits its parent branch and carries no git block")
    repos = task.get("repos")
    if repos is not None:
        _require(isinstance(repos, list), "invalid_repos", "repos must be an array")
        names = set()
        for repo in repos:
            _require(isinstance(repo, dict) and all(isinstance(repo.get(k), str) and repo.get(k) for k in ("name", "path", "branch")),
                     "invalid_repos", "each repo requires name, path and branch")
            _require(repo["name"] not in names, "invalid_repos", "duplicate repo name", {"name": repo["name"]})
            names.add(repo["name"])
    origin = task.get("origin")
    if origin is not None:
        _require(isinstance(origin, dict) and isinstance(origin.get("task_id"), str),
                 "invalid_origin", "origin requires task_id")
    _validate_confirmations(task["confirmations"])
    verify = task.get("verify")
    if verify is not None:
        _require(isinstance(verify, dict) and isinstance(verify.get("results"), list),
                 "invalid_verify", "verify must hold a results array")
        for result in verify["results"]:
            _require(isinstance(result, dict) and isinstance(result.get("id"), str) and isinstance(result.get("exit"), int),
                     "invalid_verify", "each verify result requires id and integer exit")
    review = task.get("review")
    if review is not None:
        _require(isinstance(review, dict) and review.get("verdict") in ("pass", "issues"),
                 "invalid_review", "review verdict must be pass or issues")
    agents = task["agents"]
    _require(isinstance(agents, list) and all(isinstance(a, dict) and isinstance(a.get("role"), str) for a in agents),
             "invalid_agents", "agents must be an array of objects with role")
    events = task["events"]
    _require(isinstance(events, list), "invalid_events", "events must be an array")
    for event in events:
        _require(isinstance(event, dict) and event.get("type") in EVENT_TYPES and _is_iso(event.get("at")),
                 "invalid_events", "each event requires a known type and ISO time", {"event": event})
    dropped = task.get("dropped")
    _require(dropped is None or (isinstance(dropped, dict) and _is_iso(dropped.get("at")) and isinstance(dropped.get("reason"), str)),
             "invalid_dropped", "dropped requires at and reason")
    plan = task.get("plan")
    if plan is not None:
        items = plan.get("items") if isinstance(plan, dict) else None
        _require(isinstance(items, dict), "invalid_plan", "plan.items must be an object")
        for step, state in items.items():
            _require(isinstance(step, str) and state in STEP_STATES, "invalid_plan",
                     "plan item state must be todo, doing or done", {"step": step})
    agenda = task.get("agenda")
    if agenda is not None:
        _require(isinstance(agenda, dict) and isinstance(agenda.get("items"), list) and isinstance(agenda.get("current"), int),
                 "invalid_agenda", "agenda requires items and an integer current")


def new_task(name: str, title: str, mode: str, *, now: Optional[str] = None,
             git: Optional[dict] = None, category: Optional[str] = None,
             subtask: bool = False) -> dict:
    for key, value in (("name", name), ("title", title)):
        _require(isinstance(value, str) and bool(value.strip()), "invalid_%s" % key, "%s must be non-empty" % key)
    _require(valid_name(name), "invalid_name", "Task name must be a safe directory name", {"name": name})
    _require(mode in MODES, "invalid_mode", "mode must be fix or full", {"mode": mode})
    task = {
        "id": str(uuid.uuid4()), "name": name, "title": title.strip(),
        "mode": mode, "phase": "clarify", "category": category,
        "createdAt": now or now_iso(), "completedAt": None, "archivedAt": None,
        "confirmations": [], "agents": [], "events": [],
    }
    if not subtask:
        task["git"] = git or {"branch": "", "base": "", "worktree": "", "commit": ""}
    validate_task(task, subtask=subtask)
    return task


LEGACY_VIEW_FIELDS = ("name", "title", "branch", "createdAt", "archivedAt")


def legacy_view(old: dict) -> dict:
    """Read-only view of a schema 1 task: the few fields task locate and origin use."""
    _require(isinstance(old, dict), "invalid_task", "legacy task must be an object")
    return {
        "name": old.get("name"), "title": old.get("title"),
        "branch": old.get("branch") or "", "createdAt": old.get("createdAt"),
        "archivedAt": old.get("archivedAt"), "schema": 1,
    }


def event(task: dict, kind: str, *, now: Optional[str] = None, **fields: Any) -> dict:
    _require(kind in EVENT_TYPES, "invalid_event", "unknown event type", {"type": kind})
    record = {"type": kind, "at": now or now_iso()}
    record.update({key: value for key, value in fields.items() if value is not None})
    task["events"].append(record)
    return record


def transition(task: dict, to_phase: str, *, now: Optional[str] = None, subtask: bool = False) -> dict:
    """Move one step forward. Skipping or going back is not allowed here."""
    _require(to_phase in PHASES, "invalid_phase", "phase is invalid", {"phase": to_phase})
    allowed = (SUBTASK_PHASES if subtask else MODE_PHASES)[task["mode"]]
    _require(task["phase"] in allowed and to_phase in allowed, "phase_transition_forbidden",
             "phase is outside this task's sequence", {"from": task["phase"], "to": to_phase})
    # A fix task goes clarify -> work, so "one step" means one step of the
    # mode's own sequence, not of the five-phase global order.
    _require(allowed.index(to_phase) == allowed.index(task["phase"]) + 1, "phase_transition_forbidden",
             "phases advance one step at a time", {"from": task["phase"], "to": to_phase})
    previous, task["phase"] = task["phase"], to_phase
    event(task, "phase", now=now, **{"from": previous, "to": to_phase})
    stamp = now or now_iso()
    if to_phase == "accept" and task["mode"] == "fix" and subtask:
        task["completedAt"] = stamp
    if to_phase == "archive":
        task["completedAt"] = stamp
    return task
