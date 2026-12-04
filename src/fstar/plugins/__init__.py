"""Plugins: tool usage cards attached to phases (design 5.19, ADR-016).

A plugin is a directory with a PLUGIN.md card and optional scripts/. It
tells the AI that a tool exists, how to detect it, and what to do with it in
which phase. Plugins never run inside fstar's process; their scripts run as
separate processes after the user trusts them.
"""
from .cards import (Card, detect, installed, load_cards, parse_card, phase_hints,
                    run_script, trust_script)

__all__ = ["Card", "detect", "installed", "load_cards", "parse_card", "phase_hints",
           "run_script", "trust_script"]
