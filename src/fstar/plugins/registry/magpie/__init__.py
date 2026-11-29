"""The Magpie plugin package (design §3.3).

``integration.py`` is the former ``fstar/magpie.py`` moved verbatim (zero
behavior change); this module only binds it to the plugin interface as a
thin facade — ``bind`` dispatches by ``action`` kwarg to the unchanged
concrete functions, exactly the design §3.3 trade-off (keep internal
signatures; the interface is a facade, not a rewrite).
"""
from __future__ import annotations

from typing import Optional

from pathlib import Path

from ...base import BindResult, DetectResult, InstallResult, valid_choice
from . import integration

__all__ = ["MagpiePlugin", "integration"]


class MagpiePlugin:
    """The Magpie integration as a plugin (design §3.3).

    capabilities: ``distribution`` (the library hand-over channel) — the
    same capability word capability_adapters already vets.
    """

    name = "magpie"
    version = "1"
    capabilities = ("distribution",)

    def detect(self, *, user_root: Path, binary: Optional[str] = None,
               discover=None, **kwargs) -> DetectResult:
        """Read-only detection: is a Magpie binary present and answering.

        Mirrors the module's default_discovery/probe contract exactly: a
        redirected environment sees nothing (the test suite's guard), an
        injected discover/binary wins, and a probe success NEVER constitutes
        authorization.
        """
        if binary is None and discover is not None:
            binary = discover()
        if binary is None:
            binary = integration.default_discovery()
        if not binary:
            return DetectResult(available=False, reason="magpie binary not found")
        status = integration.probe(binary=binary)
        return DetectResult(available=status.available, version=status.version,
                            binary=status.binary, reason=status.reason)

    def assist_install(self, *, user_root: Path, choice: str,
                       **kwargs) -> InstallResult:
        """Cooperate with an install the user explicitly chose.

        Magpie is a user-installed app this package never installs itself
        (design §3.3: "用户已装才接入"), so both choices report guidance:
        "skip" confirms the native fallback, "install" points the user at
        installing Magpie themselves. No package-manager calls, ever.
        """
        if not valid_choice(choice):
            raise ValueError("assist_install requires an explicit user choice "
                             "('install' or 'skip'), got %r" % (choice,))
        if choice == "skip":
            return InstallResult("skipped",
                                 "user chose to keep the native fallback; "
                                 "Magpie was not consulted")
        return InstallResult(
            "guidance",
            "Magpie is a user-installed app; install it from its own channel "
            "and rerun `fstar install` to attach the library distribution",
            details={"plugin": self.name})

    def bind(self, *, user_root: Path, action: str = "route_skills",
             **kwargs) -> BindResult:
        """Thin facade over the unchanged integration functions (design §3.3).

        ``action`` selects the concrete function; every kwarg passes through
        verbatim, so callers may also keep calling the functions directly.
        """
        if action == "route_skills":
            return BindResult("route_skills",
                              integration.route_skills(user_root=user_root, **kwargs))
        if action == "share_instructions":
            return BindResult("share_instructions",
                              integration.share_instructions(user_root=user_root, **kwargs))
        if action == "integrate":
            return BindResult("integrate",
                              integration.integrate(user_root=user_root, **kwargs))
        if action == "uninstall_local":
            return BindResult("uninstall_local",
                              integration.uninstall_local(user_root=user_root, **kwargs))
        raise ValueError("unknown bind action: %r" % (action,))

    # Optional base method (design §3.3): the uninstall/doctor path.
    def unbind(self, *, user_root: Path, **kwargs) -> BindResult:
        return self.bind(user_root=user_root, action="uninstall_local", **kwargs)
