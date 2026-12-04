"""Host integration: five hooks behind one entry point (design 5.16).

``fstar hook <name>`` (or ``python3 -m fstar.agents <name>``) reads the
host's JSON payload on stdin and answers with the host's JSON on stdout.
Any failure degrades to exit code 0 so the host never breaks.
"""
from .hooks import HOOK_NAMES, main

__all__ = ["HOOK_NAMES", "main"]
