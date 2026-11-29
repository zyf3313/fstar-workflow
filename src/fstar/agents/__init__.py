"""fstar agents package: runtime hook text entries and role cards.

The package holds the host-facing runtime modules (hooks / inject /
registration / __main__) and the bundled role-card and runtime-trio
resources. Data lives beside its consumers (package restructure design
§2.2); user-side install destinations are unaffected (§2.4).

Importing this package has no side effects.
"""
from __future__ import annotations

# Role inventory (moved from fstar.core.content as part of the §2.3 split):
# consumers import ROLES from here; agents has no core dependency.
ROLES = ("research", "implement", "check", "editor", "learn", "steward")


def register_commands(subparsers) -> None:
    """Optional-module CLI entry point (delegates to fstar.agents.hooks).

    Kept lazy so importing ``fstar.agents`` stays side-effect free; the core
    imports happen only when the CLI actually registers or runs the hooks.
    Internal import failures are deliberately not wrapped: cli skips a module
    only when it does not exist, never when its body fails to import.
    """
    from .hooks import register_commands as _register_commands

    _register_commands(subparsers)
