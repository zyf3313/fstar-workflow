"""fstar CLI: 24 top-level commands (design 7.2, ADR-017).

Commands are run by the AI, not the user; output stays short and machine
friendly by default. Exit codes: 0 success, 2 argument error, 3 refused by
a rule, 1 unexpected. Phases move only through next / return / accept /
archive / drop.
"""
from __future__ import annotations

import argparse
import inspect
import json
import subprocess
import sys
import zipfile
from pathlib import Path
from typing import Optional

from .core import agenda as agenda_mod
from .core import confirm as confirm_mod
from .core import inbox, knowledge, modes, paths, vault
from .core import verify as verify_mod
from .core.config import load_config
from .core.models import DomainError
from .core.store import TaskStore, checkout_project_root, is_subtask_dir
from .core.tasks import TaskService

OPTIONAL_HANDLER_ATTR = "_fstar_module_handler"
ALWAYS_BUDGET = 8000  # design 5.18: single injection budget

# The rewritten installer (S14) registers install/update/uninstall/doctor/
# version itself; init and rebind are owned by this CLI directly.


def _store(args) -> TaskStore:
    explicit = Path(args.project).expanduser().resolve() if getattr(args, "project", None) else None
    project = explicit or checkout_project_root(Path.cwd(), strict_worktree_errors=True)
    if project is None:
        from .core.store import find_rebind_source
        moved = find_rebind_source(Path.cwd())
        if moved is not None:
            raise DomainError("project_moved_needs_rebind",
                              "This project was moved; run `fstar rebind <new path>` here",
                              {"project_root": str(moved)}, status=3)
        raise DomainError("project_not_initialized",
                          "No initialized fstar project found here; run `fstar init` or pass --project PATH",
                          status=2)
    user_home = Path(args.user_data_root).expanduser().resolve() if getattr(args, "user_data_root", None) else None
    runtime = Path(args.runtime_root).expanduser().resolve() if getattr(args, "runtime_root", None) else None
    return TaskStore(project, user_home=user_home, runtime_root=runtime)


def _service(args) -> TaskService:
    return TaskService(_store(args))


def _config(store: TaskStore) -> dict:
    try:
        return load_config(store.project_root, store.user_home).values
    except Exception:
        return {}


def _inbox_project(store: TaskStore) -> str:
    return store.project_id or store.project_root.name


def _inbox_open(store: TaskStore):
    return lambda: inbox.has_open(store.user_home, _inbox_project(store))


def _maybe_ref(args, store: TaskStore, service: TaskService) -> Optional[str]:
    """Which task the command acts on: --task, the session pointer, or the
    single open top-level task. None means the no-task mode path."""
    if getattr(args, "task", None):
        return args.task
    pointer = store.current(getattr(args, "session", None))
    if pointer:
        return pointer["task_id"]
    all_tasks = [task for task, _ in service.top_level()]
    open_tasks = [task for task in all_tasks if not task.get("dropped")]
    if len(open_tasks) == 1:
        return open_tasks[0]["name"]
    if not open_tasks:
        # A single dropped task still names the context: commands report
        # "task is dropped" instead of falling back to the no-mode path.
        if len(all_tasks) == 1:
            return all_tasks[0]["name"]
        return None
    raise DomainError("task_ambiguous", "Several open tasks; pass --task",
                      {"tasks": [t["name"] for t in open_tasks]}, status=2)


def _require_ref(args, store: TaskStore, service: TaskService) -> str:
    ref = _maybe_ref(args, store, service)
    if ref is None:
        raise DomainError("task_required", "No open task; run `fstar task create` first", status=3)
    return ref


def _require_mode_state(store: TaskStore) -> dict:
    state = modes.load(store)
    if state is None:
        raise DomainError("no_mode", "No mode is selected; run `fstar mode <mode>` first", status=3)
    return state


def _quick_verify_ok(record, state=None, criteria=None, project_root=None) -> bool:
    """Passed AND still fresh: an exit-0 run over changed code does not count."""
    results = (record or {}).get("results") or []
    if not results or any(r.get("exit") != 0 for r in results):
        return False
    if state is None or criteria is None or project_root is None:
        return True
    return bool(verify_mod.state(state, criteria, project_root=project_root).get("passed"))


