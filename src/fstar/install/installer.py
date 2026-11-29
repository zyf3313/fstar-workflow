"""fstar installer (PI-I3..I8).

Owns npm-package composition, user-level resource caches with version
resolution, precise file/settings ownership with transactional
install/update/uninstall, explicit migration, doctor diagnostics, and the
entry index. Registered on the CLI through ``register_commands`` /
``OPTIONAL_HANDLER_ATTR`` (cli.py owns the one-line module-list wiring).

Honesty rules baked into this module:

- ``resolve_resources`` is read-only; it never creates a cache and never
  silently falls back to the bundled version when an explicit version is
  requested (PI-04).
- Plans are pure; ``apply_plan`` re-verifies every hash under the user-root
  lock before writing (PI-05).
- Uninstall only removes entries that still match the recorded baseline;
  user-modified and user-owned files are kept and reported (PI-03).
- ``doctor`` is read-only and reports ``observed``/``estimated``/``unknown``
  listing evidence separately (PI-06).
- ``migrate`` only supports implemented chains; a same-schema request is an
  explicit no-op and everything else is ``unsupported`` (PI-05).
"""
from __future__ import annotations

import hashlib
import base64
import json
import os
import re
import shutil
import tempfile
import time
import uuid
from contextvars import ContextVar
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Dict, List, Mapping, Optional, Sequence, Tuple

from .. import PACKAGE_LAYOUT_VERSION
from ..core.config import ConfigError, load_config
from ..agents import ROLES
from ..skills.registry import SKILLS, validate_resources
from ..core.models import DomainError
from ..core.store import find_project_root, checkout_project_root
# Host registration entries and capability matrix moved to the top-level
# integrations package (design §6); imported under the historical name so
# every consumer keeps reading registration.PLANS / registration.plan.
import integrations.registration_data as registration

MANIFEST_SCHEMA = "fstar.install.v1"
ENTRY_INDEX_SCHEMA = "fstar.entries.v1"
BUNDLE_SCHEMA = "fstar.package-assets.v1"
# Host adaptation moved to the top-level integrations package (design §6);
# these names stay re-exported here because tests and the resource commands
# patch/consume them at the installer module (mock.patch(
# "fstar.install.installer.default_host_root") patches this binding).
from integrations.base import (  # noqa: E402
    SUPPORTED_HOSTS,
    default_host_root,
    default_codex_host_root,
    read_settings as _read_settings,
    append_hook as _append_hook,
    remove_owned_hooks as _remove_owned_hooks,
    find_hook_group as _find_hook_group,
    hook_commands as _integration_hook_commands,
    shell_quote as _shell_quote,
    HOOK_SEMANTICS,
    launcher_command as _integration_launcher_command,
)
# The single source of truth for what each host can carry (R-001/D-001):
# installer execution and doctor reporting both read this matrix; nothing
# outside it is ever attempted and unverified cells are never reported as
# guaranteed.
HOST_CAPABILITIES = registration.HOST_CAPABILITIES
HOST_CAPABILITY_KINDS = ("hooks", "skills", "agents", "instructions")
CONFLICT_POLICIES = ("keep", "overwrite", "new")
# Capability/resource invariants reported by doctor (parent design §4.4).
EXPECTED_COUNTS = {
    "skills": 10,
    "roles": len(ROLES),
    "hooks": 5,
    "templates": 11,
}
VERSION_PATTERN = re.compile(r"^[0-9A-Za-z][0-9A-Za-z._-]*$")


