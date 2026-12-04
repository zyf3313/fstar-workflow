"""A-009: multi-repo tasks run commands per repo and are found from a child repo."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from fstar.core import confirm as confirm_mod
from fstar.core import paths, repos, verify
from fstar.core import phases as phases_mod
from fstar.core.store import TaskStore
from fstar.core.tasks import TaskService
from tests.v2_fixtures import Project, git_repo


class MultiRepoTests(unittest.TestCase):
    def setUp(self):
        self.project = Project()
        self.addCleanup(self.project.cleanup)
        base = self.project.root.parent
        self.api = git_repo(base / "api", "feat/refund")
        self.web = git_repo(base / "web", "feat/refund")
        self.service = TaskService(self.project.store, git_info=lambda p: {"branch": "feat/refund", "base": "main", "worktree": "", "commit": "c"})
        self.service.create(name="refund", title="退款", mode="full",
                            repos_spec=["api=%s" % self.api, "web=%s@feat/refund" % self.web])

    def test_repos_recorded_with_branch(self):
        task, _ = self.service.load("refund")
        self.assertEqual([(r["name"], r["branch"]) for r in task["repos"]], [("api", "feat/refund"), ("web", "feat/refund")])

    def test_child_repo_finds_task(self):
        hit = repos.lookup(self.project.store.repo_registry_path(), self.web / "src")
        self.assertEqual(hit["task_name"], "refund")
        self.assertEqual(hit["repo"], "web")
        self.assertIsNone(repos.lookup(self.project.store.repo_registry_path(), self.project.root.parent / "elsewhere"))

    def test_commands_run_in_their_repo(self):
        task, directory = self.service.load("refund")
        criteria = verify.parse_criteria("## 验收标准\n\n- A-001 接口 → api: `pwd`\n- A-002 页面 → web: `pwd`\n")
        seen = []
        def runner(command, cwd, timeout):
            seen.append(Path(cwd).resolve())
            return {"exit": 0, "ms": 1, "tail": ""}
        verify.run(task, criteria, project_root=self.project.root, timeout=5, task_dir=directory, runner=runner)
        self.assertEqual(seen, [self.api.resolve(), self.web.resolve()])

    def test_dirty_repo_is_seen(self):
        from fstar.core import gitinfo
        (self.web / "new.txt").write_text("x\n", encoding="utf-8")
        self.assertIn("new.txt", gitinfo.dirty_paths(self.web))


class MultiRepoGateTests(unittest.TestCase):
    """A-009: a dirty sub-repo blocks leaving work (review CONFIRMED 5)."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        base = Path(self._tmp.name)
        self.main = git_repo(base / "main", branch="main")
        self.web = git_repo(base / "web", branch="main")
        boot = TaskStore(self.main, user_home=base / "user", runtime_root=base / "runtime")
        paths.init_skeleton(boot.fstar_root, boot.project_id)
        store = TaskStore(self.main, user_home=base / "user", runtime_root=base / "runtime")
        self.store = store
        self.service = TaskService(store)
        self.service.create(name="cross", title="跨仓", mode="full",
                            repos_spec=["web=%s@main" % self.web])
        task, directory = self.service.load("cross")
        task["phase"] = "work"
        task["verify"] = {"results": [{"id": "A-001", "repo": "", "command": "true", "exit": 0, "ms": 1, "tail": ""}],
                          "manual": [], "bases": {}, "digests": {}}
        task["confirmations"] = []
        task["review"] = {"verdict": "pass", "by": "fstar-check", "at": "2026-01-01T00:00:00Z", "summary": "ok"}
        confirm_mod.record(task, "commit-plan", "ok", confirm_mod.digest("[]"))
        store.write(directory, task)
        self.directory = directory

    def test_dirty_subrepo_blocks_next(self):
        (self.web / "dirty.txt").write_text("x\n", encoding="utf-8")
        problems = phases_mod.exit_problems(self.service.context(*self.service.load("cross")))
        self.assertTrue(any(p.get("reason") == "dirty_repo" and p.get("repo") == "web" for p in problems))

    def test_clean_subrepo_passes(self):
        problems = [p for p in phases_mod.exit_problems(self.service.context(*self.service.load("cross")))
                    if p.get("reason") == "dirty_repo"]
        self.assertEqual([], problems)
