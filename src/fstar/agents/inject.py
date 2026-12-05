"""Injection assembly with a character budget (design 5.18, ADR-012).

Priority: the state block (required) → always entries in full → plugin hints
for the current phase → auto entry descriptions → the knowledge index → the
manual pointer. A segment that does not fit degrades to "path + description",
then to its title; the status line names what was degraded.
"""
from __future__ import annotations

from pathlib import Path
from typing import Optional

from ..core import knowledge, modes, paths
from ..core import phases as phases_mod
from ..core import verify as verify_mod
from ..core.store import TaskStore
from ..core.tasks import TaskService

BUDGET = 8000  # host cap is 10,000; keep 2,000 as margin

ALLOWED = {
    "clarify": "讨论与澄清、写 prd.md",
    "plan": "写 design.md / plan.md、派 fstar-research",
    "work": "改代码、派发实施、跑验证",
    "accept": "跑验证、建修复子任务（--fix）、准备归档",
    "archive": "提炼候选、note apply、归档",
}

NEXT_HINT = {
    ("clarify", "confirm"): "把需求与验收标准念给用户确认，然后 fstar confirm prd.需求 / prd.验收标准",
    ("clarify", "open_questions"): "处理 prd.md 中的阻塞性待定问题",
    ("clarify", "workspace"): "任务目录外有改动：收进任务目录或先解释来源",
    ("plan", "plan"): "补齐 design.md 与 plan.md（规划注释需覆盖全部验收标准）",
    ("plan", "confirm"): "把设计与规划念给用户确认，然后 fstar confirm design / plan",
    ("plan", "plan_table"): "修正 plan.md 的规划注释（编号、依赖、覆盖）",
    ("plan", "workspace"): "任务目录外有改动：收进任务目录",
    ("work", "verify"): "跑 fstar verify，全部通过后准备提交计划",
    ("work", "baseline"): "fix 任务先跑 fstar verify --baseline 固化失败基线",
    ("work", "review"): "派 fstar-check 独立审查，结论写入 review",
    ("work", "confirm"): "列出提交计划，用户确认后 fstar confirm commit-plan --keep ...",
    ("work", "workspace"): "有未列入提交计划的改动：提交或纳入计划",
    ("accept", "confirm"): "请用户验收，确认后 fstar accept --quote",
    ("accept", "verify"): "重跑 fstar verify（含子任务回归）",
    ("accept", "subtasks"): "子任务未完成：推进或建修复子任务",
    ("archive", "inbox"): "处理 inbox 候选：fstar note list / note apply",
}


def status(store: TaskStore, service: TaskService, *, config: Optional[dict] = None) -> str:
    """One line for systemMessage: ⏺ fstar · mode · phase · task · status."""
    mode_state = modes.load(store)
    open_tasks = [t for t, _ in service.top_level() if not t.get("dropped")]
    if len(open_tasks) == 1:
        task = open_tasks[0]
        done = len([r for r in (task.get("verify") or {}).get("results") or [] if r.get("exit") == 0])
        total = len((task.get("verify") or {}).get("results") or []) or len(
            (task.get("verify") or {}).get("manual") or [])
        return "⏺ fstar · %s · %s · %s · 验收 %d/%d" % (task["mode"], task["phase"], task["name"], done, total)
    if mode_state is not None:
        return "⏺ fstar · %s · %s" % (mode_state["mode"], mode_state["phase"])
    return "⏺ fstar · 未选模式"


def _state_block(store: TaskStore, service: TaskService, config: dict) -> tuple:
    """The <fstar-state> block plus a next-step hint computed from the gates."""
    mode_state = modes.load(store)
    open_tasks = [t for t, _ in service.top_level() if not t.get("dropped")]
    task = open_tasks[0] if len(open_tasks) == 1 else None
    if task is not None:
        from ..core.store import is_subtask_dir
        task, directory = service.load(task["name"])
        phase, mode, name = task["phase"], task["mode"], task["name"]
        try:
            ctx = service.context(task, directory, config=config,
                                  inbox_open=lambda: False)
            problems = phases_mod.exit_problems(ctx)
        except Exception:
            problems = [{"check": "unknown", "reason": "context_unavailable"}]
    elif mode_state is not None:
        mode, phase, name = mode_state["mode"], mode_state["phase"], None
        problems = []
        if mode == "quick" and phase == "clarify":
            from ..core import confirm as confirm_mod
            if confirm_mod.missing(mode_state, ["goal"], {"goal": modes.goal_fingerprint(mode_state)}):
                problems.append({"check": "confirm", "reason": "not_confirmed"})
    else:
        return ("未选模式。先 `fstar mode discuss|quick|fix|full`；不使用工作流则忽略本块。",
                "先选模式；clarify 阶段把目标念给用户确认")
    first = problems[0] if problems else None
    if first is None:
        next_hint = {"clarify": "确认后 fstar next 进入 plan",
                     "plan": "确认后 fstar next 进入 work",
                     "work": "出口检查已过：列提交计划，然后 fstar next",
                     "accept": "用户验收后 fstar accept --quote",
                     "archive": "fstar note apply 后 fstar archive"}[phase]
        exit_hint = "出口检查已通过"
    else:
        next_hint = NEXT_HINT.get((phase, first.get("check")), "处理出口检查：%s" % first.get("reason"))
        exit_hint = next_hint
    attribute = ' mode="%s" phase="%s"' % (mode, phase)
    if name:
        attribute += ' task="%s"' % name
    lines = ["<fstar-state%s>" % attribute,
             "status: %s" % status(store, service, config=config).replace("⏺ fstar · ", "", 1),
             "allowed: %s" % ALLOWED.get(phase, "-"),
             "exit: %s" % exit_hint,
             "next: %s" % next_hint,
             "</fstar-state>"]
    return ("\n".join(lines), next_hint)


