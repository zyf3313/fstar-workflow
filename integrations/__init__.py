"""Host integrations: the external boundary between fstar and its hosts.

Moved out of ``src/fstar`` (package restructure design §6 / clarify
2026-11-28): host adaptation is an external boundary — adding a host must
never require touching the core package. The installer keeps the resource
distribution, transactions, and backups; this package only supplies host
adapters: where a host's registrations live, what entries fstar needs, and
how a host settings document is read and merged.

Layout (design §2.1):

- ``base`` — the HostAdapter protocol and host-independent settings helpers;
- ``claude_code`` — the Claude Code adapter (settings.json, ~/.claude);
- ``codex`` — the Codex adapter (hooks.json PascalCase, $CODEX_HOME).

Consumers reach an adapter through ``get_adapter(host)``; the adapters stay
pure data + document shaping, and every mutating write still flows through
the installer's transactional apply (design §6: backups and atomic writes
stay in install/).
"""
from __future__ import annotations

from .base import (HostAdapter, SUPPORTED_HOSTS, default_host_root,
                   default_codex_host_root, get_adapter, read_settings,
                   append_hook, remove_owned_hooks, find_hook_group,
                   hook_commands, launcher_installed, HOOK_SEMANTICS,
                   shell_quote, launcher_command)

__all__ = [
    "HostAdapter",
    "SUPPORTED_HOSTS",
    "default_host_root",
    "default_codex_host_root",
    "get_adapter",
    "read_settings",
    "append_hook",
    "remove_owned_hooks",
    "find_hook_group",
    "hook_commands",
    "launcher_installed",
    "HOOK_SEMANTICS",
    "shell_quote",
    "launcher_command",
]