def utc_now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _sha256_bytes(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _canonical(value) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _canonical_hash(value) -> str:
    return _sha256_bytes(_canonical(value).encode("utf-8"))


@dataclass(frozen=True)
class Roots:
    """Explicitly injected roots; never a global monkeypatch."""

    user_root: Path
    runtime_root: Path
    project_root: Optional[Path] = None
    host_roots: Dict[str, Path] = field(default_factory=dict)
    bundle_root: Optional[Path] = None
    # Directory the command was invoked from, before project resolution
    # collapsed a linked worktree onto its main tree (P-002: doctor
    # reports where the shared data root comes from).
    invoke_root: Optional[Path] = None

    def resolved(self) -> "Roots":
        return Roots(
            user_root=self.user_root.expanduser().resolve(),
            runtime_root=self.runtime_root.expanduser().resolve(),
            project_root=self.project_root.expanduser().resolve() if self.project_root else None,
            host_roots={name: root.expanduser().resolve() for name, root in self.host_roots.items()},
            bundle_root=self.bundle_root.expanduser().resolve() if self.bundle_root else None,
            invoke_root=self.invoke_root.expanduser().resolve() if self.invoke_root else None,
        )


@dataclass(frozen=True)
class ResourceSelection:
    version: str
    root: Optional[Path]
    source: str
    manifest_digest: Optional[str]
    problems: Tuple[dict, ...] = ()


# ---------------------------------------------------------------------------
# Roots resolution


def roots_from_args(args, *, bundle_root: Optional[Path] = None) -> Roots:
    """Build the roots for one CLI invocation.

    ``--user-data-root``/``--runtime-root`` keep their user-level defaults
    (``~/.fstar``). Host roots resolve in priority order for install and
    uninstall: an explicit ``--host-root HOST=PATH`` wins, then
    ``--user-level`` (``~/.claude``), then the current fstar project's
    ``<project>/.claude``. Outside a project with neither flag the
    resolution fails before any plan is built (zero writes) with guidance
    to pass ``--user-level`` or run ``fstar init`` first. Commands that
    never write host state fall back to the user-level root so their
    reports stay readable; every test and every operation in this task
    passes explicit temporary roots.
    """
    user = getattr(args, "user_data_root", None)
    runtime = getattr(args, "runtime_root", None)
    user_root = Path(user) if user else Path.home() / ".fstar"
    runtime_root = Path(runtime) if runtime else user_root / "runtime"
    project = getattr(args, "project", None)
    host_roots: Dict[str, Path] = {}
    for pair in getattr(args, "host_root", None) or []:
        if "=" not in pair:
            raise DomainError("invalid_host_root", "--host-root expects HOST=PATH", {"value": pair})
        name, _, value = pair.partition("=")
        if name not in SUPPORTED_HOSTS:
            raise DomainError("unknown_host", "Unknown host", {"host": name, "hosts": list(SUPPORTED_HOSTS)})
        host_roots[name] = Path(value)
    # Same marker the runtime hooks use: a project is where
    # .fstar/.schema-version lives, not the --project override alone.
    # The invoke root records where the command ran; project resolution may
    # collapse a linked git worktree onto the shared main-tree root (P-002).
    invoke_root = Path.cwd()
    project_root = Path(project).expanduser() if project else checkout_project_root(invoke_root)
    if "claude" not in host_roots:
        host_roots["claude"] = default_host_root(user_root)
    if "codex" not in host_roots:
        # Every supported host resolves to its own user-level root by
        # default; the matrix declares where each host's entries live.
        host_roots["codex"] = default_codex_host_root()
    return Roots(
        user_root=user_root,
        runtime_root=runtime_root,
        project_root=project_root,
        host_roots=host_roots,
        bundle_root=bundle_root,
        invoke_root=None if project else invoke_root,
    )


def _package_root() -> Path:
    # The npm package root: src/fstar/install/installer.py -> three parents
    # up (install/ -> fstar/ -> src/ -> package root).
    return Path(__file__).resolve().parents[3]


def load_bundle_manifest(bundle_root: Optional[Path] = None) -> dict:
    path = (bundle_root or _package_root()) / "resources" / "package-assets.json"
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise DomainError("bundle_manifest_unavailable", "Cannot read package-assets.json",
                          {"path": str(path), "reason": str(exc)})
    if manifest.get("schema") != BUNDLE_SCHEMA:
        raise DomainError("bundle_manifest_unavailable", "Unsupported package-assets schema", {"path": str(path)})
    return manifest


# ---------------------------------------------------------------------------
# PI-I4 resource version resolution (read-only)


def resolve_resources(*, project_root: Optional[Path] = None, user_root: Path,
                      requested_version: Optional[str] = None,
                      bundle_root: Optional[Path] = None,
                      strict: bool = True) -> ResourceSelection:
    """Resolve the effective resources version/root. Pure read.

    Precedence (child design §5): explicit request > merged config
    ``resources.version`` (project layer wins) > user ``version`` file >
    bundled version. Only exact version ids are accepted; ``latest`` or a
    range is a hard error, never a silent latest/network resolution.

    The user cache is preferred over the bundled copy once it exists: the
    cache is what the installation actually put in place. Its content is
    checked against the recorded install baseline, so a modified or missing
    cache file is reported instead of being silently served.

    ``strict=False`` (used by doctor) returns the selection together with
    the detected problems instead of raising, so doctor can report them.
    """
    if requested_version is not None and not _valid_version(requested_version):
        raise DomainError("resource_version_invalid", "Requested resource version is not a valid version id",
                          {"version": requested_version})
    bundle = load_bundle_manifest(bundle_root)
    bundled_version = str(bundle.get("resource_version", ""))
    version = requested_version
    source = "explicit"
    problems: List[dict] = []
    if version is None:
        try:
            version, source = _config_requested_version(project_root, user_root)
        except DomainError as exc:
            if strict:
                raise
            problems.append({"code": exc.code, "message": exc.message, "details": exc.details})
            version, source = None, "config"
    if version is None:
        try:
            user_version = _read_version_file(user_root)
        except DomainError as exc:
            if strict:
                raise
            problems.append({"code": exc.code, "message": exc.message, "details": exc.details})
            user_version = None
        if user_version:
            version, source = user_version, "user"
    if version is None:
        version, source = bundled_version, "bundled"
    cache_root = user_root / "resources" / version
    cache_usable = cache_root.is_dir() and not cache_root.is_symlink()
    if not cache_usable and (cache_root.is_symlink() or cache_root.exists()):
        error = DomainError("resource_integrity", "Resource cache is not a regular directory",
                            {"version": version, "cache_root": str(cache_root)})
        if strict:
            raise error
        problems.append({"code": error.code, "message": error.message, "details": error.details})
    if cache_usable:
        root = cache_root
        baseline = _load_cache_manifest(cache_root)
        if baseline is None:
            problems.append({"code": "resource_integrity",
                             "message": "Resource cache has no baseline manifest",
                             "details": {"version": version, "cache_root": str(cache_root)}})
        else:
            problems.extend(_verify_cache(cache_root, baseline))
    elif version == bundled_version:
        root = bundled_resources_view(bundle_root)
        for problem in _verify_bundle_problems(bundle, bundle_root):
            problems.append(problem)
    else:
        error = DomainError("resource_version_unavailable",
                             "Requested resource version is not installed",
                             {"version": version, "cache_root": str(cache_root)})
        if strict:
            raise error
        problems.append({"code": error.code, "message": error.message, "details": error.details})
        root = bundled_resources_view(bundle_root)
    selected_manifest = _load_cache_manifest(cache_root) if root == cache_root else bundle
    selection = ResourceSelection(version=version, root=root, source=source,
                                  manifest_digest=_manifest_digest(selected_manifest or bundle))
    if strict and problems:
        first = problems[0]
        raise DomainError(first["code"], first["message"], first.get("details"))
    return _with_problems(selection, problems)


def _with_problems(selection: ResourceSelection, problems: List[dict]) -> ResourceSelection:
    if not problems:
        return selection
    return ResourceSelection(version=selection.version, root=selection.root, source=selection.source,
                             manifest_digest=selection.manifest_digest,
                             problems=tuple(problems))


_BUNDLED_VIEW: Optional[Path] = None


def bundled_resources_view(bundle_root: Optional[Path] = None) -> Path:
    """A bundle-shaped read-only view of the packaged resources.

    After the package restructure (design §2.4/2.7) the bundled resources
    live in several source roots (resources/ for templates+references,
    src/fstar/skills/resources, src/fstar/agents/resources incl. runtime/),
    while consumers read one cache-shaped tree with skills/, agents/,
    runtime/, templates/, references/. This assembles that tree once per
    process into a private temp directory (real copies, so link validation
    and symlink rejection see ordinary files). Never used as an install
    source: staging goes through package-assets source paths.
    """
    global _BUNDLED_VIEW
    if _BUNDLED_VIEW is not None and _BUNDLED_VIEW.is_dir():
        return _BUNDLED_VIEW
    root = bundle_root or _package_root()
    view = Path(tempfile.mkdtemp(prefix="fstar-bundled-resources-"))
    manifest = load_bundle_manifest(root)
    for record in manifest.get("files", []):
        if record.get("kind") != "resource":
            continue
        destination = record.get("destination", "")
        if not destination.startswith("resources/"):
            continue
        relative = destination[len("resources/"):]
        target = view / relative
        if ".." in PurePosixPath(relative).parts:
            raise DomainError("unsafe_path", "Bundled resource destination is unsafe", {"path": destination})
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(str(root / record["source"]), str(target))
    _BUNDLED_VIEW = view
    return view


def resources_root(*, project_root: Optional[Path] = None, user_root: Optional[Path],
                   requested_version: Optional[str] = None,
                   bundle_root: Optional[Path] = None) -> Path:
    """The effective resources root for content consumers. Read-only.

    Convenience wrapper over ``resolve_resources`` with identical precedence
    and integrity rules (design §5): a consumer without a user root gets the
    bundled copy; with a user root the selection is exact and honest — a
    broken, incomplete, or missing pin raises instead of silently serving the
    bundled content while claiming the pinned version. Never creates a cache.
    """
    if user_root is None:
        return bundled_resources_view(bundle_root)
    return resolve_resources(project_root=project_root, user_root=user_root,
                             requested_version=requested_version,
                             bundle_root=bundle_root).root


def _valid_version(version: str) -> bool:
    if not isinstance(version, str) or not version:
        return False
    if version.lower() in ("latest", "newest", "*", "head", "main"):
        return False
    return bool(VERSION_PATTERN.fullmatch(version))


def _config_requested_version(project_root: Optional[Path], user_root: Path) -> Tuple[Optional[str], str]:
    try:
        result = load_config(project_root, user_root)
    except ConfigError as exc:
        # A malformed config is an error, not a silent fallback to a lower
        # layer: the user asked for a specific version and it cannot be read.
        raise DomainError("config_invalid", "Cannot read configuration for resource version selection",
                          {"path": str(exc.path) if exc.path else None, "reason": exc.message})
    values = result.values.get("resources")
    if not isinstance(values, dict):
        return None, "config"
    version = values.get("version")
    if version is None:
        return None, "config"
    if not _valid_version(version):
        raise DomainError("resource_version_invalid", "Config resources.version must be an exact version id",
                          {"version": version})
    return version, "config"


def _read_version_file(user_root: Path) -> Optional[str]:
    path = user_root / "version"
    try:
        text = path.read_text(encoding="utf-8").strip()
    except OSError:
        return None
    if not text:
        return None
    if not _valid_version(text):
        raise DomainError("resource_version_invalid", "User version file holds an invalid version id",
                          {"version": text})
    return text


def _manifest_digest(manifest: Mapping) -> Optional[str]:
    return _sha256_bytes(_canonical(manifest).encode("utf-8"))


def _verify_bundle_problems(bundle: Mapping, bundle_root: Optional[Path]) -> List[dict]:
    """Report bundled resource files that do not match their declared hashes.

    Only resource files are version-controlled content; program files ship
    as package content and are verified by the package manager, not by the
    resource baseline.
    """
    root = (bundle_root or _package_root()).resolve()
    problems = []
    for record in bundle.get("files", []):
        if record.get("kind") != "resource":
            continue
        relative = record.get("source", "")
        target = root / relative
        try:
            if _sha256(target) != record.get("sha256"):
                problems.append(relative)
        except OSError:
            problems.append(relative)
    if problems:
        return [{"code": "resource_integrity",
                 "message": "Bundled package files do not match package-assets.json",
                 "details": {"files": problems[:10]}}]
    return []


def _verify_bundle(bundle: Mapping, bundle_root: Optional[Path]) -> None:
    problems = _verify_bundle_problems(bundle, bundle_root)
    if problems:
        raise DomainError(problems[0]["code"], problems[0]["message"], problems[0].get("details"))


def _load_cache_manifest(cache_root: Path) -> Optional[dict]:
    path = cache_root / "manifest.json"
    try:
        baseline = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(baseline, dict) or baseline.get("schema") != BUNDLE_SCHEMA:
        return None
    return baseline


def _verify_cache(cache_root: Path, baseline: Mapping) -> List[dict]:
    """Check cached files against the baseline recorded at install time."""
    problems = []
    incomplete = []
    if (baseline.get("resource_version") != cache_root.name
            or not isinstance(baseline.get("files"), list) or not baseline["files"]):
        return [{"code": "resource_integrity", "message": "Invalid cache manifest identity or file list"}]
    if 1 not in baseline.get("supported_data_schemas", [1]):
        return [{"code": "resource_incompatible", "message": "Cache does not support data schema 1"}]
    for record in baseline.get("files", []):
        if not isinstance(record, dict):
            return [{"code": "resource_integrity", "message": "Invalid cache file record"}]
        try:
            _safe_relative(record.get("source", ""), "cache file")
            _reject_symlink_ancestors(cache_root / record["source"], cache_root)
        except (DomainError, TypeError):
            return [{"code": "resource_integrity", "message": "Unsafe cache file path"}]
        relative = record.get("source", "")
        if not record.get("installed", True):
            incomplete.append(relative)
            continue
        target = cache_root / relative
        try:
            matches = _sha256(target) == record.get("sha256")
        except OSError:
            matches = False
        if not matches:
            problems.append({"code": "resource_integrity",
                             "message": "Resource cache content does not match its baseline",
                             "details": {"version": baseline.get("resource_version"),
                                         "file": relative}})
    if incomplete:
        problems.append({"code": "resource_incomplete",
                         "message": "This resource version is not fully installed",
                         "details": {"version": baseline.get("resource_version"),
                                     "files": incomplete[:10]}})
    return problems

# ---------------------------------------------------------------------------
# PI-I3 plan/apply


def _within(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


def _safe_relative(relative: str, label: str) -> PurePosixPath:
    pure = PurePosixPath(relative)
    if pure.is_absolute() or not pure.parts or any(part == ".." for part in pure.parts):
        raise DomainError("unsafe_path", "%s must be a safe relative path" % label, {"path": relative})
    return pure


def _hook_command(semantic: str) -> str:
    """The hook command registered on hosts (moved to integrations.base).

    The launcher path is resolved from this package's real location, the
    same root the integrations launcher_command computes; this wrapper keeps
    the installer's historical internal name.
    """
    command, _installed = _integration_launcher_command(semantic)
    return command


def _semantic_for_shape(shape: Mapping) -> str:
    # The planner declares its semantic explicitly; the command-substring
    # scan is only a legacy fallback for shapes without the key.
    semantic = shape.get("semantic")
    if semantic in HOOK_SEMANTICS:
        return semantic
    for semantic in HOOK_SEMANTICS:
        if any(semantic in hook.get("command", "") for hook in shape.get("hooks", [])):
            return semantic
    raise DomainError("host_plan_invalid", "Host plan entry does not map to a known semantic hook",
                      {"event": shape.get("event")})


def _settings_file(host: str) -> str:
    """The host settings/hooks file name, via the host adapter (design §6).

    The capability matrix (integrations) is the only place that decides where
    a host's registrations live; the installer never hardcodes a second
    opinion.
    """
    from integrations import get_adapter

    cell = get_adapter(host).capabilities().get("hooks")
    if not cell or cell.get("status") != "supported":
        raise DomainError("host_unsupported", "Host has no supported hooks channel",
                          {"host": host, "hosts": sorted(HOST_CAPABILITIES)})
    return cell["settings_file"]


def plan_install(*, operation: str, roots: Roots, bundle_root: Optional[Path] = None,
                 hosts: Sequence[str] = (), conflict_policy: str = "keep",
                 requested_version: Optional[str] = None,
                 explicit_roots: bool = False,
                 named_hosts: Optional[Sequence[str]] = None) -> dict:
    """Build the full action/conflict/expected-hash plan. Pure read.

    Native skills copies are always planned for hosts with a declared skills
    channel (R-003 rework): the Magpie library hand-over is a separate,
    additive distribution owned by the magpie plugin and never suppresses a
    native copy here.
    """
    if operation not in ("install", "update", "uninstall"):
        raise DomainError("invalid_operation", "Unknown installer operation", {"operation": operation})
    if conflict_policy not in CONFLICT_POLICIES:
        raise DomainError("invalid_conflict_policy", "Unknown conflict policy", {"policy": conflict_policy})
    resolved = roots.resolved()
    if bundle_root is None:
        bundle_root = resolved.bundle_root
    bundle = load_bundle_manifest(bundle_root)
    version = requested_version or str(bundle.get("resource_version", ""))
    if not _valid_version(version):
        raise DomainError("resource_version_invalid", "Resource version is not a valid id", {"version": version})
    manifest, manifest_problem = _load_manifest_safe(resolved.user_root)
    owned = _owned_index(manifest)
    warnings = [manifest_problem] if manifest_problem else []
    for operation_id in pending_transactions(resolved.user_root):
        warnings.append({"code": "installer_transaction_pending",
                         "message": "An earlier installer transaction did not finish; the next apply recovers it",
                         "details": {"operation_id": operation_id}})
    cache_root = resolved.user_root / "resources" / version
    files = []
    conflicts = []
    host_files = []
    for record in bundle.get("files", []):
        source = record.get("source", "")
        _safe_relative(source, "package file")
        if record.get("kind") != "resource" or not str(record.get("destination", "")).startswith("resources/"):
            # Launchers and Python modules stay inside the npm package; the
            # installer never copies program files into the user root. After
            # the restructure a resource is identified by its kind and
            # destination (the source path moved into src/fstar/...).
            continue
        # The plan/manifest record keeps the historical resources/...
        # spelling derived from the manifest destination; the physical file
        # is resolved later via _bundle_source_file (design §2.7).
        relative = record["destination"][len("resources/"):]
        source = "resources/" + relative
        _safe_relative(relative, "resource file")
        destination = cache_root / relative
        current_hash = None
        if destination.exists() or destination.is_symlink():
            if destination.is_symlink() or not destination.is_file():
                conflicts.append({"kind": "path", "path": str(destination),
                                  "reason": "exists and is not a regular file"})
                continue
            current_hash = _sha256(destination)
        record_owned = owned.get(source)
        if record_owned and record_owned.get("destination") != str(destination):
            record_owned = None
        action = _file_action(operation, record_owned, current_hash, record, conflict_policy)
        if action == "conflict":
            conflicts.append({"kind": "file", "path": str(destination),
                              "reason": "unowned file with different content exists"})
        elif action == "keep_modified":
            conflicts.append({"kind": "file", "path": str(destination),
                              "reason": "installer-owned file was modified; kept by default"})
        files.append({
            "source": source,
            "relative": relative,
            "destination": str(destination),
            "expected_hash": record.get("sha256"),
            "current_hash": current_hash,
            "owned": record_owned is not None,
            "bundle_root": str(bundle_root or _package_root()),
            "action": action,
        })
    if operation in ("install", "update"):
        _check_version_immutability(cache_root, version, files)
    settings_entries = []
    target_hosts = list(hosts)
    owned_roots = _manifest_owned_roots(manifest)
    # An update also reaches roots whose content was historically reused
    # (externally_owned) with a valid recorded baseline: the upgrade may
    # refresh an unchanged recorded reuse there (external-host-upgrade,
    # 2026-11-23). Uninstall never gains deletion rights from a reuse
    # record, so its discovery scope stays exactly the owned roots.
    recorded_roots = dict(owned_roots)
    if operation == "update":
        for host, roots_set in _manifest_external_roots(manifest).items():
            recorded_roots.setdefault(host, set()).update(roots_set)
    if operation in ("update", "uninstall") and manifest:
        # Update re-verifies and uninstall removes the host entries this
        # installation itself owns, but only where the resolved host root
        # actually matches a recorded one. An explicit --host-root or
        # --user-level is the user's own selection and is authoritative:
        # the mismatch refusal only guards implicit resolution (the current
        # project's .claude), where acting on the wrong root would silently
        # refresh the cache while leaving the live host entries stale.
        matching = {host for host, roots_set in recorded_roots.items()
                    if host in resolved.host_roots and resolved.host_roots[host] in roots_set}
        if recorded_roots and not matching and not explicit_roots:
            recorded = {str(root) for roots_set in recorded_roots.values() for root in roots_set}
            raise DomainError(
                "uninstall_host_root_mismatch",
                "The recorded install targets other host roots than the ones "
                "currently resolved; pass --user-level or --host-root to select it",
                {"recorded": sorted(recorded),
                 "resolved": {name: str(path) for name, path in resolved.host_roots.items()}})
    if operation in ("update", "uninstall") and not target_hosts:
        if explicit_roots:
            # The user named the root: touch exactly the hosts they selected.
            # Only the named hosts are touched, never every resolved host
            # (a resolved default root is not a selection).
            if named_hosts:
                target_hosts = [host for host in sorted(set(named_hosts))
                                if host in SUPPORTED_HOSTS and host in resolved.host_roots]
            else:
                target_hosts = [host for host in sorted(resolved.host_roots) if host in SUPPORTED_HOSTS]
        elif manifest:
            target_hosts = [host for host, roots_set in sorted(recorded_roots.items())
                            if host in resolved.host_roots and resolved.host_roots[host] in roots_set]
    skipped_capabilities = []
    for host in target_hosts:
        if host not in SUPPORTED_HOSTS:
            raise DomainError("unknown_host", "Unknown host", {"host": host, "hosts": list(SUPPORTED_HOSTS)})
        cells = HOST_CAPABILITIES.get(host)
        if not cells:
            raise DomainError("unknown_host", "Unknown host", {"host": host, "hosts": sorted(HOST_CAPABILITIES)})
        if host not in resolved.host_roots:
            conflicts.append({"kind": "host_root", "path": None,
                              "reason": "no --host-root %s=PATH provided; nothing will be written for this host" % host})
            continue
        hooks_cell = cells.get("hooks") or {}
        if hooks_cell.get("status") == "supported":
            settings_entries.extend(_plan_host_settings(host, resolved, operation, manifest))
        else:
            skipped_capabilities.append({
                "host": host, "capability": "hooks", "status": hooks_cell.get("status", "unsupported"),
                "reason": hooks_cell.get("note", "the host has no supported hooks channel"),
            })
        for capability in ("skills", "agents", "instructions"):
            cell = cells.get(capability) or {}
            if cell.get("status") == "supported":
                continue
            skipped_capabilities.append({
                "host": host, "capability": capability, "status": cell.get("status", "unsupported"),
                "reason": cell.get("note", "the host does not carry this capability"),
            })
        host_files.extend(_plan_host_files(host, resolved, operation, manifest, bundle, conflict_policy))
    return {
        "schema": "fstar.install-plan.v1",
        "operation": operation,
        "version": version,
        "conflict_policy": conflict_policy,
        "files": files,
        "settings_entries": settings_entries,
        "host_files": host_files,
        "conflicts": conflicts,
        "warnings": warnings,
        "capabilities": {host: dict(cells) for host, cells in HOST_CAPABILITIES.items()},
        "skipped_capabilities": skipped_capabilities,
        "roots": {
            "user_root": str(resolved.user_root),
            "runtime_root": str(resolved.runtime_root),
            "project_root": str(resolved.project_root) if resolved.project_root else None,
            "host_roots": {name: str(path) for name, path in resolved.host_roots.items()},
            "bundle_root": str(bundle_root or _package_root()),
        },
    }


def _check_version_immutability(cache_root: Path, version: str, files: Sequence[Mapping]) -> None:
    """Refuse to change the content of an already-installed resource version.

    The check runs at plan time, before any write, so a conflicting package
    never leaves a half-updated cache behind.
    """
    existing = _load_cache_manifest(cache_root)
    if existing is None:
        return
    previous = {record.get("source"): record.get("sha256") for record in existing.get("files", [])}
    incoming = {record["relative"]: record["expected_hash"] for record in files}
    if previous and previous != incoming:
        raise DomainError("resource_version_conflict",
                          "This resource version already exists with different content; versions are immutable",
                          {"version": version, "cache_root": str(cache_root)})


def _owned_index(manifest: Optional[dict]) -> Dict[str, dict]:
    index: Dict[str, dict] = {}
    if not manifest:
        return index
    for record in manifest.get("files", []):
        source = record.get("source")
        if isinstance(source, str):
            index[source] = record
    return index


def _file_action(operation: str, owned: Optional[dict], current_hash: Optional[str],
                 record: Mapping, policy: str) -> str:
    """Decide what happens to one planned file.

    Ownership comes from the recorded install manifest, never from the path,
    the file name, or a content substring. An unowned path is never taken
    over: identical content is reused as-is, different content is a conflict
    the user has to resolve.
    """
    expected = record.get("sha256")
    if operation == "uninstall":
        if owned is None:
            return "keep"
        if current_hash is None:
            return "remove_missing"
        if current_hash != owned.get("installed_hash"):
            return "keep_modified"
        return "remove"
    if owned is None:
        if current_hash is None:
            return "write"
        return "keep" if current_hash == expected else "conflict"
    # The file is installer-owned.
    if current_hash is None:
        return "write"
    if current_hash == owned.get("installed_hash"):
        # Unmodified owned file: refresh it to the incoming version.
        return "noop" if current_hash == expected else "overwrite"
    # The user changed an owned file: keep by default.
    if policy == "overwrite":
        return "overwrite"
    if policy == "new":
        return "write_new"
    return "keep_modified"


def _plan_host_settings(host: str, roots: Roots, operation: str, manifest: Optional[dict]) -> List[dict]:
    entries = []
    settings_path = roots.host_roots[host] / _settings_file(host)
    document = _read_settings(settings_path) if settings_path.exists() else {}
    for shape in registration.PLANS[host]:
        semantic = _semantic_for_shape(shape)
        hook = {"type": "command", "command": _hook_command(semantic), "timeout": 30}
        # Hosts consume matcher as a single pipe-separated regex string
        # (Claude Code 2.1.316: "The matcher is a string ... pipe-separated
        # list ("Edit|Write"), or empty to match all"); the plan keeps the
        # registration list form and serializes here.
        matcher = "|".join(shape.get("matchers") or [])
        group = {"matcher": matcher, "hooks": [hook]}
        existing = _find_hook_group(document, shape["event"], group)
        owned_entry = _owned_setting(manifest, host, shape["event"], group, settings_path)
        if operation == "uninstall":
            action = "remove_owned" if owned_entry is not None else "keep"
        elif existing is not None:
            # An identical hook already exists: reuse it, never duplicate and
            # never claim ownership of a pre-existing entry.
            action = "reuse_external"
        else:
            action = "append"
        entries.append({
            "host": host,
            "event": shape["event"],
            "semantic": semantic,
            "settings_path": str(settings_path),
            "group": group,
            "hook": hook,
            "canonical_hash": _canonical_hash(group),
            "action": action,
            "owned": owned_entry is not None,
            "settings_digest": _sha256(settings_path) if settings_path.exists() else None,
            "settings_file_created": bool(owned_entry and owned_entry.get("settings_file_created")),
        })
    return entries


def _owned_setting(manifest: Optional[dict], host: str, event: str, group: Mapping,
                   settings_path: Optional[Path] = None) -> Optional[dict]:
    """The owned record for this exact host, settings file, event, and hook.

    The settings file path is part of the identity: the same hook registered
    at a different host root belongs to a different installation target, and
    treating it as this root's owned record would let an operation here
    remove or re-own an entry it never created.
    """
    if not manifest:
        return None
    for record in manifest.get("settings_entries", []):
        if record.get("host") != host or record.get("event") != event:
            continue
        if settings_path is not None and record.get("settings_path") != str(settings_path):
            continue
        if (record.get("ownership") == "owned"
                and record.get("canonical_hash") == _canonical_hash(group)):
            return record
    return None


# Host-side skill/agent adaptation (parent design §2.3: the host user
# directory carries "skills/agents 与必要的入口适配"). The list is driven by
# the declared SKILLS/ROLES constants and by the capability matrix, never by
# scanning, so nothing undeclared can ever reach the host root. A host whose
# capability cell says unsupported gets no entry at all (Codex has no fstar
# role cards, so it carries skills only).
def _host_file_kinds() -> Dict[str, tuple]:
    kinds: Dict[str, tuple] = {}
    for host, cells in HOST_CAPABILITIES.items():
        entries = []
        if cells.get("skills", {}).get("status") == "supported":
            entries.extend(("skill", "skills/fstar-%s/SKILL.md" % name) for name in SKILLS)
        if cells.get("agents", {}).get("status") == "supported":
            entries.extend(("agent", "agents/fstar-%s.md" % role) for role in ROLES)
        kinds[host] = tuple(entries)
    return kinds


HOST_FILE_KINDS = _host_file_kinds()


def _recorded_roots(manifest: Optional[dict], ownership: str) -> Dict[str, set]:
    """Host roots carrying records with the given ownership, per host.

    Settings records alone are not enough: older manifests collapsed
    same-host records by a ``host:event`` key, so an installation at a
    second host root erased the first root's settings record while its
    per-file ownership records survived. Host-file records carry both the
    package-relative source and the destination, so the root is derivable
    exactly; an entry whose shape cannot be trusted is ignored rather than
    guessed.
    """
    roots: Dict[str, set] = {}
    for record in (manifest or {}).get("settings_entries", []):
        if record.get("ownership") == ownership and record.get("host") and record.get("settings_path"):
            roots.setdefault(record["host"], set()).add(Path(record["settings_path"]).parent)
    for record in (manifest or {}).get("host_file_entries", []):
        if record.get("ownership") != ownership or not record.get("host"):
            continue
        source = record.get("source") or ""
        destination = record.get("destination")
        if not destination or not source.startswith("resources/"):
            continue
        relative = Path(source[len("resources/"):])
        root = Path(destination)
        for _ in relative.parts:
            if root.parent == root:
                root = None
                break
            root = root.parent
        if root is not None:
            roots.setdefault(record["host"], set()).add(root)
    return roots


def _manifest_owned_roots(manifest: Optional[dict]) -> Dict[str, set]:
    """Every host root this installation owns content in, per host."""
    return _recorded_roots(manifest, "owned")


def _manifest_external_roots(manifest: Optional[dict]) -> Dict[str, set]:
    """Host roots carrying historically reused (externally_owned) content.

    Mirrors ``_manifest_owned_roots`` for reuse records: an update may
    refresh an unchanged recorded reuse (external-host-upgrade) at the same
    recorded root, while uninstall never gains deletion rights from it and
    a changed or unrecorded file stays the user's. Roots are derived
    exactly from the recorded settings path and destination, never guessed.
    """
    return _recorded_roots(manifest, "externally_owned")


def _skill_name(relative: str) -> Optional[str]:
    """The skill name behind a declared host adaptation path."""
    parts = PurePosixPath(relative).parts
    if len(parts) == 3 and parts[0] == "skills" and parts[2] == "SKILL.md":
        return parts[1]
    return None


def _link_state(destination: Path, host_root: Path) -> Optional[dict]:
    """Symlink classification for a declared adaptation path (A-002).

    Detects a link at the destination OR at any ancestor between the host
    root and the destination (a whole skill directory replaced by a link).
    Returns ``{"link": path, "target": str}`` for the OUTERMOST link in
    that chain, or ``None`` when no link is involved. The link's resolved
    content (when it is a file) is reported as ``linked_hash`` so planning
    can classify reuse/replacement without ever writing through the link.
    """
    chain = []
    current = destination
    root = host_root
    while current != root and current != current.parent:
        chain.append(current)
        current = current.parent
    for path in reversed(chain):
        if path.is_symlink():
            try:
                target = os.readlink(str(path))
                resolved = path.resolve()
                linked_hash = _sha256(destination) if destination.is_file() else None
            except (OSError, RuntimeError):
                return {"link": path, "target": None, "linked_hash": None}
            return {"link": path, "target": target, "linked_hash": linked_hash}
    return None


def _plan_host_files(host: str, roots: Roots, operation: str, manifest: Optional[dict],
                     bundle: Mapping, conflict_policy: str = "keep") -> List[dict]:
    """Plan the per-file adaptation of bundled skills/agents into the host root.

    Ownership is per-file content hash from the install manifest, the same
    rule as cache files and settings entries: an unowned path is never taken
    over, identical content is reused, different content is a conflict.

    Native copies are ALWAYS planned for hosts with a declared skills
    channel (R-003 rework, 2026-11-20): manual /fstar-* slash commands are a
    client feature supplied only by the host's native skills directory
    (Magpie delivers skills through a single aggregated router skill and can
    never provide the per-skill commands). A Magpie library hand-over is a
    separate additive distribution recorded by the magpie plugin; it never
    suppresses or retires a native copy.
    """
    entries = []
    # Host adaptations key on the plan's resources/... spelling, which after
    # the restructure is the manifest destination (design §2.7).
    bundle_hashes = {record.get("destination"): record.get("sha256") for record in bundle.get("files", [])}
    owned = {record.get("destination"): record for record in (manifest or {}).get("host_file_entries", [])
             if record.get("ownership") == "owned"}
    # Historical reuse records: an update may refresh one only when the whole
    # recorded identity is consistent and the current bytes are unchanged
    # (external-host-upgrade). Uninstall never reads this index.
    external = {record.get("destination"): record for record in (manifest or {}).get("host_file_entries", [])
                 if record.get("ownership") == "externally_owned"}
    for kind, relative in HOST_FILE_KINDS[host]:
        source = "resources/%s" % relative
        expected_hash = bundle_hashes.get(source)
        if expected_hash is None:
            # A missing bundle record is a package defect, not a reason to
            # guess at the host root.
            raise DomainError("host_plan_invalid", "Bundled host file is missing from package-assets.json",
                              {"source": source})
        destination = roots.host_roots[host] / relative
        skill_name = _skill_name(relative) if kind == "skill" else None
        record_owned = owned.get(str(destination))
        current_hash = None
        link_state = _link_state(destination, roots.host_roots[host])
        if link_state is not None:
            # A-002: a symlink at (or above) a declared adaptation path. The
            # link's resolved file content classifies the entry; the plan
            # NEVER writes through the link. Identical bundle content is a
            # safe reuse in BOTH preview and apply. An installer-owned path
            # whose linked content drifted is an explicit managed link
            # replacement (backup + journal); an unowned link is the user's
            # and stays a conflict. Uninstall removes only a link whose
            # content matches the RECORDED baseline (the link itself is
            # unlinked; the external target is untouched); any other link is
            # kept.
            linked_hash = link_state.get("linked_hash")
            # A per-file ownership record cannot authorize replacing a shared
            # skills/ or agents/ ancestor, nor any unknown ancestor link.
            individual_link = (link_state["link"] == destination or
                               (kind == "skill" and link_state["link"] == destination.parent))
            if not individual_link:
                action = "reuse_external" if linked_hash == expected_hash and operation != "uninstall" else "conflict"
            elif operation == "uninstall":
                if record_owned is not None and linked_hash is not None \
                        and linked_hash == record_owned.get("installed_hash"):
                    action = "remove_owned_link"
                elif record_owned is not None:
                    action = "keep_modified"
                else:
                    action = "keep"
            elif linked_hash == expected_hash:
                action = "reuse_owned" if record_owned is not None else "reuse_external"
            elif record_owned is not None and linked_hash == record_owned.get("installed_hash"):
                action = "replace_owned_link"
            elif record_owned is not None:
                action = "keep_modified"
            else:
                action = "conflict"
            entries.append({"host": host, "kind": kind, "source": source,
                            "destination": str(destination), "expected_hash": expected_hash,
                            "current_hash": None, "action": action,
                            "owned": record_owned is not None,
                            "symlink": True,
                            "managed_link": action in ("replace_owned_link", "remove_owned_link"),
                            "managed_link_path": str(link_state["link"]),
                            "managed_link_target": link_state.get("target"),
                            "linked_hash": linked_hash,
                            "skill": skill_name,
                            "bundle_root": str(roots.bundle_root) if roots.bundle_root else str(_package_root())})
            continue
        if destination.exists() or destination.is_symlink():
            if not destination.is_file():
                entries.append({"host": host, "kind": kind, "source": source,
                                "destination": str(destination), "expected_hash": expected_hash,
                                "current_hash": None, "action": "conflict", "owned": False,
                                "bundle_root": str(roots.bundle_root) if roots.bundle_root else str(_package_root())})
                continue
            current_hash = _sha256(destination)
        if operation == "uninstall":
            if record_owned is None:
                action = "keep"
            elif destination.is_symlink() or not destination.is_file():
                action = "remove_missing"
            elif current_hash != record_owned.get("installed_hash"):
                action = "keep_modified"
            else:
                action = "remove_owned"
        elif current_hash == expected_hash:
            action = "reuse_owned" if record_owned is not None else "reuse_external"
        elif (operation == "update" and record_owned is None
              and _upgradeable_external(external.get(str(destination)), current_hash, host, kind,
                                        source, str(destination))):
            # Unchanged historically reused file: refresh it under upgrade
            # authorization. Identical bytes are not authorship evidence; a
            # consistent historical record plus unchanged bytes is the only
            # key that opens this path.
            action = "upgrade_external"
        elif record_owned is not None and current_hash != record_owned.get("installed_hash"):
            # Owned but modified by the user: honor the same conflict policy
            # as cache files (_file_action) — keep by default, overwrite or
            # write-new only on the explicit flag.
            if conflict_policy == "overwrite":
                action = "overwrite"
            elif conflict_policy == "new":
                action = "write_new"
            else:
                action = "keep_modified"
        elif record_owned is not None:
            # Owned and unmodified, but the bundle content changed (a new
            # version of the same resource): the installer already owns the
            # path, so refresh it — same rule as cache files (_file_action
            # overwrite). An unowned path never reaches this branch.
            action = "overwrite"
        elif current_hash is not None:
            # Unowned path with different content: the file belongs to the
            # user; report a conflict instead of taking the path over.
            action = "conflict"
        else:
            action = "write"
        entries.append({
            "host": host,
            "kind": kind,
            "source": source,
            "destination": str(destination),
            "expected_hash": expected_hash,
            "current_hash": current_hash,
            "action": action,
            "owned": record_owned is not None,
            "skill": skill_name,
            "bundle_root": str(roots.bundle_root) if roots.bundle_root else str(_package_root()),
        })
    entries.extend(_plan_stale_host_files(host, roots, operation, manifest, bundle_hashes,
                                          {entry["destination"] for entry in entries}))
    return entries


def _upgradeable_external(record: Optional[dict], current_hash: Optional[str], host: str,
                          kind: str, source: str, destination: str) -> bool:
    """Whether an historically reused (externally_owned) file may be refreshed.

    The narrow key the approved external-host-upgrade repair opens (user
    authorization 2026-11-23): every part of the recorded identity must be
    consistent — host, kind, package-relative source, destination, a valid
    historical version id — and the bytes on disk must still match the
    recorded baseline. Identical bytes alone never prove the old install
    authored the file; a tampered, partial, or inconsistent record keeps the
    file the user's, so this returns False and the caller reports a conflict
    instead of taking the path over.
    """
    if not isinstance(record, dict):
        return False
    if record.get("host") != host or record.get("kind") != kind:
        return False
    if record.get("source") != source or record.get("destination") != destination:
        return False
    installed_hash = record.get("installed_hash")
    if not isinstance(installed_hash, str) or not installed_hash:
        return False
    if not _valid_version(record.get("version")):
        return False
    return current_hash == installed_hash


def _plan_stale_host_files(host: str, roots: Roots, operation: str, manifest: Optional[dict],
                           bundle_hashes: Mapping, planned_destinations: Optional[set] = None) -> List[dict]:
    """Retire recorded host files whose resource left the new package.

    The declared loop above only iterates the *current* HOST_FILE_KINDS, so a
    manifest record for a source that no longer exists in the new bundle (a
    skill removed from the package) would survive every update and uninstall
    silently. This pass plans the retirement of exactly those records: only
    owned records on this host whose destination sits inside the currently
    selected host root. Records for other hosts or other host roots are left
    to whatever invocation resolves them; nothing here is guessed.

    A missing file drops its record only (remove_missing); an unmodified
    record is removed with the normal backup/journal/prune path
    (remove_owned); a user-modified file is kept and reported
    (keep_modified) — user content is never deleted.
    """
    if operation not in ("update", "uninstall"):
        return []
    entries = []
    planned = set(planned_destinations or ())
    host_root = roots.host_roots[host]
    current_sources = set(bundle_hashes)
    for record in (manifest or {}).get("host_file_entries", []):
        if record.get("ownership") != "owned" or record.get("host") != host:
            continue
        source = record.get("source") or ""
        destination = record.get("destination")
        if not isinstance(destination, str) or destination in planned:
            continue
        if source in current_sources or not source.startswith("resources/"):
            # Still bundled, or not a package resource: not stale. The
            # declared loop above already planned it or reported a defect.
            continue
        target = Path(destination)
        if not _within(target, host_root):
            # Another root's record: it stays for whatever invocation
            # resolves that root.
            continue
        planned.add(destination)
        expected_hash = record.get("installed_hash")
        current_hash = None
        if target.exists() or target.is_symlink():
            current_hash = _sha256(target) if target.is_file() and not target.is_symlink() else None
        if not target.exists() and not target.is_symlink():
            action = "remove_missing"
        elif current_hash is not None and current_hash == expected_hash:
            action = "remove_owned"
        else:
            # Symlinked, non-regular, or user-modified: keep and report.
            action = "keep_modified"
        entries.append({
            "host": host,
            "kind": record.get("kind") or "skill",
            "source": source,
            "destination": destination,
            # The resource is gone from the bundle; the recorded baseline is
            # the hash the installer put on disk, not a bundle expectation.
            "expected_hash": expected_hash,
            "current_hash": current_hash,
            "action": action,
            "owned": True,
            "stale": True,
            "bundle_root": str(roots.bundle_root) if roots.bundle_root else str(_package_root()),
        })
    return entries


# ---------------------------------------------------------------------------
# PI-I5 transactional apply


class _Lock:
    """Exclusive lock file under the user root."""

    def __init__(self, path: Path, timeout: float = 5.0) -> None:
        self.path = path
        self.timeout = timeout
        self.acquired = False
        self.handle = None

    def __enter__(self) -> "_Lock":
        import fcntl

        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.handle = self.path.open("a+")
        deadline = time.time() + self.timeout
        while True:
            try:
                fcntl.flock(self.handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                self.acquired = True
                return self
            except OSError:
                if time.time() >= deadline:
                    self.handle.close()
                    raise DomainError("installer_lock_timeout", "Another installer operation is in progress",
                                      {"lock": str(self.path)})
                time.sleep(0.05)

    def __exit__(self, *exc) -> None:
        if self.acquired and self.handle is not None:
            import fcntl

            fcntl.flock(self.handle.fileno(), fcntl.LOCK_UN)
        if self.handle is not None:
            self.handle.close()


def apply_plan(plan: dict, *, roots: Roots) -> dict:
    """Execute a plan with re-verification under the user-root lock."""
    resolved = roots.resolved()
    if plan.get("schema") != "fstar.install-plan.v1":
        raise DomainError("invalid_plan", "apply_plan expects an fstar.install-plan.v1 plan")
    operation = plan.get("operation")
    version = plan.get("version")
    _validate_plan_paths(plan, resolved)
    with _Lock(resolved.user_root / ".install.lock"):
        _recover_abandoned_transactions(resolved)
        _reverify(plan)
        operation_id = "op-%s" % uuid.uuid4().hex[:12]
        backup_root = resolved.user_root / "install-backups" / operation_id
        applied = {"files": [], "settings": [], "kept": [], "removed": [], "reused": []}
        journal = _Journal(backup_root / "journal.jsonl", resolved)
        token = _TRANSACTION.set(journal)
        try:
            for entry in plan.get("files", []):
                _apply_file(entry, resolved, backup_root, applied)
            for entry in plan.get("settings_entries", []):
                _apply_setting(entry, resolved, operation, backup_root, applied)
            for entry in plan.get("host_files", []):
                _apply_host_file(entry, resolved, backup_root, applied)
            if operation == "uninstall":
                _commit_uninstall_manifest(resolved, applied, operation_id, plan)
            else:
                _commit_manifest(resolved, plan, applied, operation_id, version)
            _write_entry_index(resolved, plan, applied, operation_id)
        except BaseException:
            _TRANSACTION.reset(token)
            token = None
            journal.restore()
            raise
        else:
            journal.complete()
        finally:
            if token is not None:
                _TRANSACTION.reset(token)
    return {"operation": operation, "operation_id": operation_id, "applied": applied,
            "conflicts": plan.get("conflicts", []), "backup_root": str(backup_root)}


_TRANSACTION = ContextVar("installer_transaction", default=None)


class _Journal:
    """Durable write-ahead journal for one transaction.

    Each entry is flushed and fsynced before the corresponding write, so a
    hard crash leaves a replayable record. Recovery restores in reverse order
    and keeps content that changed after our write (PI-05).
    """

    def __init__(self, path: Path, roots: Roots) -> None:
        self.path = path
        self.roots = roots
        self.entries: List[dict] = []

    def _append(self, record: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(record, ensure_ascii=False) + "\n")
            stream.flush()
            os.fsync(stream.fileno())

    def record_write(self, path: Path, before: Optional[bytes], after: bytes) -> None:
        self.entries.append({"path": path, "before": before, "after": after})
        self._append({"path": str(path),
                      "before": base64.b64encode(before).decode("ascii") if before is not None else None,
                      "after_sha": _sha256_bytes(after)})

    def record_remove(self, path: Path, before: bytes) -> None:
        self.entries.append({"path": path, "before": before, "after": None})
        self._append({"path": str(path),
                      "before": base64.b64encode(before).decode("ascii"), "after_sha": None})

    def record_link_remove(self, path: Path) -> None:
        """Journal a symlink removal so restore recreates the exact link.

        The external target is never read; only the link's own target string
        is recorded (A-002).
        """
        try:
            target = os.readlink(str(path))
        except OSError:
            target = None
        self.entries.append({"path": path, "link_target": target, "after_sha": None})
        self._append({"path": str(path), "link_target": target, "after_sha": None})

    def record_mkdir(self, path: Path, ancestors: Optional[Sequence[Path]] = None) -> None:
        """Remember directories this transaction created.

        Restore replays entries in reverse, so directories are stored
        outermost-first: the deepest directory is removed before its
        parent's emptiness is checked. Restore removes each recorded
        directory only if it is empty at rollback time (iterdir guard plus
        rmdir's ENOTEMPTY), so content added after our write survives.
        Duplicates are collapsed; existing directories are harmless no-op
        records.
        """
        # Callers may collect ancestors innermost-first (walking up from the
        # destination); normalize to outermost-first here.
        ordered = list(ancestors or ())
        ordered.reverse()
        ordered.append(path)
        seen = set()
        for directory in ordered:
            if directory in seen:
                continue
            seen.add(directory)
            existed = directory.is_dir()
            if not existed:
                self._append({"mkdir": str(directory)})
            self.entries.append({"mkdir": str(directory), "existed": existed})

    def restore(self) -> None:
        if _restore_entries(self.entries, self.roots):
            self.path.unlink(missing_ok=True)

    def complete(self) -> None:
        self.path.unlink(missing_ok=True)


def _restore_entries(entries: Sequence[Mapping], roots: Roots) -> bool:
    """Undo recorded writes, returning false when any entry needs retry."""
    boundaries = (roots.user_root, *roots.host_roots.values())

    def unsafe_parent(path: Path) -> bool:
        matching = [root for root in boundaries if _within(path, root)]
        if not matching:
            return True
        root = max(matching, key=lambda value: len(value.parts))
        parent = path.parent
        while parent != root:
            if parent.is_symlink():
                return True
            parent = parent.parent
        return False

    blocked = set()
    incomplete = False
    # A previous replay may have restored all writes to a path before a
    # different path blocked. Recognize its original state on retry.
    first = {}
    for item in entries:
        if "path" in item:
            first.setdefault(Path(item["path"]), item)
    restored = set()
    for path, item in first.items():
        if unsafe_parent(path):
            continue
        try:
            if "link_target" in item:
                if path.is_symlink() and os.readlink(str(path)) == item["link_target"]:
                    restored.add(path)
            elif not path.is_symlink() and (not path.exists() or path.is_file()):
                current = path.read_bytes() if path.is_file() else None
                if current == item.get("before"):
                    restored.add(path)
        except OSError:
            pass
    for item in reversed(list(entries)):
        if "mkdir" in item:
            directory = Path(item["mkdir"])
            if not item.get("existed"):
                try:
                    if unsafe_parent(directory) or directory.is_symlink():
                        incomplete = True
                    elif directory.is_dir():
                        if any(directory.iterdir()):
                            incomplete = True
                        else:
                            directory.rmdir()
                    elif directory.exists():
                        incomplete = True
                except OSError:
                    incomplete = True
            continue
        path = Path(item["path"])
        if path in restored:
            continue
        if path in blocked or unsafe_parent(path):
            incomplete = True
            continue
        # A later symlink or directory is user state, not a missing file.
        if path.is_symlink() or (path.exists() and not path.is_file()):
            blocked.add(path)
            incomplete = True
            continue
        if "link_target" in item:
            # A-002: restore a removed managed link. Only when the current
            # state is still the file this transaction wrote (the planned
            # payload hash) or already absent (an earlier reversed entry
            # removed it): a later user edit at the path is kept, never
            # clobbered. The external target is never written through.
            try:
                current = path.read_bytes() if path.is_file() and not path.is_symlink() else None
            except OSError:
                incomplete = True
                continue
            if current is not None and not _matches_written_state(current, item):
                blocked.add(path)
                incomplete = True
                continue
            target = item.get("link_target")
            path.unlink(missing_ok=True)
            if isinstance(target, str) and target:
                os.symlink(target, str(path))
            continue
        try:
            current = path.read_bytes() if path.is_file() else None
        except OSError:
            incomplete = True
            continue
        before = item.get("before")
        if current == before:
            continue  # the journaled write never landed
        if not _matches_written_state(current, item):
            blocked.add(path)  # changed after our write: keep it
            incomplete = True
            continue
        if before is None:
            path.unlink(missing_ok=True)
        else:
            _atomic_write_bytes(path, before)
    return not incomplete


def _matches_written_state(current: Optional[bytes], item: Mapping) -> bool:
    if "after" in item:
        after = item["after"]
        return current is None if after is None else current == after
    after_sha = item.get("after_sha")
    if after_sha is None:
        return current is None
    return current is not None and _sha256_bytes(current) == after_sha


def _recover_abandoned_transactions(roots: Roots) -> None:
    """Replay journals left by a crashed install/update/uninstall.

    Entries are only restored when they live under a root this invocation
    actually resolved (the user root or one of the current host roots).
    A journal holding entries outside those roots is kept pending instead
    of being deleted: the host root now depends on where the command runs
    (project-level vs ``--user-level``), so a crash journal recorded
    against another host root must stay replayable until an invocation
    resolves it — deleting it would abandon the half-written state.
    """
    backups = roots.user_root / "install-backups"
    if not backups.is_dir():
        return
    for journal in sorted(backups.glob("op-*/journal.jsonl")):
        if not re.fullmatch(r"op-[0-9a-f]{12}", journal.parent.name):
            continue
        entries = []
        skipped = False
        try:
            lines = journal.read_text(encoding="utf-8").splitlines()
        except OSError:
            continue
        for line in lines:
            try:
                record = json.loads(line)
                if "mkdir" in record:
                    directory = Path(record["mkdir"])
                    if any(_within(directory.resolve(), root) for root in roots.host_roots.values()):
                        entries.append({"mkdir": str(directory), "existed": False})
                    else:
                        skipped = True
                    continue
                path = Path(record["path"])
                # Older journals can use an alias above the managed root
                # (for example macOS /var -> /private/var).
                if not any(_within(path, root) for root in (roots.user_root, *roots.host_roots.values())):
                    path = path.parent.resolve() / path.name
                resolved_path = path if "link_target" in record else path.resolve()
                if not (_within(resolved_path, roots.user_root)
                        or any(_within(resolved_path, root) for root in roots.host_roots.values())):
                    skipped = True
                    continue
                before = (base64.b64decode(record["before"])
                          if record.get("before") is not None else None)
                if "link_target" in record:
                    # A-002: a journaled managed-link replacement. The link
                    # target string is the restore record; the path's own
                    # containment (not the link's resolution) decides
                    # replayability, because the recorded target may point
                    # anywhere.
                    if not any(_within(path, root) for root in roots.host_roots.values()):
                        skipped = True
                        continue
                    entries.append({"path": path, "link_target": record["link_target"],
                                    "after_sha": record.get("after_sha")})
                    continue
                entries.append({"path": path, "before": before,
                                "after_sha": record.get("after_sha")})
            except (ValueError, KeyError, TypeError):
                skipped = True  # Preserve an unreadable journal for inspection.
        complete = _restore_entries(entries, roots)
        if not skipped and complete:
            journal.unlink(missing_ok=True)


def pending_transactions(user_root: Path) -> List[str]:
    """Read-only: operation ids whose journal was never completed."""
    backups = user_root / "install-backups"
    if not backups.is_dir():
        return []
    return sorted(journal.parent.name for journal in backups.glob("op-*/journal.jsonl")
                  if re.fullmatch(r"op-[0-9a-f]{12}", journal.parent.name))


def recover_pending(roots: Roots) -> dict:
    """Explicitly replay journals left by a crashed transaction."""
    resolved = roots.resolved()
    with _Lock(resolved.user_root / ".install.lock"):
        pending = pending_transactions(resolved.user_root)
        _recover_abandoned_transactions(resolved)
        remaining = pending_transactions(resolved.user_root)
    return {"recovered": [item for item in pending if item not in remaining],
            "pending": remaining}


def _validate_plan_paths(plan: dict, roots: Roots) -> None:
    if plan.get("operation") not in ("install", "update", "uninstall") or not _valid_version(plan.get("version")):
        raise DomainError("invalid_plan", "Invalid operation or version")
    cache = roots.user_root / "resources" / plan["version"]
    for entry in plan.get("files", []):
        relative = _safe_relative(entry["relative"], "destination")
        destination = Path(entry["destination"])
        if destination != cache / relative:
            raise DomainError("unsafe_path", "Plan destination does not match the version cache")
        _reject_symlink_ancestors(destination, roots.user_root)
        _safe_relative(entry["source"], "source")
    for entry in plan.get("settings_entries", []):
        host = entry["host"]
        if host not in roots.host_roots or Path(entry["settings_path"]) != roots.host_roots[host] / _settings_file(host):
            raise DomainError("unsafe_path", "Settings target does not match the selected host root")
        _reject_symlink_ancestors(Path(entry["settings_path"]), roots.host_roots[host])
    for entry in plan.get("host_files", []):
        host = entry["host"]
        expected_relative = None
        if entry.get("stale"):
            # A retired (no-longer-bundled) record: the source is a safe
            # package-relative path and the destination must sit inside the
            # selected host root, but it cannot match a current declared
            # adaptation — the resource left the bundle.
            if host not in roots.host_roots:
                raise DomainError("unsafe_path", "Stale host file targets an unselected host",
                                  {"destination": entry.get("destination")})
            source = entry["source"]
            if not source.startswith("resources/"):
                raise DomainError("unsafe_path", "Stale host file source is not a package resource",
                                  {"source": entry.get("source")})
            relative = _safe_relative(source[len("resources/"):], "stale host file")
            if not relative.parts or relative.parts[0] not in ("skills", "agents"):
                raise DomainError("unsafe_path", "Stale host file source is not a declared adaptation kind",
                                  {"source": entry.get("source")})
            destination = Path(entry["destination"])
            if not _within(destination, roots.host_roots[host]):
                raise DomainError("unsafe_path", "Stale host file target is outside the selected host root",
                                  {"destination": entry.get("destination")})
            if entry.get("action") not in ("keep_modified", "remove_missing"):
                # remove_owned touches the path; the symlink check applies.
                _reject_symlink_ancestors(destination, roots.host_roots[host])
            continue
        for kind, relative in HOST_FILE_KINDS.get(host, ()):
            if entry["source"] == "resources/%s" % relative:
                expected_relative = relative
                break
        if (host not in roots.host_roots or expected_relative is None
                or Path(entry["destination"]) != roots.host_roots[host] / expected_relative):
            raise DomainError("unsafe_path", "Host file target does not match the declared host adaptation",
                              {"destination": entry.get("destination")})
        _safe_relative(expected_relative, "host file")
        if entry.get("action") not in ("conflict", "keep", "keep_modified", "remove_missing",
                                       "reuse_owned", "reuse_external"):
            # Entries that will never be written (a user's symlink or modified
            # file at the path, or content already matching the bundle through
            # a link) are only reported; the symlink check applies to paths
            # the transaction will actually touch. A managed link action
            # unlinks the link itself (a real path inside the host root), so
            # only the chain ABOVE that link must be symlink-free.
            if entry.get("action") in ("replace_owned_link", "remove_owned_link"):
                _reject_symlink_ancestors(Path(entry["managed_link_path"]).parent, roots.host_roots[host])
            else:
                _reject_symlink_ancestors(Path(entry["destination"]), roots.host_roots[host])
        _safe_relative(entry["source"], "source")
    for path in (roots.user_root / ".install.lock", roots.user_root / "install-backups",
                 roots.user_root / ".install-manifest.json", roots.user_root / ".asset-hashes.json",
                 roots.user_root / "version", roots.user_root / "entry-index.json", cache / "manifest.json"):
        _reject_symlink_ancestors(path, roots.user_root)


def _reverify(plan: dict) -> None:
    """Detect concurrent edits since the plan was built (PI-05/T8)."""
    for entry in plan.get("files", []):
        path = Path(entry["destination"])
        recorded = entry.get("current_hash")
        actual = _sha256(path) if path.exists() and path.is_file() else None
        if recorded != actual:
            raise DomainError("installer_plan_stale", "Target changed after the plan was built",
                              {"path": str(path), "planned_hash": recorded, "actual_hash": actual})
    for entry in plan.get("settings_entries", []):
        path = Path(entry["settings_path"])
        actual = _sha256(path) if path.is_file() else None
        if entry.get("settings_digest") != actual:
            raise DomainError("installer_plan_stale", "Host settings changed after the plan was built",
                              {"path": str(path)})
    for entry in plan.get("host_files", []):
        path = Path(entry["destination"])
        # A non-regular target is "no hash" the same way plan time saw it:
        # a symlink planned as a conflict must not abort the transaction
        # with a stale error (is_file() follows symlinks, so the explicit
        # is_symlink() check matters). Only a real change from the planned
        # state (regular file replaced, or hash drift) is stale.
        actual = _sha256(path) if path.is_file() and not path.is_symlink() else None
        if entry.get("symlink"):
            # The planned state was a symlink at (or above) the destination
            # with a recorded target; a real change is that link no longer
            # existing or pointing elsewhere.
            link = Path(entry["managed_link_path"])
            try:
                target = os.readlink(str(link)) if link.is_symlink() else None
            except OSError:
                target = None
            linked_hash = _sha256(path) if path.is_file() else None
            if target != entry.get("managed_link_target") or linked_hash != entry.get("linked_hash"):
                raise DomainError("installer_plan_stale", "Host file changed after the plan was built",
                                  {"path": str(link)})
            continue
        if entry.get("current_hash") != actual:
            raise DomainError("installer_plan_stale", "Host file changed after the plan was built",
                              {"path": str(path)})


def _apply_file(entry: dict, roots: Roots, backup_root: Path, applied: dict) -> None:
    action = entry["action"]
    destination = Path(entry["destination"])
    if action in ("keep", "noop", "keep_modified", "remove_missing", "conflict"):
        # A conflict is not an error: the file belongs to the user and is
        # reported as a conflict instead of being overwritten.
        applied["kept"].append({"path": str(destination), "action": action})
        return
    _reverify({"files": [entry]})
    if action == "remove":
        backup = _backup(backup_root, destination, roots.user_root)
        journal = _TRANSACTION.get()
        if journal is not None:
            journal.record_remove(destination, destination.read_bytes())
        destination.unlink()
        applied["removed"].append({"path": str(destination), "backup": backup})
        return
    if action == "write_new":
        target = destination.with_name(destination.name + ".new")
        _reject_symlink_ancestors(target.parent, roots.user_root)
        if target.exists() or target.is_symlink():
            # An existing .new belongs to someone else; never clobber it.
            applied["kept"].append({"path": str(target), "action": "existing_new_conflict"})
            return
        payload = _source_bytes(entry)
        _atomic_write_bytes(target, payload)
        applied["files"].append({"path": str(target), "action": action, "backup": None,
                                 "written_hash": _sha256_bytes(payload)})
        return
    if action in ("write", "overwrite"):
        _reject_symlink_ancestors(destination, roots.user_root)
        payload = _source_bytes(entry)
        if entry.get("expected_hash") is not None and _sha256_bytes(payload) != entry["expected_hash"]:
            raise DomainError("resource_integrity", "Source file no longer matches its planned hash",
                              {"source": entry["source"]})
        backup = None
        if destination.exists():
            backup = _backup(backup_root, destination, roots.user_root)
        _atomic_write_bytes(destination, payload)
        applied["files"].append({"path": str(destination), "action": action, "backup": backup,
                                 "written_hash": _sha256_bytes(payload)})
        return
    raise DomainError("invalid_plan_action", "Unknown planned action", {"action": action})


def _reject_symlink_ancestors(path: Path, root: Path) -> None:
    """Refuse to write through a symlinked ancestor outside the given root."""
    try:
        resolved = path.resolve()
    except OSError as exc:
        raise DomainError("unsafe_path", "Cannot resolve target path", {"path": str(path), "reason": str(exc)})
    if not _within(resolved, root.resolve()):
        raise DomainError("unsafe_path", "Target resolves outside the managed root",
                          {"path": str(path), "resolved": str(resolved), "root": str(root)})


def _bundle_source_file(source: str, bundle_root: Path) -> Path:
    """Translate a plan ``resources/...`` source to its repository path.

    Plan and manifest records keep the historical ``resources/...`` source
    spelling (the recorded install baseline contract); after the package
    restructure the physical files live at their new repository roots
    recorded in package-assets.json (design §2.7). This resolves a
    ``resources/<relative>`` plan source to the physical file via the
    bundle manifest's destination mapping.
    """
    if not source.startswith("resources/"):
        return bundle_root / source
    manifest = load_bundle_manifest(bundle_root)
    for record in manifest.get("files", []):
        if record.get("destination") == source and record.get("kind") == "resource":
            return bundle_root / record["source"]
    raise DomainError("bundle_manifest_unavailable", "No bundled resource for plan source",
                      {"source": source})


def _source_bytes(entry: dict) -> bytes:
    bundle_root = Path(entry["bundle_root"]).resolve() if "bundle_root" in entry else _package_root()
    target = _bundle_source_file(entry["source"], bundle_root).resolve()
    if not _within(target, bundle_root) or not target.is_file():
        raise DomainError("unsafe_path", "Planned source is outside the bundle", {"path": str(target)})
    return target.read_bytes()


def _backup(backup_root: Path, path: Path, user_root: Path) -> Optional[str]:
    if not path.exists():
        return None
    if _within(path, user_root):
        relative = path.relative_to(user_root)
    else:
        # Settings outside the user root are backed up under a marked name so
        # restore never writes outside a known root.
        relative = Path("_external") / path.name
    target = backup_root / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(str(path), str(target))
    return str(target)


def _backup_link(backup_root: Path, path: Path) -> Optional[str]:
    """Back up a symlink itself (the link, not the target content).

    A JSON sidecar records the link target so a manual restore can recreate
    the exact link; the backup never reads or copies the external target.
    """
    if not path.is_symlink():
        return None
    relative = Path("_links") / (str(path).replace(os.sep, "__"))
    target = backup_root / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        record = {"path": str(path), "target": os.readlink(str(path))}
    except OSError:
        record = {"path": str(path), "target": None}
    target.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    return str(target)


def _atomic_write_bytes(path: Path, payload: bytes) -> None:
    journal = _TRANSACTION.get()
    if journal is not None:
        journal.record_write(path, path.read_bytes() if path.is_file() else None, payload)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp-%s" % uuid.uuid4().hex[:8])
    with temporary.open("wb") as stream:
        stream.write(payload)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temporary, path)


def _atomic_write_json(path: Path, payload) -> None:
    _atomic_write_bytes(path, (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))


def _apply_setting(entry: dict, roots: Roots, operation: str, backup_root: Path, applied: dict) -> None:
    path = Path(entry["settings_path"])
    prior = next((item for item in reversed(applied["settings"]) if item["path"] == str(path)), None)
    expected = prior["written_hash"] if prior else entry.get("settings_digest")
    if (_sha256(path) if path.is_file() else None) != expected:
        raise DomainError("installer_plan_stale", "Settings changed during installation", {"path": str(path)})
    document = _read_settings(path)
    if entry["action"] == "reuse_external":
        applied["reused"].append({"path": str(path), "event": entry["event"],
                                  "semantic": entry["semantic"], "ownership": "externally_owned"})
        return
    if entry["action"] == "keep":
        applied["kept"].append({"path": str(path), "action": "keep", "event": entry["event"]})
        return
    if entry["action"] == "remove_owned":
        removed = _remove_owned_hooks(document, entry)
        if removed == 0:
            applied["kept"].append({"path": str(path), "action": "no_owned_entry", "event": entry["event"]})
            return
    else:
        removed = _append_hook(document, entry)
    if (entry["action"] == "remove_owned" and entry.get("settings_file_created")
            and not document):
        # The installer created this settings file (recorded at install time)
        # and the last owned entry is now gone: removing the file restores the
        # host root to its pre-install state instead of leaving an empty
        # document behind. Journaled like any removal.
        journal = _TRANSACTION.get()
        if journal is not None:
            journal.record_remove(path, path.read_bytes())
        path.unlink(missing_ok=True)
        applied["settings"].append({"path": str(path), "event": entry["event"],
                                    "semantic": entry["semantic"], "action": "remove_owned_file",
                                    "backup": None, "removed": removed, "written_hash": None})
        return
    backup = _backup(backup_root, path, roots.user_root) if path.exists() else None
    _atomic_write_json(path, document)
    applied["settings"].append({
        "path": str(path),
        "event": entry["event"],
        "semantic": entry["semantic"],
        "action": entry["action"],
        "backup": backup,
        "removed": removed,
        "written_hash": _sha256(path),
    })


def _apply_host_file(entry: dict, roots: Roots, backup_root: Path, applied: dict) -> None:
    """Apply one host-side skill/agent file.

    Same rules as every other managed write: journal before write, backup
    outside the user root under a marked name, never clobber a path whose
    content changed after the plan was built.
    """
    action = entry["action"]
    destination = Path(entry["destination"])
    if action in ("keep", "conflict", "keep_modified", "reuse_external", "reuse_owned",
                  "remove_missing"):
        # A conflict or a missing target is not an error: the path belongs
        # to the user (or is already gone) and is reported, never faked.
        applied["reused" if action.startswith("reuse") else "kept"].append(
            {"path": str(destination), "action": action, "host": entry["host"], "kind": entry["kind"]})
        return
    if action == "remove_owned_link":
        # A-002 (uninstall): the installer owns this path and the link's
        # content matches the recorded baseline. Only the LINK is removed
        # (backed up and journaled for recovery); the external target is
        # never written, moved, or deleted.
        link = Path(entry["managed_link_path"])
        host_root = roots.host_roots[entry["host"]]
        _reject_symlink_ancestors(link.parent, host_root)
        if not link.is_symlink():
            raise DomainError("installer_plan_stale", "Planned link is no longer a symlink",
                              {"path": str(link)})
        backup = _backup_link(backup_root, link)
        journal = _TRANSACTION.get()
        if journal is not None:
            journal.record_link_remove(link)
        link.unlink()
        applied["removed"].append({"path": str(link), "backup": backup,
                                   "replaced_link_target": entry.get("managed_link_target"),
                                   "host": entry["host"], "kind": entry["kind"]})
        _prune_empty_host_dir(link.parent, roots)
        _prune_empty_host_dir(link.parent.parent, roots)
        return
    if action == "replace_owned_link":
        # A-002: the installer owns this path, but the current state is a
        # user-made symlink whose content drifted. The link is removed and a
        # regular file written in its place — the link itself is backed up
        # and journaled (as a symlink record, so rollback restores the link
        # rather than deleting user content) and the EXTERNAL target is never
        # written through.
        link = Path(entry["managed_link_path"])
        host_root = roots.host_roots[entry["host"]]
        # Only the chain above the link must be symlink-free; the link itself
        # is the thing being replaced.
        _reject_symlink_ancestors(link.parent, host_root)
        if not link.is_symlink():
            raise DomainError("installer_plan_stale", "Planned link is no longer a symlink",
                              {"path": str(link)})
        backup = _backup_link(backup_root, link)
        journal = _TRANSACTION.get()
        if journal is not None:
            journal.record_link_remove(link)
        link.unlink()
        payload = _source_bytes(entry)
        if entry.get("expected_hash") is not None and _sha256_bytes(payload) != entry["expected_hash"]:
            raise DomainError("resource_integrity", "Source file no longer matches its planned hash",
                              {"source": entry["source"]})
        destination = Path(entry["destination"])
        if journal is not None:
            missing = []
            current = destination.parent
            while current != host_root and current != current.parent:
                if not current.is_dir():
                    missing.append(current)
                current = current.parent
            journal.record_mkdir(destination.parent, ancestors=missing)
        _atomic_write_bytes(destination, payload)
        applied["files"].append({"path": str(destination), "action": action, "backup": backup,
                                 "written_hash": _sha256_bytes(payload),
                                 "replaced_link": str(link),
                                 "replaced_link_target": entry.get("managed_link_target"),
                                 "host": entry["host"], "kind": entry["kind"]})
        return
    if action == "remove_owned":
        backup = _backup(backup_root, destination, roots.user_root)
        journal = _TRANSACTION.get()
        if journal is not None:
            journal.record_remove(destination, destination.read_bytes())
        destination.unlink()
        applied["removed"].append({"path": str(destination), "backup": backup,
                                   "host": entry["host"], "kind": entry["kind"]})
        _prune_empty_host_dir(destination.parent, roots)
        _prune_empty_host_dir(destination.parent.parent, roots)
        return
    if action == "write" or (action in ("overwrite", "upgrade_external") and destination.exists()):
        # Host files live under the HOST root, not the user data root; the
        # symlink-ancestor boundary is the host root that owns this file.
        _reject_symlink_ancestors(destination, roots.host_roots[entry["host"]])
    if action == "write_new":
        target = destination.with_name(destination.name + ".new")
        _reject_symlink_ancestors(target.parent, roots.host_roots[entry["host"]])
        if target.exists() or target.is_symlink():
            # An existing .new belongs to someone else; never clobber it.
            applied["kept"].append({"path": str(target), "action": "existing_new_conflict",
                                     "host": entry["host"], "kind": entry["kind"]})
            return
        payload = _source_bytes(entry)
        _atomic_write_bytes(target, payload)
        applied["files"].append({"path": str(target), "action": action, "backup": None,
                                 "written_hash": _sha256_bytes(payload),
                                 "host": entry["host"], "kind": entry["kind"]})
        return
    if action == "overwrite" and not destination.exists():
        # Nothing to overwrite: fall through to a plain write.
        action = "write"
    if action == "upgrade_external" and not destination.exists():
        # The plan saw unchanged recorded bytes; the file vanished between
        # plan and apply. _reverify above already refuses that as a changed
        # target, so this branch is defense in depth only.
        action = "write"
    if action in ("write", "overwrite", "upgrade_external"):
        payload = _source_bytes(entry)
        if entry.get("expected_hash") is not None and _sha256_bytes(payload) != entry["expected_hash"]:
            raise DomainError("resource_integrity", "Source file no longer matches its planned hash",
                              {"source": entry["source"]})
        backup = _backup(backup_root, destination, roots.user_root)
        # The journal covers the file write; every directory the write will
        # create between the host root and the file is recorded so restore
        # removes only what this install made.
        journal = _TRANSACTION.get()
        if journal is not None:
            missing = []
            current = destination.parent
            host_root = roots.host_roots[entry["host"]]
            while current != host_root and current != current.parent:
                if not current.is_dir():
                    missing.append(current)
                current = current.parent
            journal.record_mkdir(destination.parent, ancestors=missing)
        _atomic_write_bytes(destination, payload)
        applied["files"].append({"path": str(destination), "action": action, "backup": backup,
                                 "written_hash": _sha256_bytes(payload),
                                 "host": entry["host"], "kind": entry["kind"]})
        return
    raise DomainError("invalid_plan_action", "Unknown planned action", {"action": action})


def _prune_empty_host_dir(directory: Path, roots: Roots) -> None:
    """Remove a container directory only when this install emptied it.

    The candidate must be a declared adaptation container (skills/,
    skills/fstar-* or agents/ under a host root) and empty; anything with
    content is left alone. An empty directory carries no user data, so
    removing it is always a safe restore.
    """
    host_roots = {root.resolve() for root in roots.host_roots.values()}
    resolved = directory.resolve()
    if not any(_within(resolved, root) for root in host_roots):
        return
    allowed = False
    for root in host_roots:
        if _within(resolved, root):
            parts = resolved.relative_to(root).parts
            if parts == ("agents",) or parts == ("skills",) or (
                    len(parts) == 2 and parts[0] == "skills" and parts[1].startswith("fstar-")):
                allowed = True
                break
    if not allowed:
        return
    try:
        if not any(directory.iterdir()):
            directory.rmdir()
    except OSError:
        pass  # a prune failure never fails the uninstall


# Settings document read/append/remove moved to integrations.base
# (read_settings / append_hook / remove_owned_hooks); imported above under
# their historical installer names (_read_settings / _append_hook /
# _remove_owned_hooks).

def _commit_manifest(roots: Roots, plan: dict, applied: dict, operation_id: str, version: str) -> None:
    manifest = _load_manifest_safe(roots.user_root)[0] or {
        "schema": MANIFEST_SCHEMA,
        "install_id": "ins-%s" % uuid.uuid4().hex[:10],
        "files": [],
        "settings_entries": [],
    }
    files = {record["source"]: record for record in manifest.get("files", [])}
    for entry in plan.get("files", []):
        if entry["action"] not in ("write", "overwrite"):
            continue
        files[entry["source"]] = {
            "source": entry["source"],
            "destination": entry["destination"],
            "installed_hash": entry["expected_hash"],
            "version": version,
            "operation_id": operation_id,
        }
    for kept in applied.get("kept", []):
        for record in files.values():
            if record.get("destination") == kept.get("path"):
                record.setdefault("preserved", []).append(kept["action"])
    manifest["files"] = sorted(files.values(), key=lambda record: record["source"])
    settings = {record["key"]: record for record in manifest.get("settings_entries", [])}
    for entry in plan.get("settings_entries", []):
        # Root-scoped identity: the same host/event hook at another host root
        # is a different installation target and must keep its own record.
        key = "%s:%s:%s" % (entry["host"], entry["settings_path"], entry["event"])
        if entry["action"] == "append":
            settings[key] = {
                "key": key,
                "host": entry["host"],
                "event": entry["event"],
                "semantic": entry["semantic"],
                "settings_path": entry["settings_path"],
                "canonical_hash": entry["canonical_hash"],
                "hook": entry["hook"],
                "group_matcher": entry["group"]["matcher"],
                "version": version,
                "operation_id": operation_id,
                "ownership": "owned",
                # Whether the settings file itself was created by this
                # install (no digest at plan time). Uninstall uses it to
                # remove the file instead of leaving an empty document.
                "settings_file_created": not entry.get("settings_digest"),
            }
        elif entry["action"] == "reuse_external":
            settings.setdefault(key, {
                "key": key,
                "host": entry["host"],
                "event": entry["event"],
                "semantic": entry["semantic"],
                "settings_path": entry["settings_path"],
                "canonical_hash": entry["canonical_hash"],
                "hook": entry["hook"],
                "group_matcher": entry["group"]["matcher"],
                "version": version,
                "ownership": "externally_owned",
            })
        elif entry["action"] == "remove_owned":
            settings.pop(key, None)
    manifest["settings_entries"] = sorted(settings.values(), key=lambda record: record["key"])
    host_files = {record["destination"]: record for record in manifest.get("host_file_entries", [])}
    for entry in plan.get("host_files", []):
        if entry.get("stale"):
            # A retired record whose file was removed (or was already gone)
            # leaves the manifest; a user-modified one stays recorded so
            # doctor keeps reporting it instead of forgetting the file.
            if entry["action"] in ("remove_owned", "remove_missing"):
                host_files.pop(entry["destination"], None)
            continue
        if entry["action"] in ("write", "overwrite", "upgrade_external", "replace_owned_link"):
            # An overwritten, upgraded, or link-replaced file now carries the
            # incoming content, so the recorded baseline must move with it;
            # keeping the old hash would report the refreshed file as
            # user-modified forever. An upgraded external reuse becomes owned:
            # this installation is the one that wrote the new bytes.
            host_files[entry["destination"]] = {
                "host": entry["host"],
                "kind": entry["kind"],
                "source": entry["source"],
                "destination": entry["destination"],
                "installed_hash": entry["expected_hash"],
                "version": version,
                "operation_id": operation_id,
                "ownership": "owned",
            }
        elif entry["action"] == "remove_owned_link":
            # The link left the manifest (uninstall): the record must not
            # keep pointing at a path this installation no longer manages.
            host_files.pop(entry["destination"], None)
        elif entry["action"] in ("reuse_external", "reuse_owned"):
            existing = host_files.get(entry["destination"])
            if existing is None:
                host_files[entry["destination"]] = {
                    "host": entry["host"],
                    "kind": entry["kind"],
                    "source": entry["source"],
                    "destination": entry["destination"],
                    "installed_hash": entry["expected_hash"],
                    "version": version,
                    "ownership": "externally_owned",
                }
            elif existing.get("ownership") == "owned" and existing.get("installed_hash") != entry["expected_hash"]:
                # The file on disk now carries the bundle content, so the
                # recorded baseline must follow it; otherwise doctor keeps
                # reporting a file the installer itself refreshed.
                existing["installed_hash"] = entry["expected_hash"]
        elif entry["action"] in ("remove_owned", "remove_missing", "remove_owned_link"):
            # The file (or managed link) left the manifest (uninstall, or a
            # resource that left the bundle). The record must not keep
            # pointing at a path this installation no longer owns.
            host_files.pop(entry["destination"], None)
    manifest["host_file_entries"] = sorted(host_files.values(), key=lambda record: record["destination"])
    manifest["version"] = version
    # P-004: every fresh install/update records the layout it installed
    # with, so doctor and update can detect a stale layout later.
    manifest["layout_version"] = PACKAGE_LAYOUT_VERSION
    manifest["transaction"] = {"operation_id": operation_id, "state": "committed",
                                "at": utc_now(), "operation": plan["operation"]}
    _atomic_write_json(roots.user_root / ".install-manifest.json", manifest)
    # The install baseline is a projection of the same transaction; it is
    # never rebuilt from current user content.
    baseline = {record["source"]: record["installed_hash"] for record in manifest["files"]}
    _atomic_write_json(roots.user_root / ".asset-hashes.json", {
        "schema": "fstar.asset-hashes.v1",
        "version": version,
        "operation_id": operation_id,
        "hashes": baseline,
    })
    _atomic_write_bytes(roots.user_root / "version", ("%s\n" % version).encode("utf-8"))
    # The cheap layout probe is kept current by every install/update too.
    _atomic_write_bytes(roots.user_root / "layout-version",
                        ("%s\n" % PACKAGE_LAYOUT_VERSION).encode("utf-8"))
    _write_cache_manifest(roots, plan, version)


def _write_cache_manifest(roots: Roots, plan: dict, version: str) -> None:
    """Record the immutable cache baseline for the installed version.

    The cache is version-scoped: the same version id must always carry the
    same content, so a later install of different content under the same
    version is refused instead of polluting the history.

    Each entry records whether the installer actually wrote the file. A file
    the installer did not write (a conflict the user must resolve) stays
    visible as an incomplete version instead of being silently presented as
    the pinned content.
    """
    cache_root = roots.user_root / "resources" / version
    files = []
    for entry in plan.get("files", []):
        action = entry["action"]
        # Content that already matches the version is present even when the
        # installer did not write it; modified or conflicting content is not.
        present = action in ("write", "overwrite", "noop") or (
            action == "keep" and entry.get("current_hash") == entry.get("expected_hash"))
        files.append({
            "source": entry["relative"],
            "sha256": entry["expected_hash"],
            "installed": present,
        })
    files.sort(key=lambda record: record["source"])
    payload = {
        "schema": BUNDLE_SCHEMA,
        "resource_version": version,
        "files": files,
        "layout_version": PACKAGE_LAYOUT_VERSION,
    }
    _atomic_write_json(cache_root / "manifest.json", payload)


def _commit_uninstall_manifest(roots: Roots, applied: dict, operation_id: str,
                               plan: Optional[dict] = None) -> None:
    manifest = _load_manifest_safe(roots.user_root)[0]
    if not manifest:
        return
    removed = {item["path"] for item in applied.get("removed", [])}
    files = [record for record in manifest.get("files", []) if record.get("destination") not in removed]
    # A settings entry stays recorded when it was not actually removed (for
    # example because the user edited it); only truly removed entries drop out.
    removed_keys = {"%s:%s" % (item.get("path"), item.get("event"))
                    for item in applied.get("settings", []) if item.get("removed")}
    settings = [record for record in manifest.get("settings_entries", [])
                if "%s:%s" % (record.get("settings_path"), record.get("event")) not in removed_keys]
    removed_host_files = {item["path"] for item in applied.get("removed", [])
                          if item.get("host")}
    # A stale record is dropped even when the file was already missing:
    # remove_missing never writes anything, so it never lands in
    # applied["removed"], but the record is just as retired.
    stale_dropped = {entry["destination"] for entry in (plan or {}).get("host_files", [])
                     if entry.get("stale") and entry["action"] in ("remove_owned", "remove_missing")}
    host_file_entries = [record for record in manifest.get("host_file_entries", [])
                         if record.get("destination") not in removed_host_files
                         and record.get("destination") not in stale_dropped]
    manifest["files"] = files
    manifest["settings_entries"] = settings
    manifest["host_file_entries"] = host_file_entries
    manifest["transaction"] = {"operation_id": operation_id, "state": "committed",
                                "at": utc_now(), "operation": "uninstall"}
    _atomic_write_json(roots.user_root / ".install-manifest.json", manifest)
    _atomic_write_json(roots.user_root / ".asset-hashes.json", {
        "schema": "fstar.asset-hashes.v1",
        "version": manifest.get("version"),
        "operation_id": operation_id,
        "hashes": {record["source"]: record["installed_hash"] for record in files},
    })
    # Retain cache directories and their baselines: other projects may pin
    # old versions, and directory names alone do not establish ownership.


def _write_entry_index(roots: Roots, plan: dict, applied: dict, operation_id: str) -> None:
    index = _load_entry_index(roots.user_root)
    entries = {entry["id"]: entry for entry in index.get("entries", [])}
    removed_settings = {"%s:%s" % (item["path"], item["event"])
                        for item in applied.get("settings", []) if item.get("removed")}
    for entry in plan.get("settings_entries", []):
        identifier = "%s:%s" % (entry["host"], entry["event"])
        if plan["operation"] == "uninstall":
            # Only a registration the installer actually removed leaves the
            # index; a kept (modified or externally-owned) one stays visible.
            if "%s:%s" % (entry["settings_path"], entry["event"]) in removed_settings:
                entries.pop(identifier, None)
            continue
        ownership = "owned" if entry["action"] == "append" or entry.get("owned") else "externally_owned"
        entries[identifier] = {
            "id": identifier,
            "host": entry["host"],
            "kind": "hook",
            "semantic": entry["semantic"],
            "event": entry["event"],
            "source": "package",
            "invocation": entry["hook"]["command"],
            "matcher": entry["group"]["matcher"],
            "hook": entry["hook"],
            "installed_path": entry["settings_path"],
            "ownership": ownership,
            "status": "active",
            "version": plan["version"],
            "operation_id": operation_id,
        }
    removed_host_files = {item["path"] for item in applied.get("removed", []) if item.get("host")}
    # Update also retires stale entries: a removed (or already-missing) stale
    # host file leaves the index on the update path, not only on uninstall.
    retired_host_files = {entry["destination"] for entry in plan.get("host_files", [])
                          if entry.get("stale") and entry["action"] in ("remove_owned", "remove_missing")}
    for entry in plan.get("host_files", []):
        identifier = "host-file:%s" % entry["destination"]
        if plan["operation"] == "uninstall":
            if entry["destination"] in removed_host_files or entry["destination"] in retired_host_files:
                entries.pop(identifier, None)
            continue
        if entry.get("stale"):
            # A removed stale file leaves the index; a kept user-modified one
            # stays visible so the report keeps telling the truth.
            if entry["destination"] in retired_host_files:
                entries.pop(identifier, None)
            continue
        if entry["action"] not in ("write", "overwrite", "upgrade_external", "replace_owned_link",
                                   "reuse_owned", "reuse_external"):
            continue
        # The refresh path (overwrite/upgrade_external) previously skipped the
        # index, leaving the old operation_id, version, and ownership in place
        # after the bytes were replaced; the index now follows the write.
        entries[identifier] = {
            "id": identifier,
            "host": entry["host"],
            "kind": "skill" if entry["kind"] == "skill" else "agent",
            "source": "package",
            "installed_path": entry["destination"],
            "ownership": "owned" if entry["action"] in ("write", "overwrite", "upgrade_external",
                                                        "replace_owned_link", "reuse_owned") else "externally_owned",
            "status": "active",
            "version": plan["version"],
            "operation_id": operation_id,
        }
    index = {"schema": ENTRY_INDEX_SCHEMA,
             "entries": sorted(entries.values(), key=lambda item: item["id"])}
    _atomic_write_json(roots.user_root / "entry-index.json", index)


def _load_entry_index(user_root: Path) -> dict:
    path = user_root / "entry-index.json"
    try:
        index = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"schema": ENTRY_INDEX_SCHEMA, "entries": []}
    return index if isinstance(index, dict) else {"schema": ENTRY_INDEX_SCHEMA, "entries": []}


def entry_index_report(user_root: Optional[Path]) -> dict:
    """Read the entry index and verify each entry against the actual disk.

    Design §6: help must read this index and then check the real files; an
    entry whose installed file is gone is reported ``missing`` — it is never
    claimed as installed. Read-only; a missing or unreadable index is an
    explicit empty report, not an error and never a fabricated listing.
    """
    user_root = Path(user_root) if user_root is not None else None
    index = _load_entry_index(user_root) if user_root is not None \
        else {"schema": ENTRY_INDEX_SCHEMA, "entries": []}
    entries = []
    for record in index.get("entries", []):
        if not isinstance(record, dict):
            continue
        entry = dict(record)
        installed_path = record.get("installed_path")
        present = isinstance(installed_path, str) and bool(installed_path) \
            and Path(installed_path).is_file()
        if present and record.get("kind") == "hook":
            # A settings file can remain after a user removes one hook. Verify
            # the indexed event and command, not merely the containing file.
            try:
                document = _read_settings(Path(installed_path))
                groups = document.get("hooks", {}).get(record.get("event"), [])
                expected_hook = record.get("hook")
                has_full_shape = isinstance(expected_hook, dict) and "matcher" in record
                present = (isinstance(record.get("invocation"), str)
                           and bool(record["invocation"]) and isinstance(groups, list) and any(
                    isinstance(group, dict) and isinstance(group.get("hooks"), list)
                    and (not has_full_shape or group.get("matcher") == record["matcher"])
                    and any(isinstance(hook, dict) and hook.get("type") == "command"
                            and hook.get("command") == record.get("invocation")
                            and (not has_full_shape or _canonical(hook) == _canonical(expected_hook))
                            for hook in group["hooks"])
                    for group in groups))
                if present and not has_full_shape:
                    entry["note"] = "Legacy index: matcher and hook options were not recorded and cannot be verified."
            except (DomainError, AttributeError, TypeError):
                present = False
        entry["status"] = "active" if present else "missing"
        if not present:
            entry["note"] = "Indexed entry could not be verified in its installed file."
        entries.append(entry)
    return {
        "schema": ENTRY_INDEX_SCHEMA,
        "index_present": bool(user_root is not None and (user_root / "entry-index.json").is_file()),
        "entries": sorted(entries, key=lambda item: item.get("id", "")),
        "active": sorted(item["id"] for item in entries if item["status"] == "active"),
        "missing": sorted(item["id"] for item in entries if item["status"] == "missing"),
    }


def _load_manifest_safe(user_root: Path):
    """Load the manifest, reporting corruption instead of guessing.

    A corrupt manifest is never deleted or partially trusted: ownership is
    treated as unknown, so a repeat install can only add missing or
    identical content and never overwrites or removes user files.
    """
    try:
        return _load_manifest(user_root), None
    except DomainError as exc:
        return None, {"code": exc.code, "message": exc.message, "details": exc.details}


def _load_manifest(user_root: Path) -> Optional[dict]:
    path = user_root / ".install-manifest.json"
    if not path.exists():
        return None
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise DomainError("installer_manifest_corrupt", "Install manifest exists but is not readable JSON",
                          {"path": str(path)})
    if not isinstance(manifest, dict) or manifest.get("schema") != MANIFEST_SCHEMA:
        raise DomainError("installer_manifest_corrupt", "Install manifest is not fstar.install.v1",
                          {"path": str(path)})
    if (not isinstance(manifest.get("files"), list)
            or not isinstance(manifest.get("settings_entries"), list)
            or any(not isinstance(item, dict) for item in manifest["files"] + manifest["settings_entries"])
            or any(not all(key in item for key in ("source", "destination", "installed_hash")) for item in manifest["files"])
            or any(not all(key in item for key in ("key", "host", "event", "ownership")) for item in manifest["settings_entries"])):
        raise DomainError("installer_manifest_corrupt", "Malformed ownership records", {"path": str(path)})
    # Older manifests keyed settings records by host:event, which collapsed
    # same-host records from different host roots. The records themselves
    # always carried settings_path, so re-keying is lossless; nothing is
    # invented for records the old writer already overwrote.
    for record in manifest["settings_entries"]:
        settings_path = record.get("settings_path")
        if isinstance(settings_path, str) and settings_path:
            record["key"] = "%s:%s:%s" % (record["host"], settings_path, record["event"])
    return manifest


# ---------------------------------------------------------------------------
# PI-I7 migration


MIGRATIONS: Dict[Tuple[int, int], object] = {}


def _data_root(target_root: Path) -> Path:
    """The data root of a migration target.

    For a project this is the resolved project data root: ``<repo>/.fstar``
    for project-shared/project-local, and the pointer target for
    user-directory. A user root keeps its own ``.fstar`` subdirectory.
    """
    from ..core.store import POINTER_FILE, _read_pointer, _safe_pointer_data_root
    pointer = target_root / POINTER_FILE
    if pointer.is_file() and not pointer.is_symlink():
        record = _read_pointer(pointer)
        return _safe_pointer_data_root(target_root, record)
    return target_root / ".fstar"


def _backup_base(target_root: Path, data_root: Path) -> Path:
    """Where migration backups live for this target.

    Backups stay next to the data root they protect, so a user-directory
    project never writes backup directories into the repository.
    """
    if data_root.parent == target_root:
        return target_root
    return data_root.parent


def _snapshot(root: Path) -> Dict[str, str]:
    """Hash every regular file under root, keyed by relative path."""
    snapshot: Dict[str, str] = {}
    if not root.exists():
        return snapshot
    for path in sorted(root.rglob("*")):
        if path.is_file() and not path.is_symlink():
            snapshot[str(path.relative_to(root))] = _sha256(path)
    return snapshot


def migrate(*, target_root: Path, from_schema: Optional[int] = None, to_schema: int,
            transform=None, dry_run: bool = False, operation_id: Optional[str] = None) -> dict:
    """Explicit, reversible schema migration for one data root.

    Only implemented chains run. A same-schema request is an explicit no-op.
    The production registry is empty: schema 1 is current, so the only
    supported production request is 1->1 (no-op); synthetic test transforms
    are injected explicitly and are never advertised as production schema 2.

    The pre-migration bytes of the data root are snapshotted, so a failed or
    rolled-back migration restores the original content. Rollback refuses to
    overwrite content that changed after the migration completed.
    """
    marker_path = _data_root(target_root) / ".schema-version"
    if from_schema is None and marker_path.exists():
        current = marker_path.read_text(encoding="utf-8").strip()
        try:
            from_schema = int(current)
        except ValueError:
            raise DomainError("migration_unsupported", "Schema marker is not an integer",
                              {"path": str(marker_path), "value": current})
    if from_schema == to_schema:
        return {"operation": "migrate", "from_schema": from_schema, "to_schema": to_schema,
                "result": "no-op", "changed": []}
    key = (from_schema, to_schema)
    if key not in MIGRATIONS and transform is None:
        raise DomainError("migration_unsupported", "No implemented migration chain for this schema pair",
                          {"from": from_schema, "to": to_schema})
    operation = operation_id or "mig-%s" % uuid.uuid4().hex[:10]
    backup_root = _backup_base(target_root, _data_root(target_root)) / "install-backups" / operation
    if dry_run:
        return {"operation": "migrate", "from_schema": from_schema, "to_schema": to_schema,
                "result": "dry-run", "operation_id": operation, "backup_root": str(backup_root)}
    from ..core.store import ensure_writable_layout
    ensure_writable_layout(target_root)
    data_root = _data_root(target_root)
    backup_root.mkdir(parents=True, exist_ok=True)
    snapshot_root = backup_root / "snapshot"
    snapshot = _snapshot(data_root)
    for relative in snapshot:
        source = data_root / relative
        target = snapshot_root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(str(source), str(target))
    changed = []
    try:
        if transform is not None:
            changed = transform(target_root, backup_root)
        marker_path.parent.mkdir(parents=True, exist_ok=True)
        _atomic_write_bytes(marker_path, ("%d\n" % to_schema).encode("utf-8"))
    except BaseException:
        for relative in snapshot:
            target = data_root / relative
            _atomic_write_bytes(target, (snapshot_root / relative).read_bytes())
        if from_schema is not None:
            _atomic_write_bytes(marker_path, ("%d\n" % from_schema).encode("utf-8"))
        raise
    post = _snapshot(data_root)
    _atomic_write_json(backup_root / "post.json", {"post": post, "snapshot": snapshot})
    return {"operation": "migrate", "from_schema": from_schema, "to_schema": to_schema,
            "result": "migrated", "operation_id": operation, "changed": changed,
            "backup_root": str(backup_root)}


def rollback_migration(*, target_root: Path, transaction_id: str, restore=None) -> dict:
    """Restore the original bytes recorded for one migration transaction.

    Content that changed after the migration completed is kept and reported
    as a conflict: a rollback must not destroy later user edits.
    """
    if not re.fullmatch(r"mig-[0-9a-f]{10}", transaction_id):
        raise DomainError("migration_unknown_transaction", "Invalid migration transaction id")
    backup_base = _backup_base(target_root, _data_root(target_root))
    backup_root = backup_base / "install-backups" / transaction_id
    _reject_symlink_ancestors(backup_root, backup_base)
    if not backup_root.exists():
        raise DomainError("migration_unknown_transaction", "No backup directory for this transaction id",
                          {"transaction_id": transaction_id})
    from ..core.store import ensure_writable_layout
    ensure_writable_layout(target_root)
    if restore is not None:
        restored = restore(backup_root)
        return {"operation": "rollback", "transaction_id": transaction_id, "restored": restored,
                "conflicts": []}
    data_root = _data_root(target_root)
    snapshot_root = backup_root / "snapshot"
    post = {}
    try:
        post = json.loads((backup_root / "post.json").read_text(encoding="utf-8")).get("post", {})
    except (OSError, ValueError):
        post = {}
    restored = []
    conflicts = []
    for path in sorted(snapshot_root.rglob("*")):
        if not path.is_file():
            continue
        relative = str(path.relative_to(snapshot_root))
        target = data_root / relative
        expected_after = post.get(relative)
        if expected_after is not None and target.exists():
            try:
                if _sha256(target) != expected_after:
                    conflicts.append({"path": str(target),
                                      "reason": "content changed after the migration; kept"})
                    continue
            except OSError:
                pass
        _atomic_write_bytes(target, path.read_bytes())
        restored.append(str(target))
    return {"operation": "rollback", "transaction_id": transaction_id, "restored": restored,
            "conflicts": conflicts}


# ---------------------------------------------------------------------------
# PI-I8 doctor / version


def _doctor_host_files(resolved: Roots) -> List[dict]:
    """Diagnostics for recorded host-side skill/agent files.

    Only recorded (installed) entries are checked; a host root the installer
    never wrote to produces no diagnostics, matching the never-guess rule.
    """
    manifest, _ = _load_manifest_safe(resolved.user_root)
    if not manifest:
        return []
    diagnostics = []
    for record in manifest.get("host_file_entries", []):
        host = record.get("host")
        destination = Path(record.get("destination", ""))
        # Only entries whose recorded destination sits inside the currently
        # configured host root are checked; an entry recorded against a
        # different root is left to the entry index, not guessed here.
        if host not in resolved.host_roots or not _within(destination, resolved.host_roots[host]):
            continue
        if destination.is_symlink() or not destination.is_file():
            diagnostics.append({"code": "HOST_FILE_MISSING",
                                "path": str(destination), "line": 1,
                                "message": "Installed host file is missing on disk",
                                "details": {"host": host, "kind": record.get("kind")}})
        elif _sha256(destination) != record.get("installed_hash"):
            diagnostics.append({"code": "HOST_FILE_MODIFIED",
                                "path": str(destination), "line": 1,
                                "message": "Installed host file differs from the recorded content",
                                "details": {"host": host, "kind": record.get("kind")}})
    return diagnostics


def _doctor_layout(resolved: Roots) -> List[dict]:
    """P-004 (design §4.3): layout consistency checks, read-only.

    a) the fast probe ``<user_root>/layout-version`` against the code's
       ``PACKAGE_LAYOUT_VERSION`` (missing probe = a pre-layout install);
    b) the recorded layout on the install manifest;
    c) the project ``config.yaml`` ``layout_version`` must not be higher
       than what is installed (a newer-project-on-older-install state).
    Each finding carries the exact repair command.
    """
    from . import layout as layout_module

    diagnostics = []
    installed = layout_module.detected_layout_version(resolved.user_root)
    probe = resolved.user_root / layout_module.LAYOUT_VERSION_FILENAME
    manifest, _problem = _load_manifest_safe(resolved.user_root)
    if manifest is None:
        # No install record: this user root has never seen the installer
        # (an init-only project root), so there is no layout to check. An
        # install stamps the markers; update migrates an old one.
        return diagnostics
    if installed is None:
        diagnostics.append({
            "code": "LAYOUT_VERSION_MISSING", "path": str(probe), "line": 1,
            "message": "No package layout version recorded (pre-layout install)",
            "details": {"target_layout_version": PACKAGE_LAYOUT_VERSION},
            "repair": "run `fstar update` (migrates the layout automatically) or "
                      "`fstar resource-migrate --layout`"})
    elif installed < PACKAGE_LAYOUT_VERSION:
        diagnostics.append({
            "code": "LAYOUT_VERSION_OUTDATED", "path": str(probe), "line": 1,
            "message": "Installed package layout %d is behind the code's layout %d"
                       % (installed, PACKAGE_LAYOUT_VERSION),
            "details": {"installed_layout_version": installed,
                        "target_layout_version": PACKAGE_LAYOUT_VERSION},
            "repair": "run `fstar update` (migrates the layout automatically) or "
                      "`fstar resource-migrate --layout`"})
    manifest_layout = None
    try:
        manifest_layout = int(manifest.get("layout_version"))
    except (TypeError, ValueError):
        pass
    if manifest_layout is None:
        diagnostics.append({
            "code": "LAYOUT_VERSION_MISSING", "path": str(resolved.user_root / ".install-manifest.json"),
            "line": 1,
            "message": "Install manifest carries no layout_version",
            "details": {"target_layout_version": PACKAGE_LAYOUT_VERSION},
            "repair": "run `fstar update` or `fstar resource-migrate --layout`"})
    elif manifest_layout is not None and installed is not None and manifest_layout != installed:
        diagnostics.append({
            "code": "LAYOUT_VERSION_MISMATCH", "path": str(resolved.user_root / ".install-manifest.json"),
            "line": 1,
            "message": "Install manifest layout %d disagrees with the recorded layout %d"
                       % (manifest_layout, installed),
            "details": {"manifest_layout_version": manifest_layout,
                        "recorded_layout_version": installed},
            "repair": "run `fstar resource-migrate --layout` to re-stamp both"})
    if resolved.project_root is not None:
        project_layout = layout_module.project_layout_version(resolved.project_root)
        if project_layout is not None and installed is not None and project_layout > installed:
            diagnostics.append({
                "code": "LAYOUT_VERSION_AHEAD",
                "path": str(resolved.project_root / ".fstar" / "config.yaml"), "line": 1,
                "message": "Project config layout_version %d is ahead of the installed layout %d"
                           % (project_layout, installed),
                "details": {"project_layout_version": project_layout,
                            "installed_layout_version": installed},
                "repair": "run `fstar update` in the project"})
    return diagnostics


def _capability_report(resolved: Roots) -> dict:
    """The host capability matrix as doctor reports it.

    Pure data plus the resolved location per host. An unverified cell is
    reported with the "how to verify" hint the matrix carries; it is never
    phrased as a guarantee.
    """
    hosts = {}
    unverified = []
    for host, cells in HOST_CAPABILITIES.items():
        root = resolved.host_roots.get(host)
        entries = {}
        for capability, cell in cells.items():
            entry = dict(cell)
            if root is not None:
                if capability == "hooks" and cell.get("settings_file"):
                    entry["resolved_location"] = str(root / cell["settings_file"])
                elif capability == "skills":
                    entry["resolved_location"] = str(root / "skills")
                elif capability == "agents":
                    entry["resolved_location"] = str(root / "agents")
            entries[capability] = entry
            if cell.get("status") == "unverified":
                unverified.append({"host": host, "capability": capability,
                                   "how_to_verify": cell.get("how_to_verify",
                                                             "observe the host's own configuration and keep the evidence")})
        hosts[host] = entries
    return {
        "hosts": hosts,
        "unverified": unverified,
        "note": "verified means the shape was observed on the host; it never means the "
                "host guarantees a live invocation of the registered entry",
    }


def _doctor_magpie_ownership(resolved: Roots, status=None) -> List[dict]:
    """Informational diagnostic when the Magpie library share is unreachable.

    Native entry points are always installed (R-003 rework, 2026-11-20), so a
    missing Magpie never takes a skill away: only the additional library
    distribution is unreachable. The diagnostic says exactly that; it never
    implies the workflow lost a skill and never asks for a fallback.
    """
    from ..plugins.registry.magpie import integration as magpie_module

    record = magpie_module.load_record(resolved.user_root)
    handed_over = []
    for name, entry in (record.get("skills") or {}).items():
        state, _ = magpie_module._library_state(entry or {})
        if state == "handed_over":
            handed_over.append(name)
    handed_over.sort()
    if not handed_over:
        return []
    if status is None:
        try:
            binary = magpie_module.default_discovery()
        except Exception:
            binary = None
        status = (magpie_module.probe(binary=binary) if binary
                  else magpie_module.MagpieStatus(False, None, None, "magpie binary not found"))
    if status.available:
        return []
    return [{"code": "MAGPIE_LIBRARY_UNREACHABLE",
             "path": str(resolved.user_root / "magpie-integration.json"),
             "line": 1,
             "message": ("%d skill(s) were handed over to the Magpie library but Magpie is "
                         "not available; only the extra library share is affected - the "
                         "native skill entries are installed and unaffected"
                         % len(handed_over)),
             "severity": "info",
             "details": {"skills": handed_over, "reason": status.reason}}]


def _doctor_resource_extra_hints(resolved: Roots, diagnostics: List[dict]) -> None:
    """A-004: link a RESOURCE_EXTRA skill to the Magpie hand-over ledger.

    A skill that is absent from the current inventory but still recorded as
    handed over in the ledger is reported by install or update and retained
    when library content cannot be verified. The hint is added
    in place; every unrelated diagnostic keeps its exact bytes. The agent
    count is not available cheaply (it would need a Magpie query), so it is
    omitted rather than guessed.
    """
    from ..plugins.registry.magpie import integration as magpie_module

    resource_extra = [item for item in diagnostics if item.get("code") == "RESOURCE_EXTRA"]
    if not resource_extra:
        return
    record = magpie_module.load_record(resolved.user_root)
    handed_over = set()
    for name, entry in (record.get("skills") or {}).items():
        state, _ = magpie_module._library_state(entry or {})
        if state == "handed_over":
            handed_over.add(name)
    if not handed_over:
        return
    for item in resource_extra:
        path = str(item.get("path") or "")
        if not path.endswith("SKILL.md"):
            continue
        name = Path(path).parent.name
        if name not in handed_over:
            continue
        item["message"] = (item["message"] + "; the skill is still handed over to the "
                            "Magpie library - `fstar install` or `fstar update` reports it; "
                            "it is retained when library content cannot be verified")
        details = dict(item.get("details") or {})
        details["magpie_handed_over"] = True
        details["prune_hint"] = "fstar install / fstar update reports the stale library entry"
        item["details"] = details


def doctor(*, roots: Roots, host_observations: Optional[Mapping] = None,
           magpie_status=None) -> dict:
    """Read-only structural health report (PI-06)."""
    resolved = roots.resolved()
    from . import layout as layout_module
    installed_layout_version = layout_module.detected_layout_version(resolved.user_root)
    selection = resolve_resources(project_root=resolved.project_root, user_root=resolved.user_root,
                                  bundle_root=resolved.bundle_root, strict=False)
    # Version 10 predates the learning role. A project pinned to that
    # immutable cache must be checked against its own inventory.
    roles = tuple(role for role in ROLES if role != "learn") if selection.version == "10" else ROLES
    diagnostics = validate_resources(selection.root, roles=roles)
    counts = _resource_counts(selection.root)
    entry_index = _load_entry_index(resolved.user_root)
    entries_report = entry_index_report(resolved.user_root)
    missing_entries = [{"code": "entry_index_stale",
                        "path": "", "line": 1,
                        "message": "Indexed entry has no file on disk; it is not installed",
                        "details": {"entry_id": identifier}} for identifier in entries_report["missing"]]
    _, manifest_problem = _load_manifest_safe(resolved.user_root)
    pending = pending_transactions(resolved.user_root)
    pending_diagnostics = [{"code": "installer_transaction_pending",
                            "path": str(resolved.user_root / "install-backups" / operation_id),
                            "line": 1,
                            "message": "An installer transaction did not finish; the next install/update recovers it",
                            "details": {"operation_id": operation_id}} for operation_id in pending]
    # A resource migration writes its own journal (the installer's recovery
    # pass only replays its own transactions inside the roots it resolves),
    # so an interrupted migration is reported here instead of staying silent.
    migration_diagnostics = [{"code": "resource_migration_pending",
                              "path": str(resolved.user_root / "install-backups" / operation_id),
                              "line": 1,
                              "message": "A resource migration did not finish; the next fstar resource-migrate restores what it removed",
                              "details": {"operation_id": operation_id}}
                             for operation_id in sorted(
                                 journal.parent.name for journal in
                                 (resolved.user_root / "install-backups").glob("mig-res-*/journal.jsonl"))]
    host_file_diagnostics = _doctor_host_files(resolved)
    layout_diagnostics = _doctor_layout(resolved)
    magpie_diagnostics = _doctor_magpie_ownership(resolved, magpie_status)
    capability_report = _capability_report(resolved)
    resource_diagnostics = [{"code": d.code, "path": d.path, "line": d.line,
                              "message": d.message} for d in diagnostics]
    # A-004: a RESOURCE_EXTRA skill that is still handed over to the Magpie
    # library gains a hint pointing at the update path that prunes it. The
    # hint is added in place; unrelated diagnostics keep their exact bytes.
    _doctor_resource_extra_hints(resolved, resource_diagnostics)
    return {
        "schema": "fstar.doctor.v1",
        "resource_version": selection.version,
        "resource_source": selection.source,
        "resource_root": str(selection.root),
        "counts": counts,
        "expected_counts": {**EXPECTED_COUNTS, "roles": len(roles)},
        "diagnostics": (resource_diagnostics
                        + [{"code": p["code"], "path": "", "line": 1, "message": p["message"],
                            "details": p.get("details")} for p in selection.problems]
                        + ([{"code": manifest_problem["code"], "path": str(resolved.user_root / ".install-manifest.json"),
                             "line": 1, "message": manifest_problem["message"],
                             "details": manifest_problem.get("details")}]
                           if manifest_problem else [])
                        + missing_entries
                        + pending_diagnostics
                        + migration_diagnostics
                        + host_file_diagnostics
                        + layout_diagnostics
                        + magpie_diagnostics),
        "layout_version": {"package": PACKAGE_LAYOUT_VERSION,
                           "installed": installed_layout_version},
        "capabilities": capability_report,
        "entries": {"total": len(entry_index.get("entries", [])),
                    "by_host": _entries_by_host(entry_index),
                    "active": entries_report["active"],
                    "missing": entries_report["missing"],
                    "items": entries_report["entries"]},
        "hooks": _hook_report(host_observations),
        "listing": _listing_report(selection.root, host_observations),
        "schema_report": _schema_report(resolved),
        "auto_commit": _auto_commit_report(resolved),
        "pending_transactions": pending,
        "pending_resource_migrations": [item["details"]["operation_id"]
                                        for item in migration_diagnostics],
        "healthy": (not diagnostics and not selection.problems and not manifest_problem
                    and not missing_entries
                    and not pending_diagnostics
                    and not migration_diagnostics
                    and not host_file_diagnostics
                    and not layout_diagnostics
                    and not [item for item in magpie_diagnostics
                             if item.get("severity") != "info"]),
        "read_only": True,
    }


def _resource_counts(root: Path) -> Dict[str, int]:
    return {
        "skills": len(list((root / "skills").glob("*/SKILL.md"))) if (root / "skills").exists() else 0,
        "roles": len(list((root / "agents").glob("fstar-*.md"))) if (root / "agents").exists() else 0,
        "templates": len(list((root / "templates").rglob("*.md"))) if (root / "templates").exists() else 0,
        "hooks": len(HOOK_SEMANTICS),
    }


def _entries_by_host(index: dict) -> Dict[str, int]:
    result: Dict[str, int] = {}
    for entry in index.get("entries", []):
        host = entry.get("host", "?")
        result[host] = result.get(host, 0) + 1
    return result


def _hook_report(host_observations: Optional[Mapping]) -> List[dict]:
    report = []
    for semantic in HOOK_SEMANTICS:
        record = {"semantic": semantic, "evidence": "unknown", "hosts": {}}
        for host in SUPPORTED_HOSTS:
            planned = [shape for shape in registration.PLANS[host]
                       if _semantic_for_shape(shape) == semantic]
            observed = None
            if host_observations and host in host_observations:
                observed = host_observations[host].get(semantic)
            if observed is None:
                record["hosts"][host] = {"status": "not_verified", "evidence": "unknown",
                                         "planned": bool(planned)}
            else:
                record["hosts"][host] = {"status": "observed", "evidence": "observed-schema",
                                         "planned": bool(planned), "detail": observed}
        report.append(record)
    return report


def _listing_report(root: Path, host_observations: Optional[Mapping]) -> dict:
    descriptions = []
    for path in sorted((root / "skills").glob("*/SKILL.md")):
        text = path.read_text(encoding="utf-8")
        description = _frontmatter_description(text)
        descriptions.append({"skill": path.parent.name, "characters": len(description or "")})
    total = sum(item["characters"] for item in descriptions)
    observed = None
    if host_observations:
        observed = host_observations.get("listing")
    return {
        "descriptions": descriptions,
        "total_description_characters": total,
        "budget": {"per_skill_max": 200, "total_max": 2400, "unit": "characters"},
        "observed": observed if observed is not None else "unknown",
        "estimated_only": observed is None,
        "note": "Character counts are not tokens; full listing overhead (names/separators) is estimation unless a real host observation is supplied.",
    }


def _frontmatter_description(text: str) -> Optional[str]:
    if not text.startswith("---"):
        return None
    lines = text.splitlines()
    for index, line in enumerate(lines[1:], 1):
        if line.strip() == "---":
            for entry in lines[1:index]:
                if entry.startswith("description:"):
                    return entry[len("description:"):].strip().strip('"')
            return None
    return None


def _schema_report(roots: Roots) -> dict:
    result = {"data_schema": {"supported": [1], "current": 1}}
    if roots.project_root:
        # The marker lives in the resolved data root, which is <repo>/.fstar for
        # project-shared/project-local and the pointer target for user-directory.
        from ..core.store import TaskStore
        try:
            store = TaskStore(roots.project_root, user_home=roots.user_root, runtime_root=roots.runtime_root)
            data_root, storage_mode = store.fstar_root, store.storage_mode
        except DomainError:
            data_root, storage_mode = roots.project_root / ".fstar", None
        marker = data_root / ".schema-version"
        result["project_marker"] = marker.read_text(encoding="utf-8").strip() if marker.exists() else None
        result["storage"] = {"mode": storage_mode, "data_root": str(data_root)}
        result["storage"]["checks"] = _storage_checks(roots, storage_mode, data_root)
    result["knowledge_schema"] = {
        "status": "pending",
        "note": "The knowledge-base public schema has not been handed over; it is not validated here.",
    }
    # Linked-worktree sharing report (P-002/D-002): present only when the
    # command ran inside a linked worktree, so every non-worktree doctor
    # output stays byte-identical. Also covers the uninitialized case, where
    # no storage block exists yet but the init guidance must still surface.
    from ..core.project import doctor_worktree_report
    worktree_report = doctor_worktree_report(roots.invoke_root, roots.project_root)
    if worktree_report is not None:
        from ..core.store import is_explicit_separate_worktree
        worktree_root = worktree_report.get("worktree_root")
        if worktree_root and is_explicit_separate_worktree(Path(worktree_root)):
            worktree_report["explicit_separate"] = True
            worktree_report["message"] = "Explicitly separate worktree identity. " + worktree_report.get("message", "")
        result.setdefault("storage", {})["worktree"] = worktree_report
    return result


def _storage_checks(roots: Roots, storage_mode, data_root: Path) -> list:
    """Health facts for the resolved storage mode.

    Every mode reports its mode and resolved data root. user-directory mode
    additionally verifies that the project folder and the registered UUID
    agree, so a renamed or foreign data root is reported instead of being
    used silently.
    """
    checks = []
    if storage_mode == "user-directory":
        from ..core.store import _read_registry, _registry_path
        try:
            record = _read_registry(_registry_path(roots.user_root))
        except DomainError as exc:
            checks.append({"check": "registry", "status": "error", "detail": exc.message})
            return checks
        folder = data_root.name
        entry = None
        for project_id, candidate in record.get("projects", {}).items():
            if isinstance(candidate, dict) and candidate.get("data_root") == str(data_root):
                entry = (project_id, candidate)
                break
        if entry is None:
            checks.append({"check": "registry_entry", "status": "missing",
                           "detail": "No registered project points at this data root"})
            return checks
        project_id, candidate = entry
        # The folder is "<uuid>-<readable name>"; the uuid must lead it.
        consistent = folder == project_id or folder.startswith(project_id + "-")
        checks.append({"check": "registry_entry", "status": "ok" if consistent else "mismatch",
                       "project_id": project_id,
                       "detail": "Registered project id and data-root folder agree"
                                 if consistent else
                                 "Data-root folder does not match the registered project id"})
        from ..core.store import _linked_worktree_main_root, _shared_worktree_layout
        bound_matches = candidate.get("path") == str(roots.project_root)
        if not bound_matches and roots.project_root is not None:
            try:
                main = _linked_worktree_main_root(roots.project_root)
                layout = _shared_worktree_layout(roots.project_root)
                bound_matches = bool(main and candidate.get("path") == str(main) and layout and layout[0] == data_root)
            except (DomainError, OSError, ValueError):
                pass
        if not bound_matches:
            checks.append({"check": "bound_path", "status": "warning",
                           "detail": "Registered path %s differs from the current project root; "
                                     "run the rebind command if the project moved"
                                     % candidate.get("path")})
    return checks


def _auto_commit_report(roots: Roots) -> dict:
    try:
        result = load_config(roots.project_root, roots.user_root)
    except (ConfigError, DomainError):
        return {"value": None, "source": "unavailable"}
    return {"value": result.values.get("auto_commit"),
            "source": result.origins.get("auto_commit", "<defaults>")}


def version_report(*, roots: Roots) -> dict:
    resolved = roots.resolved()
    bundle = load_bundle_manifest(resolved.bundle_root)
    selection = resolve_resources(project_root=resolved.project_root, user_root=resolved.user_root,
                                  bundle_root=resolved.bundle_root)
    pinned = _config_requested_version(resolved.project_root, resolved.user_root)[0]
    return {
        "schema": "fstar.version.v1",
        "cli_version": bundle.get("cli_version"),
        "resource_version": {"selected": selection.version, "source": selection.source,
                             "root": str(selection.root)},
        "data_schema": {"supported": bundle.get("supported_data_schemas"), "current": 1},
        "project_pin": pinned,
        "release_readiness": {
            # External verification results (evidence, not a release
            # decision). Verified 2026-11-01; see
            # .trellis/tasks/10-27-e2e-verify/evidence/live-host-2026-11-01.md
            "package_name_verified": True,
            "package_name": "fstar-workflow",
            "source_ref": bundle.get("source_ref"),
            "license_status": bundle.get("license_status"),
            # Verified 2026-11-20 on this machine (codex-cli 0.167.0):
            # ~/.codex/hooks.json is a real user-level layer with the same
            # PascalCase keys, and the host records trusted_hash entries for
            # it. Unattended install can write the file but cannot complete
            # the one-time interactive trust review in the Codex TUI, so the
            # entries only run after the user approved them there.
            "codex_user_level": "supported-user-level-trust-review-required",
            "codex_skills": "supported-user-level",
            "live_delivery": "claude session-context",
            "release_ready": False,
            "note": "Evidence complete (npm name available; source commit verified, upstream license pending with adaptation-only content; Codex user-level hooks and skills are written to the user level and need the one-time interactive trust review in the Codex TUI before the host runs them; claude session-context delivered live). release_ready stays false until the owner decides to publish.",
        },
    }


# ---------------------------------------------------------------------------
# CLI registration


def register_commands(subparsers) -> None:
    from ..cli import OPTIONAL_HANDLER_ATTR
    from ..core.store import STORAGE_MODES

    install = subparsers.add_parser(
        "install", help="install packaged resources and verified host entries")
    install.add_argument("--host", action="append", choices=list(SUPPORTED_HOSTS), default=[],
                         help="host to configure explicitly; repeatable, omitted writes no host settings")
    install.add_argument("--dry-run", action="store_true", help="print the plan without writing")
    install.add_argument("--conflict", choices=list(CONFLICT_POLICIES), default="keep",
                         help="treatment for installer-owned files modified by the user")
    install.add_argument("--magpie", action="store_true",
                         help="accepted for backward compatibility: the Magpie library "
                              "hand-over is additive and also happens by default when "
                              "Magpie is available")
    install.add_argument("--native-only", action="store_true",
                         help="skip the Magpie library hand-over entirely; native skills "
                              "entries are installed either way")
    install.add_argument("--user-level", action="store_true",
                         help="target ~/.claude instead of the current fstar project's .claude")
    install.add_argument("--storage", choices=list(STORAGE_MODES), default=None,
                         help="initialize the project data root in this mode if it is not "
                              "initialized yet: project-shared (default), project-local, "
                              "or user-directory")
    install.set_defaults(**{OPTIONAL_HANDLER_ATTR: _handle_install})

    update = subparsers.add_parser(
        "update", help="preview and apply resource changes for an existing install")
    update.add_argument("--dry-run", action="store_true", help="print the plan without writing")
    update.add_argument("--prune-stale", action="store_true",
                        help="also archive stale resource version directories (current + "
                             "previous kept) to install-backups/stale-resources-<date>/; "
                             "interactive confirmation, never a silent delete")
    update.add_argument("--modified", choices=list(CONFLICT_POLICIES), default="keep",
                        help="treatment for installer-owned files modified by the user")
    update.add_argument("--user-level", action="store_true",
                        help="target ~/.claude instead of the current fstar project's .claude")
    update.add_argument("--magpie", action="store_true",
                        help="accepted for backward compatibility: the Magpie library "
                             "hand-over is additive and also happens by default when "
                             "Magpie is available")
    update.add_argument("--native-only", action="store_true",
                        help="skip the Magpie library hand-over entirely; native skills "
                             "entries are installed either way")
    update.set_defaults(**{OPTIONAL_HANDLER_ATTR: _handle_update})

    uninstall = subparsers.add_parser(
        "uninstall", help="remove unmodified installer-owned entries; never removes user data")
    uninstall.add_argument("--host", action="append", choices=list(SUPPORTED_HOSTS), default=[],
                           help="restrict removal to these hosts; repeatable")
    uninstall.add_argument("--dry-run", action="store_true", help="print the plan without writing")
    uninstall.add_argument("--user-level", action="store_true",
                           help="target ~/.claude instead of the current fstar project's .claude")
    uninstall.set_defaults(**{OPTIONAL_HANDLER_ATTR: _handle_uninstall})

    doctor_parser = subparsers.add_parser(
        "doctor", help="read-only install/resource/host health report")
    doctor_parser.set_defaults(**{OPTIONAL_HANDLER_ATTR: _handle_doctor})

    migrate_parser = subparsers.add_parser(
        "migrate", help="migrate a data schema with snapshot and rollback support")
    migrate_parser.add_argument("--project", help="project root to migrate")
    migrate_parser.add_argument("--user", action="store_true", help="migrate the user data root")
    migrate_parser.add_argument("--to-schema", type=int, required=True,
                                help="target data schema version (only 1 is supported)")
    migrate_parser.add_argument("--dry-run", action="store_true", help="print the plan without writing")
    migrate_parser.add_argument("--rollback", help="roll back a previous migration transaction id")
    migrate_parser.set_defaults(**{OPTIONAL_HANDLER_ATTR: _handle_migrate})

    version_parser = subparsers.add_parser(
        "version", help="report CLI, resource, and data schema versions plus release readiness")
    version_parser.set_defaults(**{OPTIONAL_HANDLER_ATTR: _handle_version})

    for parser in (install, update, uninstall, doctor_parser, migrate_parser, version_parser):
        parser.add_argument("--host-root", action="append", default=[], metavar="HOST=PATH",
                            help="explicit host root override; default is the current fstar "
                                 "project's .claude, or ~/.claude with --user-level; repeatable")


def _roots(args):
    return roots_from_args(args)


def _explicit_roots(args) -> bool:
    """Whether the user selected the host root explicitly.

    An explicit --user-level or --host-root HOST=PATH is the user's own
    decision about the target; update/uninstall must act on it instead of
    refusing because the manifest records another root.
    """
    return bool(getattr(args, "user_level", False) or getattr(args, "host_root", None))


def _named_hosts(args) -> List[str]:
    """The hosts the user named explicitly (--host-root, --user-level)."""
    names = []
    for pair in getattr(args, "host_root", None) or []:
        name = pair.partition("=")[0]
        if name and name not in names:
            names.append(name)
    if getattr(args, "user_level", False) and "claude" not in names:
        names.append("claude")
    return names


def _resolve_skills_routing(args, roots: Roots, *, dry_run: bool) -> dict:
    """Additively distribute the skills to Magpie's library (R-003 rework).

    Native copies are the installer's own business and are always planned; a
    preview (dry run) never stages, hands over, or writes the record.
    """
    from ..plugins.capability_adapters import MagpieDistributionAdapter
    from ..plugins.registry.magpie.integration import default_agents_source, route_skills

    skills_root = bundled_resources_view() / "skills"
    # S-5: the existing Magpie hand-over IS the distribution capability's
    # implementation, reached through the shared adapter interface. The
    # adapter's probe is the same read-only ``--version`` check route_skills
    # already performs; the route callable keeps route_skills's signature and
    # behavior unchanged (native_only is decided by the caller since it is an
    # avowed no-probe path).
    adapter = MagpieDistributionAdapter(route=route_skills)
    if getattr(args, "native_only", False):
        # native_only must not consult Magpie at all: no probe, no handshake.
        return route_skills(skills_root=skills_root,
                            agents_source=default_agents_source(),
                            user_root=roots.user_root,
                            dry_run=dry_run,
                            native_only=True)
    return adapter.route(
        skills_root=skills_root,
        agents_source=default_agents_source(),
        user_root=roots.user_root,
        dry_run=dry_run,
        native_only=False)


def _share_instructions(args, roots: Roots, routing: Mapping) -> Optional[dict]:
    """Publish the fstar workflow entry into Magpie's library instructions.

    Skipped (and reported) when Magpie is not available, when the user asked
    for a native-only install, or when the capability cannot be used. A
    conflict with the user's own instructions keeps their content.
    """
    from ..plugins.registry.magpie.integration import share_instructions

    if getattr(args, "native_only", False):
        return {"action": "skipped", "reason": "native-only install: Magpie was not consulted"}
    magpie_info = routing.get("magpie") or {}
    if not magpie_info.get("available") or not magpie_info.get("binary"):
        return None
    try:
        return share_instructions(binary=magpie_info["binary"], user_root=roots.user_root)
    except Exception as exc:  # a broken Magpie never fails the install
        return {"action": "unavailable", "reason": "magpie instructions failed: %s" % exc}


def _routing_report(routing: Mapping, instructions: Optional[dict]) -> dict:
    """The Magpie library-distribution section of an install or update result.

    Every per-skill entry describes ONLY the library distribution; native
    copies are always installed and reported by the installer's own plan.
    """
    report = {
        "status": routing.get("status"),
        "magpie": dict(routing.get("magpie") or {}),
        "skills": routing.get("skills") or [],
        "library": routing.get("library") or {},
        "note": "native skills entries are always installed; these results describe "
                "only the additional Magpie library distribution",
    }
    if instructions is not None:
        report["instructions"] = instructions
    return report


def _handle_install(args):
    storage = getattr(args, "storage", None)
    if storage is not None:
        _initialize_storage_for_install(args, storage)
    roots = _roots(args)
    if not args.dry_run:
        # A previous crash must be repaired before planning against its
        # half-written state; dry runs stay read-only.
        recover_pending(roots)
    plan = plan_install(operation="install", roots=roots, hosts=args.host,
                        conflict_policy=args.conflict,
                        named_hosts=_named_hosts(args))
    if args.dry_run:
        preview = _resolve_skills_routing(args, roots, dry_run=True)
        return {"dry_run": True, **plan, "magpie": _routing_report(preview, None)}
    if _declines_confirmation(args, plan):
        return {"dry_run": False, "aborted": True, "reason": "user_declined",
                "host_roots": plan["roots"]["host_roots"], "warnings": plan["warnings"]}
    result = {"dry_run": False, **apply_plan(plan, roots=roots), "warnings": plan["warnings"]}
    # Additive library distribution (native copies are already applied by the
    # plan above and are never suppressed by it).
    routing = _resolve_skills_routing(args, roots, dry_run=False)
    instructions = _share_instructions(args, roots, routing)
    result["magpie"] = _routing_report(routing, instructions)
    return result


def _initialize_storage_for_install(args, storage: str) -> None:
    """Honor ``install --storage``: initialize the project data root if needed.

    The mode is never changed for an already-initialized project (that would
    silently move data); the existing mode is reported instead. A dry run
    initializes nothing.
    """
    from ..core.project import initialize_project

    project = getattr(args, "project", None)
    root = Path(project).expanduser().resolve() if project else Path.cwd()
    existing = _resolved_storage_mode(root)
    if existing is not None:
        if existing != storage:
            raise DomainError(
                "storage_mode_mismatch",
                "This project is already initialized with a different storage mode",
                {"initialized": existing, "requested": storage,
                 "hint": "storage mode is chosen at init; project data is never moved silently"})
        return
    user = getattr(args, "user_data_root", None)
    user_root = Path(user).expanduser() if user else Path.home() / ".fstar"
    initialize_project(root, user_root, storage=storage,
                       dry_run=bool(getattr(args, "dry_run", False)))


def _resolved_storage_mode(root: Path):
    """Storage mode of an initialized project, or None when uninitialized."""
    from ..core.store import _resolve_project_layout
    try:
        _data_root, mode, _project_id, _moved = _resolve_project_layout(root, _tolerate_mismatch=True)
    except DomainError:
        return None
    marker = (root / ".fstar" / ".schema-version")
    from ..core.store import POINTER_FILE
    if mode == "user-directory" or (root / POINTER_FILE).is_file() or marker.is_file():
        return mode
    return None


def _declines_confirmation(args, plan: dict) -> bool:
    """Interactive install confirmation; only a real TTY is asked.

    Non-interactive runs (scripts, pipes, --json) must never block: they
    proceed without a prompt, and --dry-run is checked before this runs.
    """
    import sys

    if getattr(args, "json", False) or not sys.stdin.isatty():
        return False
    writes_host = bool(plan.get("settings_entries") or plan.get("host_files"))
    if not writes_host:
        return False
    roots_display = "\n".join("  %s: %s" % (name, path)
                              for name, path in sorted(plan["roots"]["host_roots"].items()))
    print("fstar install will write to the following host roots:\n%s" % roots_display)
    try:
        answer = input("Proceed? [Y/n] ")
    except EOFError:
        return False
    return answer.strip().lower() in ("n", "no")


def _handle_update(args):
    roots = _roots(args)
    if not args.dry_run:
        recover_pending(roots)
    # P-004 (design §4.3): an installed layout behind the code's layout is
    # migrated BEFORE the update plans against the old state. A dry run only
    # reports what the layout migration would do.
    layout_result = None
    from . import layout as _layout
    if _layout.layout_outdated(roots.user_root):
        from .migrate import migrate_layout
        if args.dry_run:
            layout_result = migrate_layout(user_root=roots.user_root, dry_run=True)
        else:
            layout_result = migrate_layout(user_root=roots.user_root,
                                           runtime_root=roots.runtime_root,
                                           project_root=roots.project_root)
    plan = plan_install(operation="update", roots=roots, conflict_policy=args.modified,
                        explicit_roots=_explicit_roots(args),
                        named_hosts=_named_hosts(args))
    if args.dry_run:
        preview = _resolve_skills_routing(args, roots, dry_run=True)
        result = {"dry_run": True, **plan, "magpie": _routing_report(preview, None)}
        if layout_result is not None:
            result["layout_migration"] = layout_result
        return result
    result = {"dry_run": False, **apply_plan(plan, roots=roots), "warnings": plan["warnings"]}
    # A fresh install/update at layout 2 keeps the probes current even when
    # no migration ran (fresh roots start unstamped).
    _layout.write_layout_markers(roots.user_root)
    if layout_result is not None:
        result["layout_migration"] = layout_result
    stale = _layout.stale_resource_versions(roots.user_root)
    if stale:
        result["stale_resources_hint"] = (
            "%d stale resource version directories detected; run "
            "`fstar resource-migrate --prune-stale` to review and archive them "
            "(explicit confirmation; never silently deleted)" % len(stale))
    if stale and getattr(args, "prune_stale", False):
        result["stale_resources"] = _layout.prune_stale_resources(roots.user_root)
    routing = _resolve_skills_routing(args, roots, dry_run=False)
    instructions = _share_instructions(args, roots, routing)
    result["magpie"] = _routing_report(routing, instructions)
    return result


def _handle_uninstall(args):
    roots = _roots(args)
    if not args.dry_run:
        recover_pending(roots)
    plan = plan_install(operation="uninstall", roots=roots, hosts=args.host,
                        explicit_roots=_explicit_roots(args),
                        named_hosts=_named_hosts(args))
    if args.dry_run:
        return {"dry_run": True, **plan}
    result = {"dry_run": False, **apply_plan(plan, roots=roots), "warnings": plan["warnings"]}
    # Uninstall does not consult or remove Magpie library skills. The public
    # rm command exists, but current library content cannot be verified via
    # a known public reader, so install/update retain stale entries too.
    from ..plugins.registry.magpie.integration import load_record, _library_state

    record = load_record(roots.user_root)
    handed_over = sorted(name for name, entry in (record.get("skills") or {}).items()
                         if _library_state(entry or {})[0] == "handed_over")
    if handed_over:
        result["magpie"] = {"status": "kept_in_library", "skills": handed_over,
                            "reason": "handed over to the Magpie library; this uninstall "
                                      "does not consult Magpie; install/update report stale "
                                      "entries and retain them when content cannot be verified"}
    return result


def _handle_doctor(args):
    report = doctor(roots=_roots(args))
    if report.get("healthy", True):
        return report
    # An unhealthy doctor is a non-zero result. The CLI's shared main prints
    # only returned results, so the report is emitted here before exiting.
    import sys as _sys

    print(json.dumps(report, ensure_ascii=False, indent=2, default=str))
    raise SystemExit(1)


def _handle_migrate(args):
    if args.rollback:
        target = Path(args.project).expanduser().resolve() if args.project else _roots(args).user_root
        return rollback_migration(target_root=target, transaction_id=args.rollback)
    if args.user:
        target = _roots(args).user_root
    elif args.project:
        target = Path(args.project).expanduser().resolve()
    else:
        raise DomainError("migration_target_required", "Pass --project PATH or --user to select the migration root")
    return migrate(target_root=target, to_schema=args.to_schema, dry_run=args.dry_run)


def _handle_version(args):
    return version_report(roots=_roots(args))
