"""Modes and the no-task mode state (design 5.5, 6.2).

discuss and quick never create a task; their state lives in the
machine-local mode.json. Choosing fix or full also writes mode.json until
`fstar task create` turns it into a task.
"""
from __future__ import annotations

import json
from typing import Optional

from . import confirm
from .fingerprint import digest
from .models import MODE_PHASES, DomainError, now_iso
from .store import atomic_write_json

ORDER = ("discuss", "quick", "fix", "full")
TABLE = {
    "discuss": {"phases": ("clarify",), "task": False},
    "quick": {"phases": ("clarify", "work", "accept"), "task": False},
    "fix": {"phases": MODE_PHASES["fix"], "task": True},
    "full": {"phases": MODE_PHASES["full"], "task": True},
}


def load(store) -> Optional[dict]:
    path = store.mode_state_path()
    if not path.is_file():
        return None
    try:
        with path.open("r", encoding="utf-8") as stream:
            state = json.load(stream)
    except (OSError, json.JSONDecodeError) as exc:
        raise DomainError("corrupt_mode_state", "mode.json is unreadable; run `fstar doctor`",
                          {"path": str(path), "reason": str(exc)})
    if not isinstance(state, dict) or state.get("mode") not in ORDER:
        raise DomainError("corrupt_mode_state", "mode.json is invalid; run `fstar doctor`", {"path": str(path)})
    return state


def save(store, state: dict) -> None:
    state["updatedAt"] = now_iso()
    atomic_write_json(store.mode_state_path(), state)


def clear(store) -> bool:
    path = store.mode_state_path()
    if path.is_file():
        path.unlink()
        return True
    return False


def parse_criterion(text: str, index: int) -> dict:
    """``结果 => 命令`` or ``结果 => 由你判断`` for quick mode."""
    if "=>" not in text:
        raise DomainError("invalid_criterion", "A quick criterion is written as \"结果 => 命令\"", {"criterion": text})
    result, command = (part.strip() for part in text.split("=>", 1))
    if not result or not command:
        raise DomainError("invalid_criterion", "Both the result and the command are required", {"criterion": text})
    manual = command == "由你判断"
    return {"id": "Q-%d" % index, "result": result, "command": None if manual else command,
            "manual": manual, "repo": None}


def goal_fingerprint(state: dict) -> Optional[str]:
    goal = state.get("goal") or ""
    if not goal.strip():
        return None
    lines = [goal.strip()] + ["%s|%s|%s" % (c["id"], c["result"], c.get("command") or "manual")
                               for c in state.get("criteria") or []]
    return digest("\n".join(lines))


def set_mode(store, mode: str, *, quote: Optional[str] = None, goal: Optional[str] = None,
             criteria: Optional[list] = None, session: Optional[str] = None) -> dict:
    if mode not in ORDER:
        raise DomainError("invalid_mode", "mode must be discuss, quick, fix or full", {"mode": mode})
    state = load(store)
    if state is None:
        state = {"mode": mode, "phase": "clarify", "goal": None, "agenda": None,
                 "criteria": [], "confirmations": [], "verify": None, "session": session}
    elif state["mode"] != mode:
        if ORDER.index(mode) < ORDER.index(state["mode"]):
            raise DomainError("mode_downgrade_forbidden", "Modes only move up: discuss → quick → fix → full",
                              {"from": state["mode"], "to": mode}, status=3)
        confirm.record(state, "mode-upgrade", quote or "", digest("%s>%s" % (state["mode"], mode)))
        state["mode"] = mode
        state["phase"] = "clarify"
    if goal is not None or criteria is not None:
        if state["phase"] != "clarify":
            raise DomainError("goal_locked", "The goal can only change during clarify", {"phase": state["phase"]}, status=3)
        if goal is not None:
            state["goal"] = goal.strip()
        if criteria is not None:
            state["criteria"] = [parse_criterion(text, index + 1) for index, text in enumerate(criteria)]
    if session:
        state["session"] = session
    save(store, state)
    return state


def next_phase(store, *, verify_ok) -> dict:
    """Advance a quick (or end a discuss) session. ``verify_ok`` checks verify results."""
    state = load(store)
    if state is None:
        raise DomainError("no_mode", "No mode is selected; run `fstar mode <mode>` first", status=3)
    if TABLE[state["mode"]]["task"]:
        raise DomainError("task_required", "fix and full need a task; run `fstar task create`", {"mode": state["mode"]}, status=3)
    phases = TABLE[state["mode"]]["phases"]
    problems = []
    if state["phase"] == "clarify" and state["mode"] == "quick":
        if not state.get("criteria"):
            problems.append({"check": "criteria", "reason": "no_criteria"})
        problems += confirm.missing(state, ["goal"], {"goal": goal_fingerprint(state)})
    if state["phase"] == "work" and not verify_ok(state.get("verify")):
        problems.append({"check": "verify", "reason": "not_all_passed"})
    if state["phase"] == "accept":
        entry = confirm.latest(state, "accept")
        if not entry or entry.get("stale"):
            problems.append({"check": "confirm", "item": "accept", "reason": "not_confirmed"})
    if problems:
        raise DomainError("exit_check_failed", "Cannot leave %s yet" % state["phase"], {"phase": state["phase"], "problems": problems}, status=3)
    position = phases.index(state["phase"])
    if position + 1 >= len(phases):
        clear(store)
        return {"mode": state["mode"], "phase": None, "done": True}
    state["phase"] = phases[position + 1]
    save(store, state)
    return {"mode": state["mode"], "phase": state["phase"], "done": False}
