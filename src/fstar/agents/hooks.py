"""The five host hooks: dispatch, logging, degradation (design 5.16, 7.3).

Every hook is read-only on project data except the three documented runtime
writes (worker-result review, pre-tool usage/dispatch, injection records).
Any exception ends with exit code 0 and a systemMessage note, never a broken
host session.
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path
from typing import Optional

from ..core import knowledge, modes, paths, verify as verify_mod
from ..core.models import DomainError, now_iso
from ..core.store import TaskStore, checkout_project_root, is_subtask_dir
from ..core.tasks import TaskService
from . import gates, inject

HOOK_NAMES = ("session-context", "prompt-context", "pre-tool", "worker-result", "turn-end")
# 0.14 registrations that may survive an upgrade until `fstar update` runs.
# They must stay silent: exit 2 from a PreToolUse hook would block the tool.
LEGACY_HOOK_NAMES = ("worker-context", "doc-change")
LOG_MAX_LINES = 500


def _payload() -> dict:
    try:
        data = json.loads(sys.stdin.read() or "{}")
        return data if isinstance(data, dict) else {}
    except ValueError:
        return {}


def _log(store: TaskStore, hook: str, session: str, note: str) -> None:
    try:
        path = store.hook_log_path()
        lines = []
        if path.is_file():
            lines = path.read_text(encoding="utf-8").splitlines()[-LOG_MAX_LINES:]
        lines.append("%s %s %s %s" % (now_iso(), hook, session or "-", note))
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    except OSError:
        pass


def _emit(document: Optional[dict]) -> int:
    if document:
        print(json.dumps(document, ensure_ascii=False))
    return 0


def _project(payload: dict) -> Optional[TaskStore]:
    """The store for this payload's cwd, or None when uninitialized (A-015)."""
    cwd = payload.get("cwd")
    root = checkout_project_root(Path(cwd).resolve() if cwd else Path.cwd()) if cwd else None
    if root is None:
        return None
    user_home = Path(os.environ.get("FSTAR_USER_ROOT", "")).expanduser() if os.environ.get("FSTAR_USER_ROOT") else None
    try:
        return TaskStore(root, user_home=user_home)
    except DomainError:
        return None


def _task_view(store: TaskStore):
    """(task, directory, service) for the payload's session, or None."""
    service = TaskService(store)
    pointer = None
    open_tasks = [t for t, _ in service.top_level() if not t.get("dropped")]
    if len(open_tasks) == 1:
        return (*service.load(open_tasks[0]["name"]), service)
    return None


# --- session-context ---------------------------------------------------------

def session_context(payload: dict) -> dict:
    store = _project(payload)
    if store is None:
        return _uninitialized_hint(payload)
    service = TaskService(store)
    config = _config(store)
    bundle = inject.assemble(store, service, config=config, phase_hint=payload.get("source"),
                             refresh_plugins=True)
    _log(store, "session-context", payload.get("session_id"), "injected %d chars" % len(bundle["text"]))
    return {"hookSpecificOutput": {"hookEventName": "SessionStart",
                                   "additionalContext": bundle["text"]},
            "systemMessage": bundle["status"] + (" · 降级:" + ",".join(bundle["degraded"]) if bundle["degraded"] else "")}


# --- prompt-context ----------------------------------------------------------

def prompt_context(payload: dict) -> dict:
    store = _project(payload)
    if store is None:
        return {}
    service = TaskService(store)
    state_path = store.inject_state_path()
    last = None
    try:
        last = json.loads(state_path.read_text(encoding="utf-8")) if state_path.is_file() else None
    except (OSError, ValueError):
        last = None
    view = _view(store, service)
    key = view["key"]
    if last and last.get("key") == key:
        line = "fstar · %s" % key
        context = line
    else:
        bundle = inject.assemble(store, service, config=_config(store))
        context = bundle["text"]
    try:
        state_path.write_text(json.dumps({"key": key, "at": now_iso()}), encoding="utf-8")
    except OSError:
        pass
    _log(store, "prompt-context", payload.get("session_id"), "one-line" if last and last.get("key") == key else "full")
    return {"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": context}}


# --- pre-tool ----------------------------------------------------------------

