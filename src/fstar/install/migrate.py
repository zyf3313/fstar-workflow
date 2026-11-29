"""One-shot package layout migration (design §5, P-004, criteria A-003).

Extends the existing resource-migration command surface with a ``--layout``
mode and is invoked automatically by ``fstar update`` when the installed
layout is behind ``PACKAGE_LAYOUT_VERSION`` (design §4.3).

The migration reuses the installer's transaction machinery (the same
``_Journal`` write-ahead log that backs install/update and
``resource-migrate``): the writes below are journaled under
``<user_root>/install-backups/<operation-id>/`` and restored if the run
fails part-way.

What a layout 1 → 2 migration does to an old install:

1. writes the fast probe ``<user_root>/layout-version`` and stamps
   ``layout_version`` on the installed manifest;
2. stamps ``layout_version`` on the cache manifests of the installed
   resource versions (they stay byte-identical otherwise: the user cache
   layout is a published contract, design §2.7);
3. reports the stale resource version directories so the caller can offer
   ``fstar resource-migrate --prune-stale`` (design §4.4 — never part of
   this migration, always a separate confirmed step).

Idempotent: a root already at (or above) the target layout is a no-op.
"""
from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Optional

from .. import PACKAGE_LAYOUT_VERSION
from .installer import (
    Roots,
    _Journal,
    _TRANSACTION,
    _atomic_write_bytes,
    _atomic_write_json,
    _load_manifest_safe,
    utc_now,
)
from . import layout as layout_module

LAYOUT_MIGRATION_SCHEMA = "fstar.layout-migration.v1"


def layout_migration_report(user_root: Path) -> dict:
    """Read-only summary of what a layout migration would do."""
    user_root = user_root.expanduser().resolve()
    installed = layout_module.detected_layout_version(user_root)
    stale = layout_module.stale_resource_versions(user_root)
    needed = (installed or 1) < PACKAGE_LAYOUT_VERSION
    return {
        "schema": LAYOUT_MIGRATION_SCHEMA,
        "installed_layout_version": installed,
        "target_layout_version": PACKAGE_LAYOUT_VERSION,
        "needs_migration": needed,
        "stale_resource_versions": stale,
        "actions": (["write <user_root>/layout-version",
                     "stamp layout_version on the install manifest",
                     "stamp layout_version on cached resource manifests",
                     "report stale resource versions"]
                    if needed else []),
        "read_only": True,
    }


def migrate_layout(*, user_root: Path, runtime_root: Optional[Path] = None,
                   project_root: Optional[Path] = None,
                   dry_run: bool = False) -> dict:
    """Bring a user root from its recorded layout to the current one.

    All writes go through the installer journal (rollback on failure); the
    migration is idempotent and a root already at the target layout is a
    reported no-op. ``dry_run`` returns the plan without writing anything.
    """
    user_root = user_root.expanduser().resolve()
    report = layout_migration_report(user_root)
    if not report["needs_migration"]:
        return {"schema": LAYOUT_MIGRATION_SCHEMA, "result": "noop",
                "installed_layout_version": report["installed_layout_version"],
                "target_layout_version": PACKAGE_LAYOUT_VERSION,
                "stale_resource_versions": report["stale_resource_versions"]}
    if dry_run:
        return {"schema": LAYOUT_MIGRATION_SCHEMA, "result": "dry_run", **report}
    operation_id = "mig-layout-%s" % uuid.uuid4().hex[:10]
    backup_root = user_root / "install-backups" / operation_id
    journal = _Journal(backup_root / "journal.jsonl", Roots(
        user_root=user_root,
        runtime_root=(runtime_root or user_root / "runtime").expanduser().resolve(),
        project_root=project_root.expanduser().resolve() if project_root else None,
        host_roots={}))
    token = _TRANSACTION.set(journal)
    try:
        applied = []
        # 1. fast probe
        probe = user_root / layout_module.LAYOUT_VERSION_FILENAME
        journal.record_write(probe,
                              probe.read_bytes() if probe.is_file() else None,
                              ("%s\n" % PACKAGE_LAYOUT_VERSION).encode("utf-8"))
        _atomic_write_bytes(probe, ("%s\n" % PACKAGE_LAYOUT_VERSION).encode("utf-8"))
        applied.append("layout-version")
        # 2. install manifest
        manifest, _problem = _load_manifest_safe(user_root)
        if manifest is not None:
            updated = dict(manifest)
            updated["layout_version"] = PACKAGE_LAYOUT_VERSION
            _atomic_write_json(user_root / ".install-manifest.json", updated)
            applied.append(".install-manifest.json")
        # 3. cached resource manifests: stamp the field in place, one
        # journaled write per version directory that has a manifest.
        resources = user_root / "resources"
        if resources.is_dir():
            for entry in sorted(resources.iterdir()):
                path = entry / "manifest.json"
                if not entry.is_dir() or entry.is_symlink() or not path.is_file():
                    continue
                try:
                    document = json.loads(path.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    continue
                if not isinstance(document, dict):
                    continue
                before = path.read_bytes()
                updated_cache = dict(document)
                updated_cache["layout_version"] = PACKAGE_LAYOUT_VERSION
                after = (json.dumps(updated_cache, ensure_ascii=False, indent=2)
                         + "\n").encode("utf-8")
                journal.record_write(path, before, after)
                _atomic_write_bytes(path, after)
                applied.append(str(path))
        _atomic_write_json(user_root / "layout-migration.json", {
            "schema": LAYOUT_MIGRATION_SCHEMA, "operation_id": operation_id,
            "from_layout_version": report["installed_layout_version"],
            "to_layout_version": PACKAGE_LAYOUT_VERSION,
            "at": utc_now(), "applied": applied,
        })
    except BaseException:
        _TRANSACTION.reset(token)
        journal.restore()
        raise
    else:
        journal.complete()
        _TRANSACTION.reset(token)
    return {"schema": LAYOUT_MIGRATION_SCHEMA, "result": "migrated",
            "operation_id": operation_id, "backup_root": str(backup_root),
            "from_layout_version": report["installed_layout_version"],
            "to_layout_version": PACKAGE_LAYOUT_VERSION,
            "applied": applied,
            "stale_resource_versions": report["stale_resource_versions"],
            "stale_hint": ("%d stale resource version directories detected; run "
                           "`fstar resource-migrate --prune-stale` to review and "
                           "archive them (never silently deleted)"
                           % len(report["stale_resource_versions"])
                           if report["stale_resource_versions"] else None)}
