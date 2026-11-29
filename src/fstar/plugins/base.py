"""The plugin interface skeleton (design §3, criteria A-002).

A plugin integrates fstar with ONE external tool (the first and so far only
implementation is Magpie). The fixed interface:

- ``name`` / ``version`` / ``capabilities`` — declarative metadata;
- ``detect(user_root)`` — read-only probe: is the tool installed, which
  version, why not if not;
- ``assist_install(user_root, choice)`` — cooperate with an install the
  USER explicitly chose (``choice`` is "install" or "skip"; a plugin never
  decides on its own and never runs a package manager);
- ``bind(user_root, **kwargs)`` — the attach action, called only from call
  points that already carry user authorization (``fstar install`` /
  ``fstar update``), and ``unbind(user_root)`` (optional) for the
  uninstall/doctor paths.

Authorization chain (design §3.2): plugins have no independent command
surface; ``extensions.grants`` semantics are unchanged (core reads grants
at dispatch; plugins neither read nor affect them). A plugin that fails or
is absent ALWAYS degrades to the capability fallbacks (CLASS_FALLBACKS in
capability_adapters) and never blocks a core flow.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional, Protocol, Sequence, runtime_checkable


@dataclass(frozen=True)
class DetectResult:
    """One read-only plugin detection outcome."""

    available: bool
    version: Optional[str] = None
    binary: Optional[str] = None
    reason: Optional[str] = None

    def as_dict(self) -> dict:
        return {"available": self.available, "version": self.version,
                "binary": self.binary, "reason": self.reason}


@dataclass(frozen=True)
class InstallResult:
    """One assisted-install outcome (always user-authorized)."""

    action: str
    reason: Optional[str] = None
    details: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {"action": self.action, "reason": self.reason,
                "details": dict(self.details)}


@dataclass(frozen=True)
class BindResult:
    """One bind (attach) outcome.

    ``payload`` carries the plugin-specific result verbatim — the interface
    fixes the envelope, not each plugin's internal report shape.
    """

    action: str
    payload: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {"action": self.action, "payload": dict(self.payload)}


@runtime_checkable
class Plugin(Protocol):
    """The fixed plugin interface every registry entry implements."""

    name: str
    version: str
    capabilities: Sequence[str]

    def detect(self, *, user_root: Path, **kwargs) -> DetectResult: ...

    def assist_install(self, *, user_root: Path, choice: str,
                       **kwargs) -> InstallResult: ...

    def bind(self, *, user_root: Path, **kwargs) -> BindResult: ...


def valid_choice(choice: str) -> bool:
    """The only choices assist_install accepts (the user's explicit pick)."""
    return choice in ("install", "skip")
