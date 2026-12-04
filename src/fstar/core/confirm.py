"""User confirmations and their fingerprints (design 5.6, ADR-005).

A confirmation is the user's own words in the conversation, recorded with the
fingerprint of exactly what they approved. When that content changes the
confirmation stops counting; nothing else invalidates it.
"""
from __future__ import annotations

from pathlib import Path
from typing import Iterable, Optional

from .fingerprint import criteria_fingerprint, digest, section, section_fingerprint
from .models import DomainError, now_iso

DIAGNOSIS = ("问题", "复现", "根因", "修复思路")

# item -> the phase it belongs to; `return` to a phase invalidates the
# confirmations of that phase and every later one.
ITEMS = {
    "prd.需求": "clarify", "prd.诊断": "clarify", "prd.验收标准": "clarify",
    "design": "plan", "plan": "plan",
    "commit-plan": "work",
    "accept": "accept",
    "knowledge-batch": "archive",
    "return": None, "mode-upgrade": None, "plugin-script": None,
}
PHASE_RANK = {"clarify": 0, "plan": 1, "work": 2, "accept": 3, "archive": 4}


def current_fingerprint(item: str, task_dir: Path, project_root: Path,
                        payload: Optional[str] = None) -> Optional[str]:
    """Fingerprint of what ``item`` refers to right now; None when it is empty."""
    prd = task_dir / "prd.md"
    if item == "prd.需求":
        return section_fingerprint(prd, "需求")
    if item == "prd.诊断":
        try:
            text = prd.read_text(encoding="utf-8")
        except OSError:
            return None
        bodies = [section(text, heading) for heading in DIAGNOSIS]
        if any(not body for body in bodies):
            return None
        return digest("\n\0".join(bodies))
    if item == "prd.验收标准":
        return criteria_fingerprint(prd, project_root)
    if item in ("design", "plan"):
        path = task_dir / ("%s.md" % item)
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            return None
        return digest(text) if text.strip() else None
    if item not in ITEMS:
        raise DomainError("unknown_confirmation", "Unknown confirmation item", {"item": item, "items": sorted(ITEMS)})
    return digest(payload or "")


def record(holder: dict, item: str, quote: str, fingerprint: str, *, now: Optional[str] = None) -> dict:
    """Append a confirmation; earlier ones for the same item become history."""
    if not isinstance(quote, str) or not quote.strip():
        raise DomainError("quote_required", "A confirmation needs the user's own words (--quote)", {"item": item}, status=3)
    if not fingerprint:
        raise DomainError("nothing_to_confirm", "The confirmed content is empty", {"item": item}, status=3)
    for entry in holder["confirmations"]:
        if entry.get("item") == item:
            entry["stale"] = True
    entry = {"item": item, "quote": quote.strip(), "at": now or now_iso(), "fingerprint": fingerprint, "stale": False}
    holder["confirmations"].append(entry)
    return entry


def latest(holder: dict, item: str) -> Optional[dict]:
    for entry in reversed(holder.get("confirmations") or []):
        if entry.get("item") == item:
            return entry
    return None


def is_valid(holder: dict, item: str, fingerprint: Optional[str]) -> bool:
    entry = latest(holder, item)
    return bool(entry and not entry.get("stale") and fingerprint and entry.get("fingerprint") == fingerprint)


def invalidate_from(holder: dict, phase: str) -> list:
    """Mark confirmations of ``phase`` and later phases stale (used by return)."""
    rank = PHASE_RANK[phase]
    changed = []
    for entry in holder.get("confirmations") or []:
        owner = ITEMS.get(entry.get("item"))
        if owner is not None and PHASE_RANK[owner] >= rank and not entry.get("stale"):
            entry["stale"] = True
            changed.append(entry["item"])
    return changed


def missing(holder: dict, items: Iterable[str], fingerprints: dict) -> list:
    """Items that are not validly confirmed, with the reason."""
    problems = []
    for item in items:
        fingerprint = fingerprints.get(item)
        entry = latest(holder, item)
        if fingerprint is None:
            problems.append({"check": "confirm", "item": item, "reason": "content_empty"})
        elif entry is None:
            problems.append({"check": "confirm", "item": item, "reason": "not_confirmed"})
        elif entry.get("stale"):
            problems.append({"check": "confirm", "item": item, "reason": "stale"})
        elif entry.get("fingerprint") != fingerprint:
            problems.append({"check": "confirm", "item": item, "reason": "changed_since_confirmed"})
    return problems
