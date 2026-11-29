"""Claude Code host adapter (package restructure design §6).

Thin binding of the Claude registration data (integrations/registration_data.py,
moved verbatim from the former fstar/agents/registration.py) to the
HostAdapter protocol. The Claude-specific settings.json append/dedup merge
policy lives in integrations.base (both hosts share the document shape);
what is Claude-specific here is the host name, the ~/.claude root, and the
claude plan/capability cells.
"""
from __future__ import annotations

from ..base import ClaudeCodeAdapter, get_adapter

__all__ = ["ClaudeCodeAdapter", "get_adapter"]
