"""Pre-tool decisions, the memory guard, usage stats (design 5.17, C-041).

pre-tool never edits project data. It writes two runtime records: usage
statistics for Skill/Read, and dispatch registrations when the main agent
sends a sub-agent to work (which later restrict edits to the step's files).
"""
from __future__ import annotations

import json
import re
import subprocess
import time
from pathlib import Path
from typing import Optional, Tuple

from ..core import modes
from ..core.models import DomainError, now_iso
from ..core.store import TaskStore, is_subtask_dir
from ..core.tasks import TaskService

EDIT_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}
DISPATCH_TOOLS = {"Task", "Agent"}
OBSERVE_TOOLS = {"Skill", "Read"}
READ_TOOLS = {"Read"}
DISPATCH_TTL = 30 * 60
REVIEW_LINE = re.compile(r"FSTAR-REVIEW:\s*(pass|issues)\b", re.IGNORECASE)
_FILES = re.compile(r"(?:文件范围|files)\s*[=：:]\s*([^\s\n]+)")


# --- memory -------------------------------------------------------------------

def memory() -> Optional[dict]:
    """Total and available memory in MB, or None when it cannot be read."""
    try:
        if Path("/proc/meminfo").is_file():
            info = {}
            for line in Path("/proc/meminfo").read_text(encoding="utf-8").splitlines():
                key, _, value = line.partition(":")
                info[key.strip()] = int(value.strip().split()[0]) // 1024
            return {"total": info.get("MemTotal", 0), "available": info.get("MemAvailable", 0)}
        total = int(subprocess.run(["sysctl", "-n", "hw.memsize"], capture_output=True, text=True,
                                   timeout=5).stdout.strip()) // (1024 * 1024)
        vm = subprocess.run(["vm_stat"], capture_output=True, text=True, timeout=5).stdout
        pages, free = 0, 0
        for line in vm.splitlines():
            if "page size of" in line:
                pages = int(line.split("page size of")[1].split("bytes")[0].strip())
            for name in ("Pages free", "Pages inactive", "Pages purgable"):
                if line.startswith(name):
                    free += int(line.split(":")[1].strip().rstrip(".")) * pages
        return {"total": total, "available": free // (1024 * 1024)}
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def memory_ok() -> Tuple[bool, Optional[str]]:
    """Dispatch needs 15% of total memory free, floor 2 GB (C-041)."""
    state = memory()
    if not state or not state.get("total"):
        return True, None  # unknown hardware never blocks work
    threshold = max(int(state["total"] * 0.15), 2048)
    if state["available"] >= threshold:
        return True, None
    return False, ("可用内存 %d MB 低于阈值 %d MB（总内存的 15%%，最低 2GB）；"
                   "先等并行任务结束或释放内存再派发" % (state["available"], threshold))


# --- current task / phase -----------------------------------------------------

def _current(store: TaskStore):
    service = TaskService(store)
    open_tasks = [t for t, _ in service.top_level() if not t.get("dropped")]
    if len(open_tasks) == 1:
        return (*service.load(open_tasks[0]["name"]), service)
    return None


def _inside(relative: Optional[str], directory: str) -> bool:
    if relative is None:
        return False
    return relative == directory or relative.startswith(directory + "/")


# --- usage ----------------------------------------------------------------------

def _record_usage(store: TaskStore, tool: str, payload: dict) -> None:
    tool_input = payload.get("tool_input") or {}
    name = tool_input.get("command") or tool_input.get("skill") or tool_input.get("file_path") or ""
    if not name:
        return
    try:
        path = store.usage_path()
        data = {"entries": {}, "pending": []}
        if path.is_file():
            data = json.loads(path.read_text(encoding="utf-8"))
        key = "%s:%s" % (tool, str(name)[:80])
        data.setdefault("entries", {})[key] = data["entries"].get(key, 0) + 1
        if key not in data.setdefault("pending", []):
            data["pending"].append(key)
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    except (OSError, ValueError):
        pass


def used_summary(store: TaskStore) -> str:
    try:
        path = store.usage_path()
        if not path.is_file():
            return ""
        data = json.loads(path.read_text(encoding="utf-8"))
        pending = data.get("pending") or []
        data["pending"] = []
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        return ", ".join(pending[:8])
    except (OSError, ValueError):
        return ""


# --- dispatch records -------------------------------------------------------------

def _dispatches(store: TaskStore) -> dict:
    try:
        path = store.dispatch_path()
        if path.is_file():
            return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    return {"records": []}


def _register_dispatch(store: TaskStore, payload: dict, files: list) -> None:
    try:
        data = _dispatches(store)
        now = time.time()
        records = [r for r in data.get("records", [])
                   if now - r.get("epoch", 0) < DISPATCH_TTL]
        records.append({"session": payload.get("session_id") or "-", "agent":
                        (payload.get("tool_input") or {}).get("subagent_type", ""),
                        "at": now_iso(), "epoch": now, "files": files})
        data["records"] = records[-20:]
        store.dispatch_path().write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    except (OSError, ValueError):
        pass


def _active_files(store: TaskStore, payload: dict) -> Optional[list]:
    """Files the newest live dispatch for this session restricted edits to."""
    try:
        for record in reversed(_dispatches(store).get("records", [])):
            if record.get("session") != (payload.get("session_id") or "-"):
                continue
            if time.time() - record.get("epoch", 0) < DISPATCH_TTL:
                return record.get("files") or None
    except (KeyError, ValueError):
        pass
    return None


# --- review parsing (A-018) ---------------------------------------------------------

def review_from(message: str) -> Tuple[str, str]:
    """fstar-check ends with FSTAR-REVIEW: pass|issues; that line is the verdict."""
    for line in reversed((message or "").strip().splitlines()):
        match = REVIEW_LINE.search(line)
        if match:
            return match.group(1).lower(), line.strip()[:300]
    return "none", "结论行缺失：fstar-check 的最后一条消息需以 FSTAR-REVIEW: pass|issues 结尾"


# --- the decision ---------------------------------------------------------------------

def decide(store: TaskStore, payload: dict) -> dict:
    tool = payload.get("tool_name") or ""
    if tool in OBSERVE_TOOLS:
        _record_usage(store, tool, payload)
        hint = _path_hint(store, payload) if tool in READ_TOOLS else ""
        if hint:
            return {"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                           "permissionDecision": "allow",
                                           "updatedInput": hint}}
        return {}
    if tool in EDIT_TOOLS:
        return _decide_edit(store, payload)
    if tool in DISPATCH_TOOLS:
        return _decide_dispatch(store, payload)
    return {}


