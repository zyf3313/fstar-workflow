"""Codex host adapter (package restructure design §6).

Thin binding of the Codex registration data (integrations/registration_data.py,
moved verbatim from the former fstar/agents/registration.py) to the
HostAdapter protocol. Codex specifics: the user-level hooks file is
``$CODEX_HOME/hooks.json`` carrying PascalCase keys (PreToolUse/PostToolUse/
SessionStart/SubagentStop), and the host only runs entries after the
one-time interactive TUI trust review (config.toml [hooks.state]
trusted_hash) — the TUI trust semantics recorded in the registration data
carry over unchanged.
"""
from __future__ import annotations

from ..base import CodexAdapter, get_adapter

__all__ = ["CodexAdapter", "get_adapter"]
