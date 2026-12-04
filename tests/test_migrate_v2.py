"""A-028: schema 1 -> 2 migration keeps snapshots; archived tasks untouched."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from fstar.core.models import DomainError
from fstar.install.migrate import migrate_to_schema_2, rollback

OLD_ACTIVE = {
    "id": "11111111-1111-1111-1111-111111111111", "name": "refund", "title": "退款",
    "phase": "awaiting_acceptance", "createdAt": "2026-11-01T00:00:00Z",
    "branch": "feat/refund", "base_branch": "main", "worktree_path": "", "commit": "abc",
    "origin": None, "events": [{"type": "created", "at": "2026-11-01T00:00:00Z"},
                               {"type": "started", "at": "2026-11-02T00:00:00Z"},
                               {"type": "lease", "at": "2026-11-03T00:00:00Z"}],
    "evidence": {"x": 1}, "acceptance": {"approved": True}, "children": ["a", "b"],
    "lease": {"t": 1}, "capabilities": [], "extensions": [], "priority": "high",
    "creator": "u", "meta": {"templates": {}},
}
OLD_ARCHIVED = {"id": "2", "name": "done", "title": "已完成", "phase": "completed",
                "createdAt": "2026-10-01T00:00:00Z", "archivedAt": "2026-10-05T00:00:00Z",
                "branch": "main", "events": []}


class MigrateV2Tests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name) / "repo"
        (self.root / ".fstar" / "tasks" / "refund").mkdir(parents=True)
        (self.root / ".fstar" / ".schema-version").write_text("1\n", encoding="utf-8")
        active = self.root / ".fstar" / "tasks" / "refund" / "task.json"
        active.write_text(json.dumps(OLD_ACTIVE), encoding="utf-8")
        (self.root / ".fstar" / "tasks" / "refund" / "prd.md").write_text(
            "# PRD\n\n## 需求\n- 退款\n\n## 验收标准\n- A-001 结果 → `true`\n", encoding="utf-8")
        archived = self.root / ".fstar" / "archive" / "2026-10" / "done"
        archived.mkdir(parents=True)
        (archived / "task.json").write_text(json.dumps(OLD_ARCHIVED), encoding="utf-8")

    def test_dry_run_writes_nothing(self):
        report = migrate_to_schema_2(self.root, dry_run=True)
        self.assertTrue(report["dry_run"])
        self.assertEqual(1, len(report["tasks"]))
        self.assertEqual(json.loads((self.root / ".fstar" / "tasks" / "refund" / "task.json").read_text())["phase"],
                         "awaiting_acceptance")

    def test_migrate_maps_fields_and_drops_the_old(self):
        report = migrate_to_schema_2(self.root)
        task = json.loads((self.root / ".fstar" / "tasks" / "refund" / "task.json").read_text())
        self.assertEqual("accept", task["phase"])
        self.assertEqual({"branch": "feat/refund", "base": "main", "worktree": "", "commit": "abc"},
                         task["git"])
        self.assertEqual(("created", "phase", "accept"),
                         tuple(e["type"] for e in task["events"]))
        for gone in ("evidence", "children", "lease", "priority", "meta"):
            self.assertNotIn(gone, task)
        self.assertEqual(task["confirmations"], [])  # 待补确认 (C-181)
        self.assertEqual("2\n", (self.root / ".fstar" / ".schema-version").read_text())

    def test_archived_task_untouched(self):
        path = self.root / ".fstar" / "archive" / "2026-10" / "done" / "task.json"
        before = path.read_text()
        migrate_to_schema_2(self.root)
        self.assertEqual(before, path.read_text())

    def test_rollback_restores_the_original(self):
        original = (self.root / ".fstar" / "tasks" / "refund" / "task.json").read_text()
        report = migrate_to_schema_2(self.root)
        result = rollback(self.root, report["migration"])
        self.assertEqual(1, len(result["restored"]))
        self.assertEqual(original,
                         (self.root / ".fstar" / "tasks" / "refund" / "task.json").read_text())
        self.assertEqual("1\n", (self.root / ".fstar" / ".schema-version").read_text())

    def test_migrating_twice_refused(self):
        migrate_to_schema_2(self.root)
        with self.assertRaises(DomainError) as caught:
            migrate_to_schema_2(self.root)
        self.assertEqual("already_schema_2", caught.exception.code)

    def test_no_prd_falls_back_to_clarify(self):
        (self.root / ".fstar" / "tasks" / "refund" / "prd.md").unlink()
        report = migrate_to_schema_2(self.root)
        self.assertEqual("clarify", report["tasks"][0]["phase"])


if __name__ == "__main__":
    unittest.main()
