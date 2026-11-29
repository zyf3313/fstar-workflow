"""Package layout version: definition, detection, and stale cleanup.

Package restructure design §4 (P-004, criteria A-004):

- ``PACKAGE_LAYOUT_VERSION`` lives in ``src/fstar/__init__.py`` (top of the
  package, no import cycle). layout 1 = the pre-restructure flat package
  (``fstar.<module>`` top-level modules, resources under ``resources/``);
  layout 2 = core/skills/agents/install/plugins subpackages +
  ``integrations/`` beside ``src/``.
- Three detection points (design §4.2): the top-level user-root file
  ``~/.fstar/layout-version`` (cheap probe, readable before any cache is
  unpacked), ``manifest.json`` per cached resource version
  (``layout_version`` field), and the project ``.fstar/config.yaml``
  optional ``layout_version`` key (so doctor can cross-check both sides).
- Stale resource version directories (design §4.4): the cache history is
  pruned to "the current effective version + the previous version (rollback
  window)". Everything else is MOVED — never deleted — to
  ``<user_root>/install-backups/stale-resources-<date>/`` behind an
  explicit confirmation (``--confirm`` or an interactive y/n). A dry run
  lists exactly what would move.
"""
from __future__ import annotations

from pathlib import Path
from typing import List, Optional

from .. import PACKAGE_LAYOUT_VERSION
from .installer import _atomic_write_bytes, _load_manifest_safe, _read_version_file


LAYOUT_VERSION_FILENAME = "layout-version"


def detected_layout_version(user_root: Path) -> Optional[int]:
    """The installed package layout, or None for a pre-layout install.

    Detection (design §4.2): the top-level ``layout-version`` file is the
    cheap probe; when it is missing the installed manifest's
    ``layout_version`` is the fallback (a layout-2 install always records
    it there too); neither present means layout 1 (the historic flat
    package, before this mechanism existed).
    """
    user_root = user_root.expanduser().resolve()
    probe = user_root / LAYOUT_VERSION_FILENAME
    try:
        value = int(probe.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        pass
    else:
        return value
    manifest, _problem = _load_manifest_safe(user_root)
    try:
        return int((manifest or {}).get("layout_version"))
    except (TypeError, ValueError):
        return None


def layout_outdated(user_root: Path) -> bool:
    """Whether the installed layout is behind the code's layout (A-004)."""
    return (detected_layout_version(user_root) or 1) < PACKAGE_LAYOUT_VERSION


def write_layout_markers(user_root: Path, layout_version: int = PACKAGE_LAYOUT_VERSION,
                         *, resource_version: Optional[str] = None) -> dict:
    """Record the layout version at the cheap-probe and manifest points.

    Used by the layout migration (install/migrate.py) and by install/update
    when they refresh the cache. Writes:

    - ``<user_root>/layout-version``: the single-line fast probe;
    - ``<user_root>/.install-manifest.json``: ``layout_version`` added (or
      corrected) on the existing manifest — never a rewrite from scratch.
    """
    user_root = user_root.expanduser().resolve()
    _atomic_write_bytes(user_root / LAYOUT_VERSION_FILENAME,
                        ("%s\n" % layout_version).encode("utf-8"))
    manifest, problem = _load_manifest_safe(user_root)
    if manifest is not None and manifest.get("layout_version") != layout_version:
        updated = dict(manifest)
        updated["layout_version"] = layout_version
        from .installer import _atomic_write_json
        _atomic_write_json(user_root / ".install-manifest.json", updated)
    return {"layout_version": layout_version,
            "manifest_updated": manifest is not None,
            "manifest_problem": problem}


def project_layout_version(project_root: Path) -> Optional[int]:
    """The project-level ``layout_version`` from ``.fstar/config.yaml``.

    Absent key or unreadable file → None (the key is optional by design
    §4.2; only doctor reads it, so absence is a fact, not an error).
    """
    from ..core.config import parse_config

    path = Path(project_root).expanduser().resolve() / ".fstar" / "config.yaml"
    try:
        values = parse_config(path.read_text(encoding="utf-8"), path)
    except Exception:
        return None
    try:
        return int(values.get("layout_version"))
    except (TypeError, ValueError):
        return None


def stale_resource_versions(user_root: Path, *, keep: int = 2) -> List[str]:
    """Version directories whose caches are outside the retention window.

    The effective version is resolved first (a project pin must never be
    archived away from under it), then the remaining directories are sorted
    by version and the newest ``keep - 1`` besides it are retained as the
    rollback window. Non-version-shaped entries are never listed.
    """
    user_root = user_root.expanduser().resolve()
    resources = user_root / "resources"
    if not resources.is_dir():
        return []
    try:
        effective = str(_read_version_file(user_root))
    except Exception:
        effective = None
    candidates = sorted(
        (entry.name for entry in resources.iterdir()
         if entry.is_dir() and not entry.is_symlink() and entry.name.isdigit()),
        key=int)
    if effective not in candidates and effective is not None:
        # A pinned version whose top-level pointer file was lost is still a
        # live directory: treat it as effective rather than archiving it.
        candidates.append(effective)
        candidates.sort(key=int)
    keep_set = set()
    if effective in candidates:
        keep_set.add(effective)
    for name in reversed(candidates):
        if len(keep_set) >= keep:
            break
        keep_set.add(name)
    return [name for name in candidates if name not in keep_set]


def prune_stale_resources(user_root: Path, *, confirm: bool = False,
                          assume_yes: bool = False,
                          keep: int = 2) -> dict:
    """Archive stale cache versions to install-backups (never a delete).

    Returns the plan when ``confirm`` is False (dry run). With ``confirm``,
    an explicit ``--confirm`` flag or an interactive y/n answer is required;
    a non-interactive run without it fails instead of guessing (design
    §4.4: stale resources are never silently removed).
    """
    from ..core.models import DomainError

    user_root = user_root.expanduser().resolve()
    stale = stale_resource_versions(user_root, keep=keep)
    if not stale:
        return {"schema": "fstar.stale-resources.v1", "result": "noop",
                "stale_versions": [], "archived": [],
                "message": "no stale resource version directories"}
    if not confirm:
        return {"schema": "fstar.stale-resources.v1", "result": "dry_run",
                "stale_versions": stale, "archived": [],
                "message": ("%d stale resource version directories; re-run with "
                            "--confirm to archive them to install-backups"
                            % len(stale))}
    if not assume_yes:
        import sys
        if not sys.stdin.isatty():
            raise DomainError("confirmation_required",
                              "stale-resource archiving is interactive-only; pass --confirm "
                              "with --yes (or answer the prompt on a TTY)")
        print("fstar will ARCHIVE these resource version directories to "
              "install-backups/stale-resources-<date>/:\n  %s" % ", ".join(stale))
        try:
            answer = input("Proceed? [y/N] ")
        except EOFError:
            answer = ""
        if answer.strip().lower() not in ("y", "yes"):
            return {"schema": "fstar.stale-resources.v1", "result": "declined",
                    "stale_versions": stale, "archived": [],
                    "message": "user declined; nothing was moved"}
    import datetime
    import shutil

    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    target_root = user_root / "install-backups" / ("stale-resources-%s" % stamp)
    archived = []
    for name in stale:
        source = user_root / "resources" / name
        destination = target_root / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(source), str(destination))
        archived.append({"version": name,
                         "moved_to": str(destination)})
    return {"schema": "fstar.stale-resources.v1", "result": "archived",
            "stale_versions": stale, "archived": archived,
            "backup_root": str(target_root),
            "message": ("%d stale version directories archived (moved, not deleted); "
                        "restore by moving them back" % len(archived))}
