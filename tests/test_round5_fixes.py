"""Round-3 regression observations P1-P4, fixed in one batch."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from fstar.core import gitinfo
from fstar.install import installer, migrate
from fstar.plugins import cards
from tests.v2_fixtures import git, git_repo


def _roots(base: Path) -> installer.Roots:
    project = base / "repo"
    (project / ".fstar").mkdir(parents=True)
    (project / ".fstar" / ".schema-version").write_text("2\n", encoding="utf-8")
    user = base / "user"
    user.mkdir()
    return installer.Roots(project, False, user)


class UninstallHostFileTests(unittest.TestCase):
    """P1: uninstall removes a host file that only held the managed block."""

    def test_block_only_file_is_removed(self):
        with tempfile.TemporaryDirectory() as tmp:
            roots = _roots(Path(tmp))
            installer._apply_managed(roots)
            self.assertTrue(roots.host_file.is_file())
            installer._apply_managed(roots, remove=True)
            self.assertFalse(roots.host_file.exists())

    def test_user_content_keeps_the_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            roots = _roots(Path(tmp))
            roots.host_file.write_text("# 我的说明\n", encoding="utf-8")
            installer._apply_managed(roots)
            installer._apply_managed(roots, remove=True)
            self.assertEqual("# 我的说明\n", roots.host_file.read_text(encoding="utf-8"))


class NoiseTests(unittest.TestCase):
    """P2: bytecode and Finder metadata are not uncommitted work."""

    def test_generated_files_are_ignored(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = git_repo(Path(tmp) / "r", branch="main")
            (repo / "tests" / "__pycache__").mkdir(parents=True)
            (repo / "tests" / "__pycache__" / "t.cpython-310.pyc").write_bytes(b"x")
            (repo / ".DS_Store").write_bytes(b"x")
            (repo / "real.py").write_text("x = 1\n", encoding="utf-8")
            self.assertEqual(["real.py"], gitinfo.dirty_paths(repo))


class ProjectMcpTests(unittest.TestCase):
    """P3: a server declared in the project .mcp.json counts as installed."""

    def test_project_mcp_json_is_detected(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / "home").mkdir()
            project = base / "repo"
            project.mkdir()
            (project / ".mcp.json").write_text(json.dumps({"mcpServers": {"codegraph": {}}}),
                                              encoding="utf-8")
            card = cards.parse_card("---\nname: codegraph\ndescription: d\nmcp: codegraph\n"
                                    "phases: clarify\n---\n\n## clarify\n先查图谱。\n", Path("PLUGIN.md"))
            hit = cards.detect(card, home=base / "home", project_root=project, cli=lambda c: False)
            self.assertEqual(["mcp"], hit["via"])
            miss = cards.detect(card, home=base / "home", project_root=None, cli=lambda c: False)
            self.assertFalse(miss["installed"])


class MigrationNoteTests(unittest.TestCase):
    """P4: the migration output tells the user what happens to confirmations."""

    def test_output_names_the_reconfirmation_step(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            (root / ".fstar" / "tasks" / "t").mkdir(parents=True)
            (root / ".fstar" / ".schema-version").write_text("1\n", encoding="utf-8")
            (root / ".fstar" / "tasks" / "t" / "task.json").write_text(json.dumps(
                {"id": "1", "name": "t", "title": "t", "phase": "in_progress",
                 "createdAt": "2026-11-01T00:00:00Z", "events": []}), encoding="utf-8")
            report = migrate.migrate_to_schema_2(root)
            self.assertIn("C-181", report["next"])
            self.assertIn(report["migration"], report["next"])


if __name__ == "__main__":
    unittest.main()
