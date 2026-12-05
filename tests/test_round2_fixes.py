"""Regression tests for the round-2 e2e findings (A3, A4, A7, A13, quick goal)."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from fstar.core import knowledge, models, verify
from fstar.core.tasks import TaskService
from tests.v2_fixtures import Project

ROOT = Path(__file__).resolve().parents[1]


class SiblingFreshnessTests(unittest.TestCase):
    """A3: a sibling subtask writing its task.json is not a code change."""

    def test_exclusions_cover_the_whole_data_root(self):
        project = Project()
        self.addCleanup(project.cleanup)
        child = project.store.tasks_root / "parent" / "subtasks" / "a"
        child.mkdir(parents=True)
        excluded = verify._exclusions(child, project.root)[None]
        self.assertIn(".fstar", excluded)
        self.assertIn(".fstar/tasks/parent/subtasks/a", excluded)


class AgendaShapeTests(unittest.TestCase):
    """A13-1: agenda.current is an item id (or null once finished)."""

    def test_task_with_agenda_validates(self):
        task = models.new_task("t", "t", "full", now="2026-01-01T00:00:00Z",
                               git={"branch": "", "base": "", "worktree": "", "commit": ""})
        task["agenda"] = {"items": [{"id": "G-01", "title": "x", "status": "pending"}], "current": "G-01"}
        models.validate_task(task)
        task["agenda"]["current"] = None
        models.validate_task(task)
        task["agenda"]["current"] = 3
        with self.assertRaises(models.DomainError):
            models.validate_task(task)


class PlanAnnotationProblemTests(unittest.TestCase):
    """A4: a malformed annotation is reported as an exit problem."""

    def test_missing_field_is_a_problem_not_a_crash(self):
        project = Project()
        self.addCleanup(project.cleanup)
        task, directory = project.task("p")
        (directory / "plan.md").write_text("<!-- fstar:step id=S01 kind=item covers=A-001 -->\n",
                                           encoding="utf-8")
        service = TaskService(project.store)
        problems = service.context(task, directory).plan_problems()
        self.assertEqual("plan_table", problems[0]["check"])
        self.assertEqual("invalid_plan_step", problems[0]["reason"])


class KnowledgeDegradeTests(unittest.TestCase):
    """A7: one malformed entry is skipped and reported; the rest still load."""

    def test_bad_entry_does_not_hide_good_ones(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            good = {"trigger": "always", "description": "d", "source": "conversation:t"}
            (root / "good.md").write_text(knowledge.render(good, "正文"), encoding="utf-8")
            (root / "bad.md").write_text("no frontmatter at all\n", encoding="utf-8")
            errors = []
            found = knowledge.entries(root, None, errors)
            self.assertIn("good", found)
            self.assertEqual(["bad"], [e["entry"] for e in errors])
            with self.assertRaises(models.DomainError):
                knowledge.entries(root, None)  # strict callers still fail loudly


class QuickGoalKeepsCriteriaTests(unittest.TestCase):
    """Changing only --goal must not wipe the quick criteria."""

    def test_goal_change_keeps_criteria(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            repo, home = base / "repo", base / "home"
            repo.mkdir()
            home.mkdir()
            subprocess.run(["git", "init", "-q"], cwd=str(repo), check=True, capture_output=True)
            env = dict(os.environ, PYTHONPATH=str(ROOT / "src"), HOME=str(home))

            def fstar(*args):
                result = subprocess.run([sys.executable, "-m", "fstar", "--json", *args], cwd=str(repo),
                                        capture_output=True, text=True, env=env, timeout=120)
                self.assertEqual(0, result.returncode, result.stderr)
                return json.loads(result.stdout)

            fstar("init", ".")
            fstar("mode", "quick", "--goal", "a", "--criterion", "ok => true", "--quote", "q")
            self.assertEqual(1, fstar("mode", "quick", "--goal", "b")["criteria"])


if __name__ == "__main__":
    unittest.main()
