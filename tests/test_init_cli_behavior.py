"""A-040 at the CLI level: real `fstar init` writes no placeholders, is
idempotent, and a dry run writes nothing (review CONFIRMED 1-3, 10)."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def run(args, cwd, home):
    import os
    env = dict(os.environ, PYTHONPATH=str(ROOT / "src"), HOME=str(home))
    return subprocess.run([sys.executable, "-m", "fstar", *args], cwd=str(cwd),
                          capture_output=True, text=True, env=env, timeout=120)


class InitCliTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        self.home = self.base / "home"
        self.home.mkdir()
        self.repo = self.base / "repo"
        self.repo.mkdir()
        subprocess.run(["git", "init", "-q"], cwd=str(self.repo), check=True, capture_output=True)

    def test_fresh_init_has_no_placeholders_and_schema_2(self):
        result = run(["--user-data-root", str(self.home / ".fstar"), "init", "."], self.repo, self.home)
        self.assertEqual(0, result.returncode, result.stderr)
        fstar = self.repo / ".fstar"
        self.assertEqual("2\n", (fstar / ".schema-version").read_text())
        config = (fstar / "config.yaml").read_text(encoding="utf-8")
        self.assertIn("schema_version: 2", config)
        self.assertNotIn("id: \"None\"", config)
        self.assertFalse((fstar / "index.md").exists(), "0.15 init writes no project index")
        for path in fstar.rglob("*.md"):
            self.assertNotIn("待补", path.read_text(encoding="utf-8"), str(path))

    def test_second_init_is_idempotent(self):
        run(["--user-data-root", str(self.home / ".fstar"), "init", "."], self.repo, self.home)
        config = (self.repo / ".fstar" / "config.yaml")
        config.write_text(config.read_text(encoding="utf-8") + "custom: keep me\n", encoding="utf-8")
        second = run(["--user-data-root", str(self.home / ".fstar"), "init", "."], self.repo, self.home)
        self.assertEqual(0, second.returncode, second.stderr)
        self.assertIn("custom: keep me", config.read_text(encoding="utf-8"))

    def test_dry_run_writes_nothing(self):
        result = run(["--user-data-root", str(self.home / ".fstar"), "init", ".", "--dry-run"],
                     self.repo, self.home)
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertFalse((self.repo / ".fstar").exists())


if __name__ == "__main__":
    unittest.main()
