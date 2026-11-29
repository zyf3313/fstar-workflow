"""Package layout version mechanism tests (P-004, criteria A-003/A-004).

Covers: detection at the three probe points, the one-shot layout migration
(journaled, idempotent, dry-run), the update auto-migration path, the doctor
layout checks, and the confirm-gated stale-resources archiving. Every test
builds an isolated layout-1 user root in a temporary directory — the real
~/.fstar is never touched.
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))

from fstar import PACKAGE_LAYOUT_VERSION  # noqa: E402
from fstar.install import installer  # noqa: E402
from fstar.install import layout as layout_module  # noqa: E402
from fstar.install import migrate as migrate_module  # noqa: E402


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


class LayoutCase(unittest.TestCase):
    """A simulated layout-1 user root: 8 stacked cache versions, no markers."""

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="fstar-layout-"))
        self.addCleanup(self._cleanup)
        self.user_root = self.tmp / "user" / ".fstar"
        for version in ("1", "2", "3", "4", "8", "9", "10", "11"):
            _write(self.user_root / "resources" / version / "manifest.json",
                   json.dumps({"schema": "x", "resource_version": version, "files": []}))
        _write(self.user_root / "version", "11\n")
        # A minimal install manifest, as a layout-1 install would have.
        _write(self.user_root / ".install-manifest.json", json.dumps({
            "schema": installer.MANIFEST_SCHEMA, "files": [], "settings_entries": []}))

    def _cleanup(self) -> None:
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _roots(self):
        return installer.Roots(user_root=self.user_root,
                               runtime_root=self.user_root / "runtime")

    # -- detection (A-004) -----------------------------------------------

    def test_layout_1_detected_when_no_markers(self):
        self.assertIsNone(layout_module.detected_layout_version(self.user_root))
        self.assertTrue(layout_module.layout_outdated(self.user_root))

    def test_detection_prefers_fast_probe_then_manifest(self):
        _write(self.user_root / "layout-version", "%d\n" % PACKAGE_LAYOUT_VERSION)
        self.assertEqual(layout_module.detected_layout_version(self.user_root),
                         PACKAGE_LAYOUT_VERSION)
        (self.user_root / "layout-version").unlink()
        manifest = json.loads(
            (self.user_root / ".install-manifest.json").read_text(encoding="utf-8"))
        manifest["layout_version"] = PACKAGE_LAYOUT_VERSION
        _write(self.user_root / ".install-manifest.json", json.dumps(manifest))
        self.assertEqual(layout_module.detected_layout_version(self.user_root),
                         PACKAGE_LAYOUT_VERSION)

    def test_project_layout_version_read_from_config(self):
        project = self.tmp / "proj"
        _write(project / ".fstar" / "config.yaml",
               'schema_version: 1\nlayout_version: 2\nproject:\n  id: "x"\n')
        self.assertEqual(layout_module.project_layout_version(project), 2)
        bare = self.tmp / "bare"
        _write(bare / ".fstar" / "config.yaml", "schema_version: 1\n")
        self.assertIsNone(layout_module.project_layout_version(bare))

    # -- one-shot migration (A-003) --------------------------------------

    def test_migrate_layout_lays_all_markers_and_is_idempotent(self):
        report = migrate_module.layout_migration_report(self.user_root)
        self.assertTrue(report["needs_migration"])
        self.assertEqual(report["stale_resource_versions"], ["1", "2", "3", "4", "8", "9"])
        result = migrate_module.migrate_layout(user_root=self.user_root)
        self.assertEqual(result["result"], "migrated")
        self.assertEqual(result["to_layout_version"], PACKAGE_LAYOUT_VERSION)
        self.assertEqual(layout_module.detected_layout_version(self.user_root),
                         PACKAGE_LAYOUT_VERSION)
        manifest = json.loads(
            (self.user_root / ".install-manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["layout_version"], PACKAGE_LAYOUT_VERSION)
        for version in ("10", "11"):
            cache = json.loads((self.user_root / "resources" / version / "manifest.json")
                               .read_text(encoding="utf-8"))
            self.assertEqual(cache["layout_version"], PACKAGE_LAYOUT_VERSION)
        # Existing manifest content is preserved byte-for-byte besides the
        # new field: the cache layout is a published contract (design §2.7).
        self.assertEqual(cache["resource_version"], version)
        self.assertEqual(cache["files"], [])
        # journal cleaned up, migration record written
        self.assertFalse(list((self.user_root / "install-backups").glob("mig-layout-*/journal.jsonl")))
        self.assertTrue((self.user_root / "layout-migration.json").is_file())
        # idempotent: a second run is a reported no-op
        again = migrate_module.migrate_layout(user_root=self.user_root)
        self.assertEqual(again["result"], "noop")

    def test_migrate_layout_dry_run_writes_nothing(self):
        result = migrate_module.migrate_layout(user_root=self.user_root, dry_run=True)
        self.assertEqual(result["result"], "dry_run")
        self.assertFalse((self.user_root / "layout-version").exists())
        self.assertIsNone(layout_module.detected_layout_version(self.user_root))

    def test_migrate_layout_rolls_back_journal_on_failure(self):
        original = migrate_module._atomic_write_json
        calls = {"n": 0}

        def flaky(path, payload):
            calls["n"] += 1
            if calls["n"] > 1:
                raise OSError("boom")
            return original(path, payload)

        migrate_module._atomic_write_json = flaky
        try:
            with self.assertRaises(OSError):
                migrate_module.migrate_layout(user_root=self.user_root)
        finally:
            migrate_module._atomic_write_json = original
        # The probe write was journaled and restored: the user root is back
        # to its layout-1 state.
        self.assertIsNone(layout_module.detected_layout_version(self.user_root))

    def test_update_runs_layout_migration_automatically(self):
        # Dry-run update on a layout-1 root must run the layout migration
        # (in dry-run form) BEFORE planning against the old state, and must
        # not write anything.
        args = type("Args", (), {"dry_run": True, "modified": "keep",
                                 "prune_stale": False})()
        with mock.patch.object(installer, "plan_install") as plan, \
             mock.patch.object(installer, "_resolve_skills_routing",
                               return_value={}) as _routing:
            plan.return_value = {"schema": "fstar.install-plan.v1", "version": "11",
                                 "roots": {"host_roots": {}}, "warnings": []}
            result = installer._handle_update(args)
        self.assertEqual(result["layout_migration"]["result"], "dry_run")
        self.assertTrue(result["layout_migration"]["needs_migration"])
        self.assertIsNone(layout_module.detected_layout_version(self.user_root))

    # -- doctor (A-004) ---------------------------------------------------

    def test_doctor_reports_layout_1_and_passes_after_migration(self):
        before = installer.doctor(roots=self._roots())
        codes = [item["code"] for item in before["diagnostics"]
                 if item["code"].startswith("LAYOUT")]
        self.assertIn("LAYOUT_VERSION_MISSING", codes)
        for item in before["diagnostics"]:
            if item["code"].startswith("LAYOUT"):
                self.assertIn("repair", item)
                self.assertIn("fstar update", item["repair"])
        self.assertFalse(before["healthy"])
        migrate_module.migrate_layout(user_root=self.user_root)
        after = installer.doctor(roots=self._roots())
        self.assertEqual(after["layout_version"],
                         {"package": PACKAGE_LAYOUT_VERSION,
                          "installed": PACKAGE_LAYOUT_VERSION})
        self.assertEqual([item for item in after["diagnostics"]
                          if item["code"].startswith("LAYOUT")], [])

    def test_doctor_reports_manifest_mismatch_and_project_ahead(self):
        _write(self.user_root / "layout-version", "%d\n" % PACKAGE_LAYOUT_VERSION)
        manifest = json.loads(
            (self.user_root / ".install-manifest.json").read_text(encoding="utf-8"))
        manifest["layout_version"] = 1
        _write(self.user_root / ".install-manifest.json", json.dumps(manifest))
        project = self.tmp / "proj"
        _write(project / ".fstar" / "config.yaml",
               'schema_version: 1\nlayout_version: 99\n')
        report = installer.doctor(roots=installer.Roots(
            user_root=self.user_root, runtime_root=self.user_root / "runtime",
            project_root=project))
        codes = [item["code"] for item in report["diagnostics"]
                 if item["code"].startswith("LAYOUT")]
        self.assertIn("LAYOUT_VERSION_MISMATCH", codes)
        self.assertIn("LAYOUT_VERSION_AHEAD", codes)

    # -- stale-resources archiving (A-004) ---------------------------------

    def test_stale_prune_is_dry_run_until_confirmed(self):
        plan = layout_module.prune_stale_resources(self.user_root)
        self.assertEqual(plan["result"], "dry_run")
        self.assertEqual(plan["stale_versions"], ["1", "2", "3", "4", "8", "9"])
        # Nothing moved.
        self.assertTrue((self.user_root / "resources" / "1").is_dir())

        # Non-interactive without --yes: refuses instead of guessing.
        from fstar.core.models import DomainError
        with self.assertRaises(DomainError) as caught:
            layout_module.prune_stale_resources(self.user_root, confirm=True)
        self.assertEqual(caught.exception.code, "confirmation_required")

        result = layout_module.prune_stale_resources(self.user_root, confirm=True,
                                                     assume_yes=True)
        self.assertEqual(result["result"], "archived")
        remaining = sorted(item.name for item in (self.user_root / "resources").iterdir())
        self.assertEqual(remaining, ["10", "11"])
        # Moved, not deleted: every archived directory still exists.
        backup_root = Path(result["backup_root"])
        for version in ("1", "2", "3", "4", "8", "9"):
            self.assertTrue((backup_root / version).is_dir())
        # Idempotent afterwards.
        self.assertEqual(layout_module.prune_stale_resources(self.user_root)["result"],
                         "noop")

    def test_stale_prune_never_archives_effective_or_previous(self):
        # keep=2: the effective version (11) plus one rollback version (10).
        plan = layout_module.prune_stale_resources(self.user_root)
        self.assertEqual(plan["stale_versions"], ["1", "2", "3", "4", "8", "9"])
        self.assertNotIn("10", plan["stale_versions"])
        self.assertNotIn("11", plan["stale_versions"])
        # A wider window keeps more rollback versions.
        wide = layout_module.stale_resource_versions(self.user_root, keep=3)
        self.assertEqual(wide, ["1", "2", "3", "4", "8"])


if __name__ == "__main__":
    unittest.main()
