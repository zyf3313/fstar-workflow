"""A-004: no-task mode state lives in runtime mode.json and survives a new session id."""
from __future__ import annotations

import unittest

from fstar.core import modes
from tests.v2_fixtures import Project


class ModeStateTests(unittest.TestCase):
    def setUp(self):
        self.project = Project()
        self.addCleanup(self.project.cleanup)

    def test_state_file_is_in_runtime_not_project(self):
        modes.set_mode(self.project.store, "quick", session="s-1")
        path = self.project.store.mode_state_path()
        self.assertTrue(path.is_file())
        self.assertEqual(path.name, "mode.json")
        self.assertTrue(str(path).startswith(str(self.project.runtime)))
        self.assertFalse(any(self.project.root.rglob("mode.json")))

    def test_new_session_reads_same_state(self):
        modes.set_mode(self.project.store, "quick", goal="修错字", session="s-1")
        from fstar.core.store import TaskStore
        reopened = TaskStore(self.project.root, user_home=self.project.user, runtime_root=self.project.runtime)
        state = modes.load(reopened)
        self.assertEqual((state["mode"], state["goal"]), ("quick", "修错字"))
        modes.set_mode(reopened, "quick", session="s-2")
        self.assertEqual(modes.load(reopened)["session"], "s-2")

    def test_clear_returns_to_no_mode(self):
        modes.set_mode(self.project.store, "discuss")
        self.assertTrue(modes.clear(self.project.store))
        self.assertIsNone(modes.load(self.project.store))
