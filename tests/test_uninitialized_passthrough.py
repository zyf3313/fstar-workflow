"""A-015: uninitialized projects pass through every hook untouched."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
from tests.hook_fixtures import HookCase  # noqa: E402


class UninitializedTests(HookCase):
    """HookCase's project root is a git repo with .fstar; hide it first."""

    def setUp(self):
        super().setUp()
        self.bare = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: subprocess.run(["rm", "-rf", str(self.bare)]))

    def _run(self, name, payload):
        import os
        env = dict(os.environ, PYTHONPATH=str(ROOT / "src"))
        return subprocess.run([sys.executable, "-m", "fstar.agents", name],
                              input=json.dumps(payload), capture_output=True, text=True,
                              env=env, timeout=60)

    def test_plain_directory_passes_every_hook(self):
        payload = {"session_id": "s", "cwd": str(self.bare)}
        for name in ("session-context", "prompt-context", "pre-tool", "worker-result", "turn-end"):
            result = self._run(name, dict(payload, tool_name="Edit", tool_input={"file_path": "x"}))
            self.assertEqual(0, result.returncode, name)
            self.assertEqual("", result.stdout.strip() or "", name)

    def test_git_repo_hints_init_once(self):
        repo = self.bare / "repo"
        repo.mkdir()
        subprocess.run(["git", "init", "-q"], cwd=str(repo), check=True, capture_output=True)
        payload = {"session_id": "s", "cwd": str(repo)}
        first = self._run("session-context", payload)
        self.assertEqual(0, first.returncode)
        document = json.loads(first.stdout)
        self.assertIn("fstar init", document["hookSpecificOutput"]["additionalContext"])
        second = self._run("session-context", payload)
        self.assertEqual(0, second.returncode)
        self.assertEqual("", second.stdout.strip())


if __name__ == "__main__":
    unittest.main()
