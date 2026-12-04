"""A-042: --host-memory off writes only the consented key, nothing else."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def run_cli(args, cwd):
    import os
    env = dict(os.environ, PYTHONPATH=str(ROOT / "src"))
    return subprocess.run([sys.executable, "-m", "fstar", *args], cwd=str(cwd),
                          capture_output=True, text=True, env=env, timeout=120)


class HostMemoryTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.repo = Path(self._tmp.name) / "repo"
        self.repo.mkdir()
        subprocess.run(["git", "init", "-q"], cwd=str(self.repo), check=True, capture_output=True)
        self.settings = self.repo / ".claude" / "settings.local.json"

    def test_without_the_flag_nothing_is_written(self):
        result = run_cli(["init", "."], self.repo)
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertFalse(self.settings.exists())

    def test_off_merges_into_existing_settings(self):
        self.settings.parent.mkdir(parents=True)
        self.settings.write_text(json.dumps({"permissions": {"allow": ["Bash(ls)"]}}), encoding="utf-8")
        result = run_cli(["init", ".", "--host-memory", "off"], self.repo)
        self.assertEqual(0, result.returncode, result.stderr)
        data = json.loads(self.settings.read_text())
        self.assertFalse(data["autoMemoryEnabled"])
        self.assertEqual(["Bash(ls)"], data["permissions"]["allow"])  # untouched


if __name__ == "__main__":
    unittest.main()
