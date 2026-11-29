"""The host-adapter protocol and host-independent settings helpers.

The HostAdapter is the ONLY thing a new host has to provide (design §3/§6):
the host's name, where its user-level root is, where its settings file
lives, and its hook registration entries. The installer asks
``get_adapter(host)`` and plans/applies through the adapter's data; it never
hardcodes a second opinion about a host.

Document helpers here are host-independent JSON settings operations shared
by both hosts (read with a strict object check, append with the
event+command dedup key, remove only the exact owned full-value entry). The
transactional write itself (backup, journal, atomic replace) stays in the
installer (design §6).
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Dict, List, Optional, Protocol, Tuple, runtime_checkable

# The hosts the current package supports. Kept in sync with the adapter
# table at the bottom of this module; the tuple spelling (lowercase host
# names) is the CLI-facing contract (`fstar install --host`).
SUPPORTED_HOSTS = ("claude", "codex")

# The semantic hook names (moved from the registration data module together
# with the plan shapes; the installer and hooks keep importing it from the
# adapters). A plan entry must map to one of these or it is a package
# defect, never a guess.
HOOK_SEMANTICS = ("session-context", "worker-context", "worker-result", "doc-change", "prompt-context")


@runtime_checkable
class HostAdapter(Protocol):
    """The fixed host-adapter surface the installer consumes.

    ``name`` is the CLI-facing host key (``fstar install --host <name>``);
    ``user_level_root()`` resolves the host's user-level root (redirectable
    for tests); ``settings_file`` is the file name under that root where
    hook registrations live; ``plans()`` returns the host's registration
    entry shapes; ``capabilities()`` returns the capability matrix cells.
    """

    name: str

    def user_level_root(self, user_root: Optional[Path] = None) -> Path: ...

    def settings_file(self) -> str: ...

    def plans(self) -> List[dict]: ...

    def capabilities(self) -> Dict[str, dict]: ...


def default_host_root(user_root: Optional[Path] = None) -> Path:
    """The host root a default install/update targets (PI-I3 global default).

    Global is the default delivery target (R-001/D-001): the user-level
    ``~/.claude`` skills/agents/hooks entry, explicitly derived from the same
    user root the cache lives under so tests and tools can redirect it as one
    unit. ``~`` still expands through ``Path.home()``, so a redirected HOME in
    tests isolates the real host settings.
    """
    return Path.home() / ".claude"


def default_codex_host_root() -> Path:
    """The Codex user-level root (``$CODEX_HOME`` or ``~/.codex``).

    The matrix declares Codex's user-level hooks file and skills directory
    under the Codex home, so the root follows the same rule the host itself
    uses: ``CODEX_HOME`` when it is set, the default location otherwise.
    """
    override = os.environ.get("CODEX_HOME")
    if override:
        return Path(override).expanduser()
    return Path.home() / ".codex"


# ---------------------------------------------------------------------------
# Host-independent settings document helpers (both hosts use the same JSON
# document shape: hooks.<EventName>[]. The only per-host differences are the
# event names and the root, both carried by the adapter's plan data.)


def read_settings(path: Path) -> dict:
    """Read a host settings JSON document with a strict object check."""
    if not path.exists():
        return {}
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        from fstar.core.models import DomainError

        raise DomainError("host_settings_unreadable", "Cannot parse host settings JSON",
                          {"path": str(path), "reason": str(exc)})
    if not isinstance(document, dict):
        from fstar.core.models import DomainError

        raise DomainError("host_settings_unreadable", "Host settings must be a JSON object", {"path": str(path)})
    return document


def _canonical(value) -> str:
    """A stable serialization for full-value hook comparisons."""
    import hashlib
    import json as _json

    return hashlib.sha256(
        _json.dumps(value, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def find_hook_group(document, event: str, group) -> Optional[dict]:
    """The existing group matching the planned event+matcher+hook, if any."""
    hooks = document.get("hooks")
    if not isinstance(hooks, dict):
        return None
    groups = hooks.get(event)
    if not isinstance(groups, list):
        return None
    for existing in groups:
        if not isinstance(existing, dict):
            continue
        if existing.get("matcher") != group.get("matcher"):
            continue
        for hook in existing.get("hooks", []):
            if isinstance(hook, dict) and _canonical(hook) == _canonical(group["hooks"][0]):
                return existing
    return None


def append_hook(document: dict, entry: dict) -> int:
    """Append one planned hook entry with the event+command dedup key.

    Returns 1 when the document changed, 0 when an identical hook already
    exists (never duplicates, never takes over a foreign entry).
    """
    from fstar.core.models import DomainError

    hooks = document.setdefault("hooks", {})
    if not isinstance(hooks, dict):
        raise DomainError("host_settings_unreadable", "Host settings hooks must be an object",
                          {"path": entry.get("settings_path")})
    groups = hooks.setdefault(entry["event"], [])
    if not isinstance(groups, list):
        raise DomainError("host_settings_unreadable", "Host settings hook groups must be a list",
                          {"path": entry.get("settings_path"), "event": entry["event"]})
    group = {"matcher": entry["group"]["matcher"], "hooks": [dict(entry["hook"])]}
    for existing in groups:
        if not isinstance(existing, dict):
            continue
        if existing.get("matcher") == group["matcher"]:
            for hook in existing.get("hooks", []):
                if _canonical(hook) == _canonical(group["hooks"][0]):
                    return 0
            existing.setdefault("hooks", []).append(dict(group["hooks"][0]))
            return 1
    groups.append(group)
    return 1


def remove_owned_hooks(document: dict, entry: dict) -> int:
    """Remove only the exact owned entry (full-value match).

    Duplicates make identity ambiguous: when the exact value appears more
    than once, everything is kept (the caller reports no_owned_entry).
    """
    hooks = document.get("hooks")
    if not isinstance(hooks, dict):
        return 0
    groups = hooks.get(entry["event"], [])
    matches = [(group, hook) for group in groups if isinstance(group, dict)
               and group.get("matcher") == entry["group"]["matcher"]
               for hook in group.get("hooks", [])
               if isinstance(hook, dict) and _canonical(hook) == _canonical(entry["hook"])]
    # Duplicates make identity ambiguous: preserve all of them.
    if len(matches) != 1:
        return 0
    group, hook = matches[0]
    group["hooks"].remove(hook)
    if not group["hooks"] and set(group) <= {"matcher", "hooks"}:
        groups.remove(group)
    if not groups:
        hooks.pop(entry["event"], None)
    if not hooks:
        document.pop("hooks", None)
    return 1


def launcher_command(semantic: str) -> Tuple[str, bool]:
    """The command a host runs for one semantic hook, and whether the
    packaged launcher is actually present on disk.

    The launcher path is resolved from the integrations package's location
    (integrations/ -> package root: two parents up); when bin/fstar-hook.cjs
    is not beside the package (a source checkout without bin/), the plan
    keeps the interpreter form and says so — it never claims an installed
    launcher that does not exist.
    """
    from pathlib import Path as _Path

    launcher = _Path(__file__).resolve().parents[1] / "bin" / "fstar-hook.cjs"
    if launcher.is_file():
        return "%s %s" % (shell_quote(str(launcher)), semantic), True
    return "python3 -m fstar.agents %s" % semantic, False


def launcher_installed() -> bool:
    """Whether the packaged hook launcher is present beside this package."""
    from pathlib import Path as _Path

    return (_Path(__file__).resolve().parents[1] / "bin" / "fstar-hook.cjs").is_file()


def hook_commands() -> Dict[str, Tuple[str, bool]]:
    """The command (and installed flag) per semantic hook name."""
    return {semantic: launcher_command(semantic) for semantic in HOOK_SEMANTICS}


def shell_quote(value: str) -> str:
    """POSIX single-quote encoding for a fixed program path.

    Hosts run hook commands through a shell, so the package path must be
    encoded per platform rules. The path is a package-controlled constant;
    no user text is interpolated. Anything outside the safe set (including
    spaces) is single-quoted.
    """
    if not value:
        return "''"
    if all((char.isascii() and char.isalnum()) or char in "@%+=:,./-_" for char in value) \
            and not value.startswith("-"):
        return value
    return "'" + value.replace("'", "'\\''") + "'"


# ---------------------------------------------------------------------------
# Adapter table. The registration entry data (plan shapes and capability
# matrix cells per host) lives in registration_data.py, moved verbatim from
# fstar/agents/registration.py (package restructure §2.2: registration
# outputs host-side entries, i.e. host adaptation data, not runtime hook
# text). The adapters below bind that data to the fixed protocol.


class _BaseAdapter:
    """Shared plumbing: name, root resolution, and plan/capability data."""

    name: str = ""
    _plan_key: str = ""
    _capabilities_key: str = ""

    def user_level_root(self, user_root: Optional[Path] = None) -> Path:
        raise NotImplementedError

    def settings_file(self) -> str:
        cell = self.capabilities().get("hooks")
        if not cell or cell.get("status") != "supported":
            from fstar.core.models import DomainError

            raise DomainError("host_unsupported", "Host has no supported hooks channel",
                              {"host": self.name, "hosts": sorted(HOST_CAPABILITIES)})
        return cell["settings_file"]

    def plans(self) -> List[dict]:
        from . import registration_data

        return registration_data.PLANS[self._plan_key]

    def capabilities(self) -> Dict[str, dict]:
        return HOST_CAPABILITIES[self._capabilities_key]


class ClaudeCodeAdapter(_BaseAdapter):
    """Claude Code: user-level ~/.claude, settings.json hooks arrays.

    Settings shape verified against Claude Code 2.1.312/2.1.316 and this
    repository's live registration: hooks.<EventName>[] append, dedup key =
    event + command.
    """

    name = "claude"
    _plan_key = "claude"
    _capabilities_key = "claude"

    def user_level_root(self, user_root: Optional[Path] = None) -> Path:
        return default_host_root(user_root)


class CodexAdapter(_BaseAdapter):
    """Codex: user-level $CODEX_HOME (or ~/.codex), hooks.json.

    Live-verified 2026-11-20 (codex-cli 0.167.0): ~/.codex/hooks.json carries
    the four fstar hooks with PascalCase keys and they run after the
    interactive TUI trust review (config.toml [hooks.state] trusted_hash).
    Unattended install writes the file but Codex does not RUN an untrusted
    hook; the installer reports that fact instead of claiming live delivery.
    """

    name = "codex"
    _plan_key = "codex"
    _capabilities_key = "codex"

    def user_level_root(self, user_root: Optional[Path] = None) -> Path:
        return default_codex_host_root()


_ADAPTERS = {
    "claude": ClaudeCodeAdapter(),
    "codex": CodexAdapter(),
}


def get_adapter(host: str) -> HostAdapter:
    """The adapter for a supported host. Unknown hosts are an error, never a guess."""
    from fstar.core.models import DomainError

    adapter = _ADAPTERS.get(host)
    if adapter is None:
        raise DomainError("unknown_host", "Unknown host", {"host": host, "hosts": list(SUPPORTED_HOSTS)})
    return adapter


# The capability matrix is host adaptation data (moved verbatim from the
# former registration module); imported lazily so importing integrations
# stays side-effect free in test environments without the core package.
def _load_host_capabilities() -> Dict[str, Dict[str, dict]]:
    from . import registration_data

    return registration_data.HOST_CAPABILITIES


HOST_CAPABILITIES = _load_host_capabilities()