# --- workflow commands ------------------------------------------------------

def _cmd_mode(args, store: TaskStore) -> dict:
    if args.clear:
        return {"cleared": modes.clear(store)}
    if not args.mode:
        raise DomainError("mode_required", "Choose one: discuss, quick, fix, full (or --clear)", status=2)
    state = modes.set_mode(store, args.mode, quote=args.quote, goal=args.goal,
                           criteria=args.criterion or None, session=args.session)
    return {"mode": state["mode"], "phase": state["phase"], "goal": state.get("goal"),
            "criteria": len(state.get("criteria") or [])}


def _cmd_confirm(args, store, service) -> dict:
    ref = _maybe_ref(args, store, service)
    if ref is not None:
        return service.confirm(ref, args.item, quote=args.quote, keep=args.keep)
    state = _require_mode_state(store)
    if args.item != "goal":
        raise DomainError("unknown_confirmation",
                          "Without a task the only confirmation item is goal",
                          {"item": args.item}, status=2)
    entry = confirm_mod.record(state, "goal", args.quote, modes.goal_fingerprint(state))
    modes.save(store, state)
    return entry


def _cmd_next(args, store, service) -> dict:
    ref = _maybe_ref(args, store, service)
    if ref is not None:
        return service.next(ref, config=_config(store), inbox_open=_inbox_open(store))
    state = _require_mode_state(store)
    return modes.next_phase(store, verify_ok=lambda record: _quick_verify_ok(
        record, state=state, criteria=state.get("criteria") or [], project_root=store.project_root))


def _cmd_return(args, store, service) -> dict:
    return service.return_to(_require_ref(args, store, service), args.phase,
                             reason=args.reason or "", quote=args.quote or "")


def _cmd_verify(args, store, service) -> dict:
    ref = _maybe_ref(args, store, service)
    timeout = paths.verify_timeout(_config(store))
    if ref is not None:
        task, directory = service.load(ref)
        if task["phase"] not in ("work", "accept"):
            raise DomainError("not_in_work_or_accept", "verify runs in work or accept",
                              {"phase": task["phase"]}, status=3)
        prd = directory / "prd.md"
        criteria = verify_mod.parse_criteria(prd.read_text(encoding="utf-8")) if prd.is_file() else []
        result = verify_mod.run(task, criteria, project_root=store.project_root,
                                timeout=timeout, task_dir=directory,
                                only=args.only, baseline=args.baseline)
        service.save(directory, task)
    else:
        state = _require_mode_state(store)
        if state["phase"] not in ("work", "accept"):
            raise DomainError("not_in_work_or_accept", "verify runs in work or accept",
                              {"phase": state["phase"]}, status=3)
        result = verify_mod.run(state, state.get("criteria") or [], project_root=store.project_root,
                                timeout=timeout, only=args.only, baseline=args.baseline)
        modes.save(store, state)
    if result.get("passed") is False:
        raise DomainError("verify_failed", "Acceptance criteria failed",
                          {"failed": result.get("failed") or [],
                           "results": [{"id": r["id"], "exit": r["exit"]} for r in result.get("results") or []]},
                          status=3)
    return result


def _cmd_accept(args, store, service) -> dict:
    ref = _maybe_ref(args, store, service)
    if ref is not None:
        return service.accept(ref, args.quote, config=_config(store))
    # No-task mode: accept is the user's confirmation of the outcome; the
    # following next_phase clears mode.json (design 5.5).
    state = _require_mode_state(store)
    confirm_mod.record(state, "accept", args.quote, confirm_mod.digest(state.get("goal") or ""))
    modes.save(store, state)
    return modes.next_phase(store, verify_ok=lambda record: _quick_verify_ok(
        record, state=state, criteria=state.get("criteria") or [], project_root=store.project_root))


