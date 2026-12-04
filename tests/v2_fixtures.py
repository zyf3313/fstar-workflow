"""Shared fixtures for the 0.15 test modules: an isolated project and store."""
from __future__ import annotations

import tempfile
from pathlib import Path

from fstar.core import confirm
from fstar.core.models import new_task
from fstar.core.store import TaskStore

GIT = {"branch": "feat/x", "base": "main", "worktree": "", "commit": "abc"}

PRD_FULL = """# 任务

## 目标

做一件事。

## 范围

只做这件事。

## 需求

- R1 第一条需求

## 验收标准

- A-001 跑通 → `true`

## 待定

**阻塞：** 无。

## 执行记录

（执行中追加。）
"""

PRD_FIX = """# 修复

## 问题

页面报错。

## 复现

点按钮。

## 根因

空指针。

## 修复思路

加判断。

## 验收标准

- A-001 回归 → `true`

## 待定

**阻塞：** 无。

## 执行记录

"""


class Project:
    def __init__(self):
        self._tmp = tempfile.TemporaryDirectory()
        base = Path(self._tmp.name).resolve()
        # Resolve once: on macOS TMPDIR may sit behind a symlink (/var ->
        # /private/var); TaskStore resolves internally, so the fixture must
        # hand out the same resolved prefix everywhere.
        self.root = base / "project"
        (self.root / ".fstar").mkdir(parents=True)
        (self.root / ".fstar" / ".schema-version").write_text("2\n", encoding="utf-8")
        self.user = base / "user"
        self.runtime = base / "runtime"
        self.store = TaskStore(self.root, user_home=self.user, runtime_root=self.runtime)

    def cleanup(self):
        self._tmp.cleanup()

    def task(self, name="refund", mode="full", prd=None, subtask_of=None):
        subtask = subtask_of is not None
        task = new_task(name, name, mode, now="2026-12-04T00:00:00Z",
                        git=None if subtask else dict(GIT), subtask=subtask)
        if subtask:
            directory = subtask_of / "subtasks" / name
        else:
            directory = self.store.tasks_root / name
        directory.mkdir(parents=True)
        (directory / "prd.md").write_text(prd or (PRD_FIX if mode == "fix" else PRD_FULL), encoding="utf-8")
        self.store.write(directory, task)
        return task, directory

    def confirm(self, task, directory, item, quote="可以"):
        fingerprint = confirm.current_fingerprint(item, directory, self.root)
        return confirm.record(task, item, quote, fingerprint, now="2026-12-04T00:00:01Z")


def git(*args, cwd):
    import os, subprocess
    env = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull,
               GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
    return subprocess.run(["git", *args], cwd=str(cwd), check=True, capture_output=True, text=True, env=env).stdout


def git_repo(path, branch="feat/x"):
    path.mkdir(parents=True, exist_ok=True)
    git("init", "-q", "-b", "main", cwd=path)
    (path / "README").write_text("r\n", encoding="utf-8")
    git("add", "-A", cwd=path)
    git("commit", "-q", "-m", "init", cwd=path)
    if branch != "main":
        git("checkout", "-q", "-b", branch, cwd=path)
    return path
