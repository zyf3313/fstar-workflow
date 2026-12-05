"""Tasks: create, group by branch, subtasks, drop, accept, archive (design 5.7).

The phase engine (phases.py) decides whether a task may move; this module
owns where tasks live and how they relate. Parent/child is the directory
layout only: a child lives in its parent's subtasks/ folder, one level deep.
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Callable, List, Optional

from . import confirm, gitinfo, phases, plan_table, repos
from . import verify as verify_mod
from .models import DomainError, event, new_task, now_iso, valid_name
from .store import TaskStore, atomic_write_json, is_subtask_dir

DEFAULT_BRANCHES = ("main", "master")


class TaskService:
    def __init__(self, store: TaskStore, *, clock: Optional[Callable[[], str]] = None,
                 git_info: Optional[Callable[[Path], Optional[dict]]] = None):
        self.store = store
        self.clock = clock or now_iso
        self.git_info = git_info or gitinfo.repo_info

    # --- lookup ----------------------------------------------------------
    def task_dir(self, ref: str) -> Path:
        return self.store.resolve(ref)

    def load(self, ref: str):
        directory = self.task_dir(ref)
        return self.store._read_path(directory / "task.json"), directory

    def save(self, directory: Path, task: dict) -> None:
        self.store.write(directory, task)

    def top_level(self) -> List[tuple]:
        found = []
        if not self.store.tasks_root.exists():
            return found
        for path in sorted(self.store.tasks_root.glob("*/task.json")):
            found.append((self.store._read_path(path), path.parent))
        return found

    def children(self, directory: Path) -> List[tuple]:
        folder = directory / "subtasks"
        if not folder.is_dir():
            return []
        return [(self.store._read_path(p), p.parent) for p in sorted(folder.glob("*/task.json"))]

    def child_summary(self, directory: Path) -> List[dict]:
        summary = []
        for task, child_dir in self.children(directory):
            summary.append({"name": task["name"], "mode": task["mode"], "phase": task["phase"],
                            "done": bool(task.get("completedAt") or task.get("dropped")),
                            "dropped": bool(task.get("dropped"))})
        return summary

    def parent_of(self, directory: Path) -> Optional[Path]:
        return directory.parent.parent if is_subtask_dir(directory) else None

    # --- create ----------------------------------------------------------
    def open_on_branch(self, branch: str) -> Optional[tuple]:
        if not branch:
            return None
        for task, directory in self.top_level():
            if (task.get("git") or {}).get("branch") == branch and not task.get("dropped") \
                    and task["phase"] != "archive":
                return task, directory
        return None

    def create(self, *, name: str, title: str, mode: str, category: Optional[str] = None,
               parent: Optional[str] = None, top: bool = False, fix: bool = False,
               repos_spec: Optional[list] = None, session: Optional[str] = None) -> dict:
        if not valid_name(name):
            raise DomainError("invalid_name", "Task name must be a safe directory name", {"name": name})
        if fix:
            mode = "fix"
        stamp = self.clock()
        with self.store.transaction():
            if parent:
                parent_task, parent_dir = self.load(parent)
                if is_subtask_dir(parent_dir):
                    raise DomainError("nesting_forbidden", "Subtasks are one level deep", {"parent": parent}, status=3)
                if fix and parent_task["phase"] != "accept":
                    raise DomainError("fix_subtask_phase", "A fix subtask is created while its parent is in accept",
                                      {"parent_phase": parent_task["phase"]}, status=3)
                if not fix:
                    raise DomainError("subtask_from_plan",
                                      "Deliverable subtasks are created from plan.md when leaving plan; use --fix during accept",
                                      {"parent": parent}, status=3)
                directory = parent_dir / "subtasks" / name
                if directory.exists():
                    raise DomainError("task_exists", "A subtask with this name exists", {"name": name})
                task = new_task(name, title, mode, now=stamp, category=category, subtask=True)
            else:
                info = self.git_info(self.store.project_root) or {}
                branch = info.get("branch", "")
                existing = None if (top or branch in DEFAULT_BRANCHES) else self.open_on_branch(branch)
                if existing is not None:
                    raise DomainError("branch_has_task",
                                      "This branch already has an open top-level task; ask the user, then pass --parent or --top",
                                      {"branch": branch, "task": existing[0]["name"]}, status=3)
                directory = self.store.tasks_root / name
                if directory.exists():
                    raise DomainError("task_exists", "A task with this name exists", {"name": name})
                git = {"branch": branch, "base": info.get("base", ""), "worktree": info.get("worktree", ""),
                       "commit": info.get("commit", "")}
                task = new_task(name, title, mode, now=stamp, category=category, git=git)
                if repos_spec:
                    task["repos"] = [repos.parse_repo(spec) for spec in repos_spec]
            event(task, "created", now=stamp)
            event(task, "mode", now=stamp, to=mode)
            directory.mkdir(parents=True)
            self.save(directory, task)
            if task.get("repos"):
                repos.register(self.store, task, directory)
            if session:
                self.store.set_current(session, directory, task["id"])
        return {"task": task, "path": str(directory)}

    def subtasks_from_plan(self, task: dict, directory: Path, *, stamp: str) -> List[str]:
        created = []
        for step in plan_table.load(directory / "plan.md"):
            if step["kind"] != "subtask":
                continue
            child_dir = directory / "subtasks" / step["name"]
            if child_dir.exists():
                continue
            child = new_task(step["name"], step["name"], "full", now=stamp, subtask=True)
            event(child, "created", now=stamp, step=step["id"])
            child_dir.mkdir(parents=True)
            self.save(child_dir, child)
            created.append(step["name"])
        return created

    # --- phase moves -------------------------------------------------------
    def context(self, task: dict, directory: Path, *, config: Optional[dict] = None,
                inbox_open: Optional[Callable[[], bool]] = None) -> phases.Context:
        subtask = is_subtask_dir(directory)
        project_root = self.store.project_root
        exclude = [gitinfo.relative_inside(self.store.fstar_root, project_root) or ""]

        def dirty():
            return gitinfo.dirty_paths(project_root, exclude=[e for e in exclude if e])

        def repo_dirty():
            found = {}
            for repo in task.get("repos") or []:
                root = Path(repo["path"]).expanduser()
                changed = gitinfo.dirty_paths(root)
                if changed:
                    found[repo["name"]] = changed
            return found

        def verify_state():
            prd = directory / "prd.md"
            if not prd.is_file():
                return {"passed": False, "reason": "no_prd"}
            criteria = verify_mod.parse_criteria(prd.read_text(encoding="utf-8"))
            result = verify_mod.state(task, criteria, project_root=project_root, task_dir=directory)
            if not result.get("passed") or task["phase"] != "accept":
                return result
            for child, child_dir in self.children(directory):
                if child.get("dropped"):
                    continue
                child_prd = child_dir / "prd.md"
                if not child_prd.is_file():
                    return {"passed": False, "reason": "subtask_no_prd", "failed": [child["name"]]}
                child_criteria = verify_mod.parse_criteria(child_prd.read_text(encoding="utf-8"))
                child_state = verify_mod.state(child, child_criteria, project_root=project_root, task_dir=child_dir)
                if not child_state.get("passed"):
                    return {"passed": False, "reason": "subtask_" + child_state.get("reason", "failed"),
                            "failed": [child["name"]]}
            return result

        def plan_problems():
            ids = verify_mod.criteria_ids(directory / "prd.md")
            try:
                steps = plan_table.load(directory / "plan.md")
            except DomainError as exc:
                return [{"check": "plan_table", "reason": exc.code, "message": exc.message,
                         "details": exc.details}]
            return plan_table.problems(steps, ids)

        return phases.Context(store=self.store, task=task, task_dir=directory, project_root=project_root,
                              subtask=subtask, config=config, dirty=dirty, verify_state=verify_state,
                              plan_problems=plan_problems, children=lambda: self.child_summary(directory),
                              inbox_open=inbox_open, repo_dirty=repo_dirty)

    def next(self, ref: str, *, config: Optional[dict] = None,
             inbox_open: Optional[Callable[[], bool]] = None) -> dict:
        with self.store.transaction():
            task, directory = self.load(ref)
            if task.get("dropped"):
                raise DomainError("task_dropped", "Revive the task before moving it", status=3)
            moved = phases.next_phase(self.context(task, directory, config=config, inbox_open=inbox_open),
                                      now=self.clock())
            if moved["from"] == "plan":
                moved["subtasks"] = self.subtasks_from_plan(task, directory, stamp=self.clock())
                steps = plan_table.load(directory / "plan.md")
                if steps:
                    task["plan"] = {"items": {s["id"]: "todo" for s in steps if s["kind"] == "item"}}
            self.save(directory, task)
        return moved

    def return_to(self, ref: str, phase: str, *, reason: str, quote: str) -> dict:
        with self.store.transaction():
            task, directory = self.load(ref)
            result = phases.return_to(task, phase, reason=reason, quote=quote,
                                      subtask=is_subtask_dir(directory), now=self.clock())
            self.save(directory, task)
        return result

    def confirm(self, ref: str, item: str, quote: str, *, keep: Optional[list] = None) -> dict:
        with self.store.transaction():
            task, directory = self.load(ref)
            payload = None
            if item == "commit-plan":
                payload = json.dumps(sorted(keep or []))
            elif item == "accept":
                payload = json.dumps((task.get("verify") or {}).get("digests") or {}, sort_keys=True)
            fingerprint = confirm.current_fingerprint(item, directory, self.store.project_root, payload)
            entry = confirm.record(task, item, quote, fingerprint, now=self.clock())
            if keep:
                entry["keep"] = sorted(keep)
            event(task, "confirm", now=self.clock(), item=item)
            self.save(directory, task)
        return entry

    def _rerun_verify(self, task: dict, directory: Path, config: Optional[dict]) -> None:
        """Accept re-runs the acceptance commands instead of trusting old records."""
        from . import paths as paths_mod
        prd = directory / "prd.md"
        if not prd.is_file():
            return
        try:
            criteria = verify_mod.parse_criteria(prd.read_text(encoding="utf-8"))
        except DomainError:
            return
        if criteria:
            verify_mod.run(task, criteria, project_root=self.store.project_root,
                           timeout=paths_mod.verify_timeout(config or {}), task_dir=directory)

    def accept(self, ref: str, quote: str, *, config: Optional[dict] = None) -> dict:
        with self.store.transaction():
            task, directory = self.load(ref)
            if task["phase"] != "accept":
                raise DomainError("not_in_accept", "accept is used in the accept phase", {"phase": task["phase"]}, status=3)
            confirm.record(task, "accept", quote, confirm.digest(task["id"] + self.clock()), now=self.clock())
            self._rerun_verify(task, directory, config)
            for child, child_dir in self.children(directory):
                if not child.get("dropped"):
                    self._rerun_verify(child, child_dir, config)
                    self.save(child_dir, child)  # persist the rerun result
            # Keep the in-memory task: it carries the just-recorded accept
            # confirmation and the fresh verify record. Reloading here would
            # discard the confirmation and make accept refuse itself.
            ctx = self.context(task, directory, config=config)
            problems = [p for p in phases.exit_problems(ctx)]
            if problems:
                raise DomainError("exit_check_failed", "Cannot accept yet", {"phase": "accept", "problems": problems}, status=3)
            event(task, "accept", now=self.clock())
            if ctx.subtask:
                task["completedAt"] = self.clock()
                result = {"accepted": True, "done": True}
            else:
                from .models import transition
                transition(task, "archive", now=self.clock())
                result = {"accepted": True, "phase": "archive"}
            self.save(directory, task)
        return result

    # --- plan steps --------------------------------------------------------
    def step(self, ref: str, step_id: str, state: str) -> dict:
        with self.store.transaction():
            task, directory = self.load(ref)
            items = (task.get("plan") or {}).get("items") or {}
            if step_id not in items:
                raise DomainError("unknown_step", "No such task item in plan.md", {"step": step_id, "items": sorted(items)})
            if state not in ("todo", "doing", "done"):
                raise DomainError("invalid_step_state", "state is todo, doing or done", {"state": state})
            items[step_id] = state
            self.save(directory, task)
        return {"step": step_id, "state": state}

    # --- drop / revive / archive ------------------------------------------
    def drop(self, ref: str, *, reason: str, quote: str, revive: bool = False) -> dict:
        with self.store.transaction():
            task, directory = self.load(ref)
            stamp = self.clock()
            if revive:
                if not task.get("dropped"):
                    raise DomainError("not_dropped", "The task is not dropped", status=3)
                confirm.record(task, "return", quote, confirm.digest("revive|" + stamp), now=stamp)
                task["dropped"] = None
                event(task, "revive", now=stamp)
            else:
                if not (reason or "").strip():
                    raise DomainError("reason_required", "drop needs a reason (--reason)", status=3)
                confirm.record(task, "return", quote, confirm.digest("drop|" + reason), now=stamp)
                task["dropped"] = {"at": stamp, "reason": reason.strip()}
                event(task, "drop", now=stamp, reason=reason.strip())
            self.save(directory, task)
        return {"dropped": not revive}

    def archive(self, ref: str, *, inbox_open: Optional[Callable[[], bool]] = None) -> dict:
        with self.store.transaction():
            task, directory = self.load(ref)
            if is_subtask_dir(directory):
                raise DomainError("archive_parent", "Subtasks are archived with their parent", status=3)
            if task["phase"] != "archive":
                raise DomainError("not_in_archive", "Only a task in the archive phase is archived",
                                  {"phase": task["phase"]}, status=3)
            problems = phases.exit_problems(self.context(task, directory, inbox_open=inbox_open))
            if problems:
                raise DomainError("exit_check_failed", "Cannot archive yet", {"phase": "archive", "problems": problems}, status=3)
            stamp = self.clock()
            task["archivedAt"] = stamp
            event(task, "archive", now=stamp)
            for child, child_dir in self.children(directory):
                child["archivedAt"] = stamp
                self.save(child_dir, child)
            self.save(directory, task)
            target = self.store.archive_root / stamp[:7] / directory.name
            if target.exists():
                raise DomainError("archive_exists", "An archived task with this name exists this month", {"path": str(target)})
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(directory), str(target))
            repos.unregister(self.store, task["id"])
            self.store.clear_tree_pointers({task["id"]})
        return {"archived": True, "path": str(target)}

    # --- branch -----------------------------------------------------------
    def rebind_branch(self, ref: str, branch: str) -> dict:
        with self.store.transaction():
            task, directory = self.load(ref)
            if is_subtask_dir(directory):
                raise DomainError("subtask_branch", "A subtask uses its parent's branch", status=3)
            info = self.git_info(self.store.project_root) or {}
            task["git"] = {"branch": branch, "base": task["git"].get("base") or info.get("base", ""),
                           "worktree": info.get("worktree", "") or task["git"].get("worktree", ""),
                           "commit": info.get("commit", "") or task["git"].get("commit", "")}
            self.save(directory, task)
        return task["git"]

    def locate(self, *, branch: Optional[str] = None, ref: Optional[str] = None) -> List[dict]:
        if ref:
            task, directory = self.load(ref)
            return [{"name": task["name"], "path": str(directory), "phase": task["phase"]}]
        hits = []
        for task, directory in self.top_level():
            if not branch or (task.get("git") or {}).get("branch") == branch:
                hits.append({"name": task["name"], "path": str(directory), "phase": task["phase"],
                             "branch": (task.get("git") or {}).get("branch", "")})
        return hits