def _cmd_drop(args, store, service) -> dict:
    ref = _maybe_ref(args, store, service)
    if ref is None and args.revive:
        # A dropped task is invisible to the open-task heuristic; revive it
        # when it is the only candidate left.
        tasks = service.top_level()
        if len(tasks) == 1:
            ref = tasks[0][0]["name"]
    if ref is None:
        raise DomainError("task_required", "No open task; run `fstar task create` first", status=3)
    return service.drop(ref, reason=args.reason or "", quote=args.quote or "", revive=args.revive)


def _cmd_archive(args, store, service) -> dict:
    return service.archive(_require_ref(args, store, service), inbox_open=_inbox_open(store))


def _cmd_state(args, store, service) -> dict:
    ref = _maybe_ref(args, store, service)
    mode_state = modes.load(store)
    out = {"task": None, "mode": mode_state["mode"] if mode_state else None,
           "phase": None, "dropped": False, "agenda": None, "verify": None}
    if ref is not None:
        task, directory = service.load(ref)
        out.update(task=task["name"], phase=task["phase"], dropped=bool(task.get("dropped")),
                   subtask=is_subtask_dir(directory), title=task.get("title", ""))
        prd = directory / "prd.md"
        if prd.is_file():
            try:
                criteria = verify_mod.parse_criteria(prd.read_text(encoding="utf-8"))
                out["verify"] = verify_mod.state(task, criteria, project_root=store.project_root, task_dir=directory)
            except DomainError as exc:
                # A malformed criteria line must not make `state` unusable.
                out["verify"] = {"passed": False, "error": exc.code, "message": exc.message}
        if task.get("agenda"):
            out["agenda"] = agenda_mod.render(task)
        return out
    if mode_state is not None:
        out["phase"] = mode_state["phase"]
        out["goal"] = mode_state.get("goal")
        try:
            out["verify"] = verify_mod.state(mode_state, mode_state.get("criteria") or [],
                                             project_root=store.project_root)
        except DomainError as exc:
            out["verify"] = {"passed": False, "error": exc.code, "message": exc.message}
        if mode_state.get("agenda"):
            out["agenda"] = agenda_mod.render(mode_state)
    return out


# --- task -------------------------------------------------------------------

def _cmd_task_create(args, store, service) -> dict:
    if args.fix:
        mode = "fix"
    else:
        mode_state = modes.load(store)
        if mode_state is None:
            raise DomainError("no_mode", "Select a mode first: fstar mode full|fix", status=3)
        if not modes.TABLE[mode_state["mode"]]["task"]:
            raise DomainError("mode_needs_task",
                              "%s does not create tasks" % mode_state["mode"], {"mode": mode_state["mode"]}, status=3)
        mode = mode_state["mode"]
    result = service.create(name=args.name, title=args.title, mode=mode,
                            parent=args.parent, top=args.top, fix=args.fix,
                            session=args.session)
    # The task now carries mode and phase; mode.json would only shadow it.
    modes.clear(store)
    return result


def _cmd_task(args, store, service) -> dict:
    sub = args.task_command
    if sub == "create":
        return _cmd_task_create(args, store, service)
    if sub == "list":
        return [{"name": t["name"], "title": t.get("title", ""), "phase": t["phase"],
                 "dropped": bool(t.get("dropped")), "archived": bool(t.get("archivedAt")),
                 "branch": (t.get("git") or {}).get("branch", "")}
                for t, _ in service.top_level()]
    if sub == "locate":
        return service.locate(branch=args.branch, ref=args.task)
    ref = args.name or _require_ref(args, store, service)
    if sub == "show":
        task, directory = service.load(ref)
        return {"task": task, "path": str(directory)}
    if sub == "step":
        return service.step(ref, args.step_id, args.state)
    if sub == "rebind-branch":
        return service.rebind_branch(ref, args.branch)
    raise DomainError("unknown_command", "No such task subcommand", {"subcommand": sub}, status=2)


# --- agenda -----------------------------------------------------------------