def pre_tool(payload: dict) -> dict:
    store = _project(payload)
    if store is None:
        return {}
    decision = gates.decide(store, payload)
    _log(store, "pre-tool", payload.get("session_id"),
         "%s -> %s" % (payload.get("tool_name"), decision.get("permissionDecision") or "allow"))
    if decision.get("permissionDecision") == "deny":
        return {"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                       "permissionDecision": "deny",
                                       "permissionDecisionReason": decision["reason"]}}
    rewrite = decision.get("rewrite")
    if rewrite is not None:
        return {"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                       "permissionDecision": "allow",
                                       "updatedInput": rewrite}}
    updated = decision.get("hookSpecificOutput")
    if isinstance(updated, dict) and updated.get("permissionDecision") == "allow":
        document = {"hookSpecificOutput": dict(updated)}
        document["hookSpecificOutput"]["hookEventName"] = "PreToolUse"
        return document
    return {}


# --- worker-result -----------------------------------------------------------

def worker_result(payload: dict) -> dict:
    store = _project(payload)
    if store is None:
        return {}
    agent_type = payload.get("agent_type") or ""
    message = payload.get("last_assistant_message") or ""
    service = TaskService(store)
    view = _task_view(store)
    if view is not None:
        task, directory, svc = view
        with store.transaction():
            task.setdefault("agents", []).append(
                {"role": agent_type or "unknown", "at": now_iso(),
                 "summary": message.strip().splitlines()[-1][:200] if message.strip() else ""})
            if agent_type == "fstar-check":
                verdict, note = gates.review_from(message)
                if verdict in ("pass", "issues"):
                    task["review"] = {"verdict": verdict, "by": agent_type, "at": now_iso(),
                                      "summary": note[:300]}
            svc.save(directory, task)
    _log(store, "worker-result", payload.get("session_id"), agent_type or "unknown")
    return {}


# --- turn-end ----------------------------------------------------------------

def turn_end(payload: dict) -> dict:
    store = _project(payload)
    if store is None:
        return {}
    service = TaskService(store)
    message = inject.status(store, service, config=_config(store))
    used = gates.used_summary(store)
    if used:
        message = message + " · Used: " + used
    _log(store, "turn-end", payload.get("session_id"), "status")
    return {"systemMessage": message}


# --- shared -------------------------------------------------------------------

def _config(store: TaskStore) -> dict:
    from ..core.config import load_config
    try:
        return load_config(store.project_root, store.user_home).values
    except Exception:
        return {}


def _view(store: TaskStore, service: TaskService) -> dict:
    mode_state = modes.load(store)
    task = None
    open_tasks = [t for t, _ in service.top_level() if not t.get("dropped")]
    if len(open_tasks) == 1:
        task = open_tasks[0]
    if task is not None:
        key = "%s · %s · %s" % (task["mode"], task["phase"], task["name"])
    elif mode_state is not None:
        key = "%s · %s" % (mode_state["mode"], mode_state["phase"])
    else:
        key = "no mode"
    return {"task": task, "mode_state": mode_state, "key": key}


def _uninitialized_hint(payload: dict) -> dict:
    """Inside a git repository suggest init once; elsewhere stay silent."""
    cwd = Path(payload.get("cwd") or Path.cwd()).resolve()
    git = cwd / ".git"
    marker = None
    try:
        if git.exists() or git.parent.joinpath(".git").exists():
            import hashlib
            key = hashlib.sha256(str(cwd).encode()).hexdigest()[:16]
            hint_path = Path.home() / ".fstar" / "runtime" / ("init-hint-%s.json" % key)
            if hint_path.is_file():
                return {}
            hint_path.parent.mkdir(parents=True, exist_ok=True)
            hint_path.write_text(json.dumps({"at": now_iso(), "cwd": str(cwd)}), encoding="utf-8")
            marker = True
    except OSError:
        marker = None
    if not marker:
        return {}
    return {"hookSpecificOutput": {"hookEventName": "SessionStart",
                                   "additionalContext": "这个 git 仓库还没有初始化 fstar。需要工作流时运行 `fstar init`。"},
            "systemMessage": "⏺ fstar · 未初始化（提示仅一次）"}


HANDLERS = {"session-context": session_context, "prompt-context": prompt_context,
            "pre-tool": pre_tool, "worker-result": worker_result, "turn-end": turn_end}


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] in LEGACY_HOOK_NAMES:
        return 0
    if not argv or argv[0] not in HOOK_NAMES:
        print("usage: fstar hook {%s}" % "|".join(HOOK_NAMES), file=sys.stderr)
        return 2
    hook = argv[0]
    payload = _payload()
    try:
        return _emit(HANDLERS[hook](payload))
    except Exception as exc:  # degrade: the host must never see a failure
        try:
            store = _project(payload)
            if store is not None:
                _log(store, hook, payload.get("session_id"), "degraded: %s" % exc)
        except Exception:
            pass
        return _emit({"systemMessage": "⏺ fstar · hook 降级（%s）" % hook})