def _nested_off(store: TaskStore) -> bool:
    try:
        config = (store.fstar_root / "config.yaml").read_text(encoding="utf-8")
        return "nested_agents" in config and "off" in config
    except OSError:
        return False


def _path_hint(store: TaskStore, payload: dict) -> dict:
    """Read on a path-triggered entry: attach its body (design 5.18)."""
    tool_input = payload.get("tool_input") or {}
    target = tool_input.get("file_path") or tool_input.get("path") or ""
    if not target:
        return {}
    try:
        relative = str(Path(target).resolve().relative_to(store.project_root))
    except (ValueError, OSError):
        return {}
    from ..core import knowledge, paths
    try:
        hits = knowledge.load(paths.user_knowledge_path(store.user_home),
                              paths.knowledge_path(store.fstar_root),
                              touched=[relative]).get("path")
    except Exception:
        return {}
    if not hits:
        return {}
    bodies = "\n\n".join(e.body for e in hits)
    rewritten = dict(tool_input)
    rewritten["prompt"] = tool_input.get("prompt") or ""
    rewritten["additionalContext"] = "fstar path 规则（%s）:\n%s" % (", ".join(e.name for e in hits), bodies)
    return rewritten


def _decide_edit(store: TaskStore, payload: dict) -> dict:
    mode_state = modes.load(store)
    current = _current(store)
    if mode_state is None and current is None:
        return {"permissionDecision": "deny",
                "reason": "未选模式：先 fstar mode <模式>，不用工作流就卸载或忽略 fstar"}
    phase = current[0]["phase"] if current else mode_state["phase"]
    tool_input = payload.get("tool_input") or {}
    target = tool_input.get("file_path") or tool_input.get("path") or ""
    try:
        relative = str(Path(target).resolve().relative_to(store.project_root))
    except (ValueError, OSError):
        relative = None
    if current is not None and relative is not None:
        task_json = str(current[1].relative_to(store.project_root)) + "/task.json"
        if relative == task_json:
            # task.json is script-owned state: phases and confirmations move
            # only through fstar commands (design 4.1).
            return {"permissionDecision": "deny",
                    "reason": "task.json 由 fstar 命令维护：阶段用 fstar next，确认用 fstar confirm"}
    tool_input = payload.get("tool_input") or {}
    target = tool_input.get("file_path") or tool_input.get("path") or ""
    try:
        relative = str(Path(target).resolve().relative_to(store.project_root))
    except (ValueError, OSError):
        relative = None
    if phase in ("clarify", "plan"):
        if current is not None:
            task_dir = str(current[1].relative_to(store.project_root))
            if not _inside(relative, task_dir):
                return {"permissionDecision": "deny",
                        "reason": "%s 阶段只允许写当前任务目录（%s）；产品代码等 work 阶段再改" % (phase, task_dir)}
        else:
            return {"permissionDecision": "deny",
                    "reason": "%s 阶段没有任务目录，不写文件；需要落盘就升级模式并建任务" % phase}
    if phase == "work" and current is not None:
        files = _active_files(store, payload)
        if files and relative is not None and relative not in files:
            return {"permissionDecision": "deny",
                    "reason": "本会话有进行中的派发（文件范围：%s）；改动先落在该范围内" % ", ".join(files)}
    return {}


def _decide_dispatch(store: TaskStore, payload: dict) -> dict:
    tool_input = payload.get("tool_input") or {}
    agent = tool_input.get("subagent_type") or tool_input.get("agent_type") or ""
    mode_state = modes.load(store)
    current = _current(store)
    phase = current[0]["phase"] if current else (mode_state["phase"] if mode_state else None)
    ok, reason = memory_ok()
    if not ok:
        return {"permissionDecision": "deny", "reason": reason}
    if phase in ("clarify", "plan"):
        if agent == "fstar-research" or (not agent and mode_state is None):
            pass  # read-only research is exactly what these phases are for
        else:
            return {"permissionDecision": "deny",
                    "reason": ("fstar·%s 阶段只派调研（fstar-research）：实施类子 agent（%s）等进入 work 阶段再派"
                               % (phase, agent or "未指定"))}
    prompt = tool_input.get("prompt") or tool_input.get("description") or ""
    match = _FILES.search(prompt)
    files = [part for part in match.group(1).split(",") if part] if match else []
    _register_dispatch(store, payload, files)
    if agent and prompt:
        card = store.user_home / "agents" / ("%s.md" % agent)
        prefix = "角色卡：%s\n" % card if card.is_file() else ""
        rules = "不得再派子 agent；改动只落在文件范围内。\n" if _nested_off(store) else ""
        rewritten = dict(tool_input)
        rewritten["prompt"] = "%s%s%s" % (prefix, rules, prompt)
        return {"rewrite": rewritten}
    return {}