def _cmd_agenda(args, store, service) -> dict:
    ref = _maybe_ref(args, store, service)
    if ref is not None:
        task, directory = service.load(ref)
        holder, persist = task, (lambda: service.save(directory, task))
    else:
        state = _require_mode_state(store)
        holder, persist = state, (lambda: modes.save(store, state))
    if args.agenda_command == "set":
        agenda_mod.set_items(holder, args.titles)
    elif args.agenda_command == "next":
        agenda_mod.advance(holder)
    persist()
    return agenda_mod.render(holder)


# --- knowledge ---------------------------------------------------------------

def _cmd_note(args, store, service) -> dict:
    project = _inbox_project(store)
    if args.note_command == "add":
        ref = _maybe_ref(args, store, service)
        task_name = None
        if ref is not None:
            task, _ = service.load(ref)
            task_name = task["name"]
        line = inbox.add(store.user_home, quote=args.quote, project=project,
                         task=task_name, scene=args.scene or "", everywhere=args.all)
        return {"added": line}
    if args.note_command == "list":
        return inbox.items(store.user_home, project=project, include_all=True)
    if args.note_command == "remove":
        return {"removed": inbox.remove(store.user_home, project=project,
                                        line=args.line, everywhere=args.all)}
    # apply
    if not (args.quote or "").strip():
        raise DomainError("quote_required", "note apply needs the user's confirmation (--quote)", status=3)
    try:
        proposal = json.loads(Path(args.proposal).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise DomainError("invalid_json_file", "Cannot read the proposal file",
                          {"path": args.proposal, "reason": str(exc)}, status=2)
    if not isinstance(proposal, list):
        raise DomainError("invalid_json_file", "The proposal file must hold a list of entries", status=2)
    user_dir = paths.user_knowledge_path(store.user_home)
    project_dir = paths.knowledge_path(store.fstar_root)
    gate = knowledge.quality_gate(proposal, user_dir=user_dir, project_dir=project_dir,
                                  always_budget=ALWAYS_BUDGET)
    if gate["rejected"]:
        raise DomainError("knowledge_rejected", "The proposal did not pass the quality gate",
                          {"problems": gate["rejected"]}, status=3)
    written = knowledge.apply(gate["accepted"], user_dir=user_dir, project_dir=project_dir,
                              lock=store.transaction)
    return {"written": written, "warnings": gate.get("warnings") or [], "hash": gate.get("hash")}


# --- vault -------------------------------------------------------------------

def _cmd_export(args, store) -> dict:
    return vault.export(store.user_home, Path(args.target).expanduser())


def _cmd_import(args, store) -> dict:
    source = Path(args.source).expanduser()
    if not source.exists():
        raise DomainError("file_not_found", "No such vault archive", {"path": str(source)}, status=2)
    if not zipfile.is_zipfile(source):
        text = str(source)
        if text.startswith(("git@", "http://", "https://", "ssh://")) and not (store.user_home / ".git").exists():
            clone = subprocess.run(["git", "clone", "--quiet", text, str(store.user_home)],
                                   capture_output=True, text=True, timeout=300)
            if clone.returncode != 0:
                raise DomainError("vault_clone_failed", "git clone failed", {"output": clone.stderr[-1000:]})
            vault.ensure_ignore(store.user_home)
            return {"cloned": text, "path": str(store.user_home)}
        raise DomainError("vault_invalid", "Not a vault archive (or a git URL for a first import)",
                          {"path": text}, status=2)
    plan = vault.plan_import(store.user_home, source)
    if plan["conflicts"]:
        decisions = {}
        for item in args.decision or []:
            name, _, choice = item.partition("=")
            decisions[name] = choice
        undecided = [c for c in plan["conflicts"] if decisions.get(c) not in ("keep", "take")]
        if undecided:
            raise DomainError("vault_conflicts", "Decide each conflict before importing",
                              {"conflicts": undecided,
                               "hint": "rerun with --decision <path>=keep|take for each"}, status=3)
        return vault.apply_import(store.user_home, plan, decisions=decisions)
    return vault.apply_import(store.user_home, plan)


def _cmd_sync(args, store) -> dict:
    if not args.yes:
        return {"plan": vault.sync_plan(store.user_home)}
    remote = vault.sync_plan(store.user_home)["remote"]
    private = vault.check_private(remote)
    result = vault.sync(store.user_home, confirmed=True, private=private)
    if private is None:
        result["warning"] = "gh could not verify the repository is private; checked manually: %s" % remote
    return result


# --- bug ---------------------------------------------------------------------

def _cmd_bug(args, store) -> dict:
    from .core import bug
    report = bug.collect(store)
    markdown = bug.render(report, args.body or "")
    if args.submit:
        return {"report": markdown, **bug.submit(markdown, quote=args.quote)}
    return {"report": markdown, **bug.save(markdown, store.user_home)}


# --- host bridge --------------------------------------------------------------

def _cmd_hook(args) -> int:
    from .agents.__main__ import main as hook_main
    return hook_main([args.hook_name])


# --- migrate ----------------------------------------------------------------

def _cmd_migrate(args) -> dict:
    from .install.migrate import migrate_to_schema_2, rollback
    target = Path(args.project).expanduser().resolve() if getattr(args, "project", None) else Path.cwd()
    if args.rollback:
        return rollback(target, args.rollback)
    target_schema = args.to_schema or 2  # --dry-run alone previews schema 2
    if target_schema != 2:
        raise DomainError("unsupported_target", "Only --to-schema 2 exists", {"target": target_schema}, status=2)
    return migrate_to_schema_2(target, dry_run=args.dry_run)


# --- init / rebind (project skeleton) ------------------------------------------

def _cmd_init(args) -> dict:
    from .core import project
    target = Path(args.path).expanduser().resolve() if args.path else Path.cwd()
    user_home = Path(args.user_data_root).expanduser().resolve() if getattr(args, "user_data_root", None) \
        else Path.home() / ".fstar"
    result = project.initialize_project(target, user_home, storage=args.storage,
                                        dry_run=args.dry_run, force_separate=args.force_separate)
    if args.dry_run:
        return {"dry_run": True, "root": str(result.root),
                "created": [str(x) for x in result.created],
                "preserved": [str(x) for x in result.preserved],
                "warnings": [w.message for w in result.warnings]}
    # Fill in the 0.15 skeleton next to whatever initialize_project kept;
    # init_skeleton never overwrites an existing file.
    store = TaskStore(target, user_home=user_home)
    skeleton = paths.init_skeleton(store.fstar_root, store.project_id or "")
    host_memory = None
    if args.host_memory == "off":
        # A-042: only the user's explicit choice writes the host setting.
        settings = target / ".claude" / "settings.local.json"
        settings.parent.mkdir(parents=True, exist_ok=True)
        current = {}
        if settings.is_file():
            try:
                current = json.loads(settings.read_text(encoding="utf-8"))
            except ValueError:
                current = {}
        current["autoMemoryEnabled"] = False
        settings.write_text(json.dumps(current, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        host_memory = "off"
    return {"root": str(result.root), "created": [str(p) for p in result.created],
            "preserved": [str(p) for p in result.preserved],
            "warnings": [w.message for w in result.warnings],
            "skeleton_added": [str(p) for p in skeleton],
            "storage": store.storage_mode, "schema": paths.read_schema(store.fstar_root),
            "host_memory": host_memory}


def _cmd_rebind(args) -> dict:
    from .core.project import _handle_rebind
    result = _handle_rebind(args)
    return result if isinstance(result, dict) else {"result": result}


# --- parser --------------------------------------------------------------------

def _add_target(parser):
    parser.add_argument("--task", help="task name; defaults to the session pointer or the single open task")


def register_core_commands(subparsers) -> None:
    mode = subparsers.add_parser("mode")
    mode.add_argument("mode", nargs="?", choices=list(modes.ORDER))
    mode.add_argument("--goal")
    mode.add_argument("--criterion", action="append", default=[], metavar="结果 => 命令")
    mode.add_argument("--quote")
    mode.add_argument("--clear", action="store_true")
    mode.set_defaults(handler=_cmd_mode)

    confirm = subparsers.add_parser("confirm")
    confirm.add_argument("item")
    confirm.add_argument("--quote", required=True)
    confirm.add_argument("--keep", action="append", default=[], help="paths kept by a commit plan")
    _add_target(confirm)
    confirm.set_defaults(handler=_cmd_confirm)

    nxt = subparsers.add_parser("next")
    _add_target(nxt)
    nxt.set_defaults(handler=_cmd_next)

    back = subparsers.add_parser("return")
    back.add_argument("phase", choices=["clarify", "plan", "work", "accept"])
    back.add_argument("--reason", required=True)
    back.add_argument("--quote", required=True)
    _add_target(back)
    back.set_defaults(handler=_cmd_return)

    verify = subparsers.add_parser("verify")
    verify.add_argument("--only", action="append", default=[], metavar="ID")
    verify.add_argument("--baseline", action="store_true")
    _add_target(verify)
    verify.set_defaults(handler=_cmd_verify)

    accept = subparsers.add_parser("accept")
    accept.add_argument("--quote", required=True)
    _add_target(accept)
    accept.set_defaults(handler=_cmd_accept)

    drop = subparsers.add_parser("drop")
    drop.add_argument("--reason")
    drop.add_argument("--quote")
    drop.add_argument("--revive", action="store_true")
    _add_target(drop)
    drop.set_defaults(handler=_cmd_drop)

    archive = subparsers.add_parser("archive")
    _add_target(archive)
    archive.set_defaults(handler=_cmd_archive)

    state = subparsers.add_parser("state")
    _add_target(state)
    state.set_defaults(handler=_cmd_state)

    task = subparsers.add_parser("task")
    task_sub = task.add_subparsers(dest="task_command", required=True)
    create = task_sub.add_parser("create")
    create.add_argument("name")
    create.add_argument("title")
    create.add_argument("--parent")
    create.add_argument("--top", action="store_true")
    create.add_argument("--fix", action="store_true")
    task_sub.add_parser("list")
    show = task_sub.add_parser("show")
    show.add_argument("name", nargs="?")
    locate = task_sub.add_parser("locate")
    locate.add_argument("--branch")
    locate.add_argument("--task")
    step = task_sub.add_parser("step")
    step.add_argument("step_id")
    step.add_argument("state", choices=["todo", "doing", "done"])
    step.add_argument("name", nargs="?")
    rebind_branch = task_sub.add_parser("rebind-branch")
    rebind_branch.add_argument("branch")
    rebind_branch.add_argument("name", nargs="?")
    task.set_defaults(handler=_cmd_task)

    agenda = subparsers.add_parser("agenda")
    agenda_sub = agenda.add_subparsers(dest="agenda_command", required=True)
    agenda_set = agenda_sub.add_parser("set")
    agenda_set.add_argument("titles", nargs="+")
    agenda_sub.add_parser("next")
    agenda_sub.add_parser("show")
    _add_target(agenda)
    agenda.set_defaults(handler=_cmd_agenda)

    note = subparsers.add_parser("note")
    note_sub = note.add_subparsers(dest="note_command", required=True)
    note_add = note_sub.add_parser("add")
    note_add.add_argument("quote")
    note_add.add_argument("--scene", default="")
    note_add.add_argument("--all", action="store_true", help="record under _all.md instead of this project")
    note_sub.add_parser("list")
    note_remove = note_sub.add_parser("remove")
    note_remove.add_argument("line", type=int)
    note_remove.add_argument("--all", action="store_true")
    note_apply = note_sub.add_parser("apply")
    note_apply.add_argument("proposal")
    note_apply.add_argument("--quote", required=True)
    note.set_defaults(handler=_cmd_note)

    export = subparsers.add_parser("export")
    export.add_argument("target")
    export.set_defaults(handler=_cmd_export)

    imp = subparsers.add_parser("import")
    imp.add_argument("source")
    imp.add_argument("--decision", action="append", default=[], metavar="path=keep|take")
    imp.set_defaults(handler=_cmd_import)

    sync = subparsers.add_parser("sync")
    sync.add_argument("--yes", action="store_true")
    sync.set_defaults(handler=_cmd_sync)

    hook = subparsers.add_parser("hook")
    hook.add_argument("hook_name", choices=["session-context", "prompt-context", "pre-tool",
                                            "worker-result", "turn-end"])
    hook.set_defaults(handler=_cmd_hook, passthrough=True)

    init = subparsers.add_parser("init")
    init.add_argument("path", nargs="?", default=".")
    init.add_argument("--storage", choices=["project-shared", "project-local", "user-directory"])
    init.add_argument("--force-separate", action="store_true")
    init.add_argument("--host-memory", choices=["off"],
                      help="write autoMemoryEnabled:false to .claude/settings.local.json (A-042)")
    init.add_argument("--dry-run", action="store_true")
    init.set_defaults(handler=_cmd_init)

    migrate = subparsers.add_parser("migrate")
    migrate.add_argument("--to-schema", type=int)
    migrate.add_argument("--dry-run", action="store_true")
    migrate.add_argument("--rollback", metavar="ID")
    migrate.set_defaults(handler=_cmd_migrate)

    bug = subparsers.add_parser("bug")
    bug.add_argument("--body", help="what happened, expected, actual, environment")
    bug.add_argument("--submit", action="store_true")
    bug.add_argument("--quote")
    bug.set_defaults(handler=_cmd_bug)

    rebind = subparsers.add_parser("rebind")
    rebind.add_argument("path")
    rebind.set_defaults(handler=_cmd_rebind)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="fstar", description="fstar workflow")
    parser.add_argument("--project")
    parser.add_argument("--user-data-root")
    parser.add_argument("--runtime-root")
    parser.add_argument("--session")
    parser.add_argument("--json", action="store_true")
    subparsers = parser.add_subparsers(dest="command", required=True)
    register_core_commands(subparsers)
    try:
        from .install import installer
        installer.register_commands(subparsers)
    except ImportError as exc:
        print("fstar: module_unavailable: install.installer (%s)" % exc, file=sys.stderr)
    return parser


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["--version"]:
        from . import CLI_VERSION
        print("fstar %s" % CLI_VERSION)
        return 0
    parser = build_parser()
    args = parser.parse_args(argv)
    handler = getattr(args, "handler", None)
    if handler is None:
        for name in (OPTIONAL_HANDLER_ATTR, "_fstar_project_handler"):
            handler = getattr(args, name, None)
            if handler is not None:
                break
    if handler is None:
        print("fstar: no_handler: %s" % getattr(args, "command", "?"), file=sys.stderr)
        return 2
    try:
        # The store is created only for handlers that need it: `hook` must
        # pass through in an uninitialized project (A-015).
        takes = set(inspect.signature(handler).parameters)
        kwargs = {"args": args}
        if "store" in takes or "service" in takes:
            store = _store(args)
            kwargs["store"] = store
            if "service" in takes:
                kwargs["service"] = TaskService(store)
        result = handler(**kwargs)
        if isinstance(result, int):
            return result
        print(json.dumps(result, ensure_ascii=False, indent=2, default=str) if args.json else _human(result))
        return 0
    except DomainError as exc:
        if getattr(args, "json", False):
            print(json.dumps(exc.as_dict(), ensure_ascii=False), file=sys.stderr)
        else:
            print("fstar: %s: %s" % (exc.code, exc.message), file=sys.stderr)
            if exc.details:
                print(json.dumps(exc.details, ensure_ascii=False), file=sys.stderr)
        return exc.status
    except OSError as exc:
        print("fstar: io_error: %s" % exc, file=sys.stderr)
        return 1


def _human(result) -> str:
    if isinstance(result, list):
        if not result:
            return "(empty)"
        if all(isinstance(x, dict) for x in result):
            return "\n".join("  ".join("%s" % v for k, v in x.items() if not isinstance(v, (dict, list)))
                             or str(x) for x in result)
        return "\n".join(str(x) for x in result)
    return json.dumps(result, ensure_ascii=False, indent=2, default=str)