def _fits(budget: int, used: int, text: str) -> bool:
    return used + len(text) + 1 <= budget


def assemble(store: TaskStore, service: TaskService, *, config: Optional[dict] = None,
             phase_hint: Optional[str] = None, refresh_plugins: bool = False) -> dict:
    config = config or {}
    mode_state = modes.load(store)
    open_tasks = [t for t, _ in service.top_level() if not t.get("dropped")]
    task = open_tasks[0] if len(open_tasks) == 1 else None
    phase = task["phase"] if task is not None else (mode_state["phase"] if mode_state else None)

    block, _ = _state_block(store, service, config)
    parts, used, degraded, loaded = [block], len(block), [], []

    def add(title: str, full: str, brief: str) -> None:
        nonlocal used
        if _fits(BUDGET, used, full):
            parts.append(full)
            used += len(full) + 1
        elif _fits(BUDGET, used, brief):
            parts.append(brief)
            used += len(brief) + 1
            degraded.append(title)
        else:
            parts.append("# %s（本次略）" % title)
            used += len(title) + 8
            degraded.append(title)

    if phase is not None:
        user_dir = paths.user_knowledge_path(store.user_home)
        project_dir = paths.knowledge_path(store.fstar_root)
        try:
            load_errors = []
            selected = knowledge.load(user_dir, project_dir, phase=phase, errors=load_errors)
            for problem in load_errors:
                degraded.append("知识条目格式错误:%s" % problem["entry"])
        except Exception:
            selected = {"always": [], "auto": [], "path": []}
            degraded.append("知识库读取失败")
        for entry in selected.get("always") or []:
            loaded.append(entry.name)
            add(entry.name, entry.body if entry.body else entry.name,
                "- %s: %s" % (entry.name, entry.meta.get("description", "")))
        # Plugin hints for the current phase, from the cached detection.
        try:
            from ..plugins import cards as plugin_cards
            plugin_dirs = paths.plugins_path(store.user_home, store.fstar_root) or []
            card_map = plugin_cards.load_cards(plugin_dirs[0] if plugin_dirs else None,
                                               plugin_dirs[1] if len(plugin_dirs) > 1 else None)
            results = plugin_cards.installed(
                card_map, store.plugin_cache_path(), refresh=refresh_plugins,
                detector=lambda card: plugin_cards.detect(card, project_root=store.project_root))
            for hint in plugin_cards.phase_hints(card_map, results, phase):
                loaded.append("plugin:" + hint["name"])
                add("plugin:" + hint["name"], hint["text"],
                    "- plugin %s（见 %s）" % (hint["name"], hint["path"]))
        except Exception:
            pass
        for entry in selected.get("auto") or []:
            loaded.append(entry.name)
            add(entry.name, "- %s: %s" % (entry.name, entry.meta.get("description", "")),
                "- %s" % entry.name)
        index = (store.fstar_root / "knowledge" / "index.md")
        if index.is_file():
            try:
                text = index.read_text(encoding="utf-8")
                add("知识索引", text[:1200], "知识索引见 %s" % index)
            except OSError:
                pass
    manual = paths.manual_path(store.user_home)
    if manual and Path(manual).is_file():
        parts.append("手册：%s（命令与字段细节）" % manual)
        used += len(parts[-1]) + 1

    if loaded:
        parts.append("Loaded: %s" % ", ".join(loaded[:12]))
    return {"text": "\n\n".join(parts), "status": status(store, service, config=config),
            "degraded": degraded, "loaded": loaded}
