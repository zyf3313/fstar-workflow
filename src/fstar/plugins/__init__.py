"""fstar plugins package: interface skeleton + registry (design §3).

``get_plugin(name)`` is the factory; ``PLUGIN_REGISTRY`` is the explicit,
curated list (no dynamic scanning, no entry_points — stdlib-only constraint
plus "never import unvetted code at runtime"). Adding a plugin means adding
its subpackage under registry/ and one import line in registry/__init__.py.
"""
from __future__ import annotations

from typing import Dict

from .base import (BindResult, DetectResult, InstallResult, Plugin,
                   valid_choice)
from .registry import PLUGIN_REGISTRY, register

__all__ = [
    "Plugin",
    "DetectResult",
    "InstallResult",
    "BindResult",
    "valid_choice",
    "PLUGIN_REGISTRY",
    "register",
    "get_plugin",
]


def get_plugin(name: str) -> Plugin:
    """The registered plugin instance for ``name``.

    Raises KeyError for an unknown name; callers (the installer paths) treat
    that as "no such plugin" and degrade to the fallback, never crash the
    core flow.
    """
    try:
        return PLUGIN_REGISTRY[name]
    except KeyError:
        raise KeyError("unknown plugin: %s (registered: %s)"
                       % (name, sorted(PLUGIN_REGISTRY))) from None
