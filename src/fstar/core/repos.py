"""Multi-repository tasks and the user-level repo registry (design 5.9, ADR-009).

A task in the main project declares the other repositories it changes. The
registry maps each repository path to that task, so a session opened inside
a child repository can find the task it belongs to.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Optional

from .models import DomainError
from .store import atomic_write_json


def _read(path: Path) -> dict:
    if not path.is_file():
        return {"schema": "fstar.repos.v1", "repos": {}}
    try:
        with path.open("r", encoding="utf-8") as stream:
            data = json.load(stream)
    except (OSError, json.JSONDecodeError) as exc:
        raise DomainError("corrupt_repo_registry", "repos.json is unreadable; run `fstar doctor`",
                          {"path": str(path), "reason": str(exc)})
    if not isinstance(data, dict) or not isinstance(data.get("repos"), dict):
        raise DomainError("corrupt_repo_registry", "repos.json is invalid; run `fstar doctor`", {"path": str(path)})
    return data


def register(store, task: dict, task_dir: Path) -> None:
    path = store.repo_registry_path()
    data = _read(path)
    data["repos"] = {key: value for key, value in data["repos"].items() if value.get("task_id") != task["id"]}
    for repo in task.get("repos") or []:
        key = str(Path(repo["path"]).expanduser().resolve())
        data["repos"][key] = {"project_root": str(store.project_root), "task_id": task["id"],
                              "task_name": task["name"], "repo": repo["name"], "task_path": str(task_dir)}
    atomic_write_json(path, data)


def unregister(store, task_id: str) -> None:
    path = store.repo_registry_path()
    if not path.is_file():
        return
    data = _read(path)
    kept = {key: value for key, value in data["repos"].items() if value.get("task_id") != task_id}
    if kept != data["repos"]:
        data["repos"] = kept
        atomic_write_json(path, data)


def lookup(registry_path: Path, cwd: Path) -> Optional[dict]:
    """The registered task for ``cwd`` or any of its parents."""
    data = _read(registry_path)
    current = Path(cwd).resolve()
    for candidate in (current,) + tuple(current.parents):
        hit = data["repos"].get(str(candidate))
        if hit:
            return dict(hit, repo_root=str(candidate))
    return None


def parse_repo(text: str) -> dict:
    """``name=path`` or ``name=path@branch`` from the command line."""
    if "=" not in text:
        raise DomainError("invalid_repo", "A repo is written as name=path or name=path@branch", {"repo": text})
    name, rest = text.split("=", 1)
    path, _, branch = rest.partition("@")
    if not name or not path:
        raise DomainError("invalid_repo", "A repo needs a name and a path", {"repo": text})
    resolved = Path(path).expanduser()
    if not resolved.is_dir():
        raise DomainError("invalid_repo", "Repo path does not exist", {"repo": text})
    if not branch:
        from . import gitinfo
        info = gitinfo.repo_info(resolved) or {}
        branch = info.get("branch") or ""
    if not branch:
        raise DomainError("invalid_repo", "Could not tell the repo's branch; write name=path@branch", {"repo": text})
    return {"name": name, "path": str(resolved.resolve()), "branch": branch}
