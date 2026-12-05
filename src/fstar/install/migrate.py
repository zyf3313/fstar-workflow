"""Schema 1 -> 2 migration with snapshots and rollback (design 11.1, A-028).

Active tasks are rewritten to the 20-field schema; archived tasks are left
untouched (the new kernel only reads their name/title/branch/date). The
original task.json files are snapshotted under data_root/migrations/<id>/
so `migrate --rollback <id>` restores them and puts the schema marker back.
"""
from __future__ import annotations

import json
import re
import shutil
import time
from pathlib import Path

from ..core import models, paths
from ..core.models import DomainError
from ..core.store import TaskStore

PHASE_MAP = {"planning": "clarify", "clarify": "clarify", "in_progress": "work",
             "work": "work", "awaiting_acceptance": "accept", "accept": "accept",
             "completed": "archive", "archive": "archive"}
EVENT_MAP = {"created": "created", "mode": "mode", "phase": "phase", "confirm": "confirm",
             "return": "return", "accept": "accept", "drop": "drop", "revive": "revive",
             "archive": "archive", "started": "phase", "accepted": "accept",
             "completed": "archive"}


def _task_json_files(root: Path) -> list:
    if not (root / "tasks").is_dir():
        return []
    found = [p for p in sorted((root / "tasks").glob("*/task.json"))]
    found += sorted((root / "tasks").glob("*/subtasks/*/task.json"))
    return found


def _convert(old: dict, subtask: bool, has_prd: bool) -> dict:
    phase = PHASE_MAP.get(old.get("phase"), "clarify")
    if not has_prd:
        # C-181: without a new-format prd.md the task restarts at clarify.
        phase = "clarify"
    task = models.new_task(old.get("name") or "task", old.get("title") or old.get("name") or "task",
                           "full", now=old.get("createdAt") or models.now_iso(),
                           git=None if subtask else {"branch": old.get("branch") or "",
                                                     "base": old.get("base_branch") or "",
                                                     "worktree": old.get("worktree_path") or "",
                                                     "commit": old.get("commit") or ""},
                           subtask=subtask)
    task["phase"] = phase
    if old.get("origin"):
        task["origin"] = old["origin"]
    if old.get("archivedAt"):
        task["archivedAt"] = old["archivedAt"]
    if old.get("completedAt"):
        task["completedAt"] = old["completedAt"]
    for record in old.get("events") or []:
        mapped = EVENT_MAP.get(record.get("type"))
        if mapped and isinstance(record.get("at"), str):
            entry = {"type": mapped, "at": record["at"]}
            for key in ("to", "item", "reason", "from"):
                if record.get(key):
                    entry[key] = record[key]
            task["events"].append(entry)
    if old.get("acceptance"):
        task["events"].append({"type": "accept", "at": models.now_iso()})
    # No confirmations survive: the exit gates list what the user must
    # re-confirm (C-181 pending re-confirmation).
    return task


def migrate_to_schema_2(project_root: Path, *, dry_run: bool = False) -> dict:
    store = TaskStore(project_root)
    schema = paths.read_schema(store.fstar_root)
    if schema == 2:
        raise DomainError("already_schema_2", "This project already uses schema 2", status=3)
    if schema != 1:
        raise DomainError("project_not_initialized", "No schema 1 project found here", status=2)
    files = _task_json_files(store.fstar_root)
    plan = []
    for path in files:
        old = json.loads(path.read_text(encoding="utf-8"))
        subtask = path.parent.parent.name == "subtasks"
        has_prd = (path.parent / "prd.md").is_file()
        converted = _convert(old, subtask, has_prd)
        models.validate_task(converted, subtask=subtask)
        plan.append({"path": path, "old": old, "new": converted})
    summary = [{"task": p["new"]["name"], "phase": p["new"]["phase"],
                "subtask": p["path"].parent.parent.name == "subtasks"} for p in plan]
    if dry_run:
        return {"dry_run": True, "tasks": summary,
                "archived_untouched": bool((store.fstar_root / "archive").is_dir())}
    migration_id = "m%s" % int(time.time())
    snapshot = store.fstar_root / "migrations" / migration_id
    snapshot.mkdir(parents=True)
    for item in plan:
        relative = item["path"].relative_to(store.fstar_root)
        backup = snapshot / relative
        backup.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(item["path"], backup)
        item["path"].write_text(json.dumps(item["new"], ensure_ascii=False, indent=2) + "\n",
                                encoding="utf-8")
    marker = paths.schema_path(store.fstar_root)
    marker.write_text("2\n", encoding="utf-8")
    (snapshot / "manifest.json").write_text(json.dumps(
        {"id": migration_id, "at": models.now_iso(), "tasks": summary,
         "schema_before": 1}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {"migration": migration_id, "tasks": summary,
            "snapshot": str(snapshot),
            "archived_untouched": bool((store.fstar_root / "archive").is_dir()),
            "next": ("0.14 的确认不沿用（C-181）：每个任务的下一次 fstar next 会列出需要补的确认项，"
                     "按清单向用户确认一次即可继续；回退用 fstar migrate --rollback %s" % migration_id)}


def rollback(project_root: Path, migration_id: str) -> dict:
    if not re.fullmatch(r"m\d+", migration_id or ""):
        raise DomainError("invalid_migration", "Migration id looks like m1700000000", status=2)
    store = TaskStore(project_root)
    snapshot = store.fstar_root / "migrations" / migration_id
    if not snapshot.is_dir():
        raise DomainError("migration_not_found", "No such migration snapshot",
                          {"id": migration_id}, status=2)
    restored = []
    for path in sorted(snapshot.rglob("task.json")):
        relative = path.relative_to(snapshot)
        target = store.fstar_root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, target)
        restored.append(str(relative))
    paths.schema_path(store.fstar_root).write_text("1\n", encoding="utf-8")
    shutil.rmtree(snapshot)
    return {"rolled_back": migration_id, "restored": restored}
