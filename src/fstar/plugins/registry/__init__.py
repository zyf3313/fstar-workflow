"""The plugin directory (design §3.2): one subpackage per plugin.

Explicit imports only — each plugin's ``register()`` contributes its
instance to PLUGIN_REGISTRY; there is no directory scanning and no
entry_points mechanism (stdlib-only package; never import unvetted code at
runtime).
"""
from __future__ import annotations

from typing import Dict

from .magpie import MagpiePlugin

# name -> plugin instance. The single source of truth for what is installed.
PLUGIN_REGISTRY: Dict[str, "MagpiePlugin"] = {}


def register(plugin) -> None:
    """Add one plugin instance under its declared name."""
    if plugin.name in PLUGIN_REGISTRY:
        raise ValueError("plugin already registered: %s" % plugin.name)
    if plugin.name != plugin.name.strip() or not plugin.name:
        raise ValueError("invalid plugin name: %r" % plugin.name)
    PLUGIN_REGISTRY[plugin.name] = plugin


register(MagpiePlugin())
