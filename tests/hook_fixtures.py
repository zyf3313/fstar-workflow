"""Shared fixture for hook tests: an initialized project plus payload builder."""
from __future__ import annotations

import json
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

from tests.v2_fixtures import Project, git_repo  # noqa: E402


class HookCase(unittest.TestCase):
    def setUp(self):
        self.project = Project()
        self.addCleanup(self.project.cleanup)
        git_repo(self.project.root)
        self.user = self.project.user
        self.user.mkdir(parents=True, exist_ok=True)
        self.store = self.project.store

    def payload(self, **fields):
        base = {"session_id": "s-test", "cwd": str(self.project.root)}
        base.update(fields)
        return base

    def run_hook(self, name, payload):
        """Run the real entry point as a subprocess, like the host does."""
        import os
        env = dict(os.environ, PYTHONPATH=str(ROOT / "src"))
        result = subprocess.run([sys.executable, "-m", "fstar.agents", name],
                                input=json.dumps(payload), capture_output=True, text=True,
                                env=env, timeout=60, cwd=str(self.project.root))
        self.assertEqual(0, result.returncode, result.stderr)
        document = json.loads(result.stdout) if result.stdout.strip() else None
        return document
