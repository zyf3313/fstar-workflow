"""Agenda: the discussion outline for a task or a no-task mode (design 6.1/6.2).

An agenda is a flat list of items with stable ids and a current pointer.
It is conversation scaffolding only: it never gates a phase by itself.
"""
from __future__ import annotations

from typing import List, Optional

from .models import DomainError


def _items(holder: dict) -> List[dict]:
    return (holder.get("agenda") or {}).get("items") or []


def set_items(holder: dict, titles: List[str]) -> dict:
    cleaned = [t.strip() for t in titles if t and t.strip()]
    if not cleaned:
        raise DomainError("agenda_empty", "agenda set needs at least one topic", status=2)
    holder["agenda"] = {
        "items": [{"id": "G-%02d" % (i + 1), "title": t, "status": "pending"} for i, t in enumerate(cleaned)],
        "current": "G-01",
    }
    return holder["agenda"]


def advance(holder: dict) -> dict:
    agenda = holder.get("agenda")
    if not agenda or not agenda.get("items"):
        raise DomainError("agenda_empty", "There is no agenda yet; run `fstar agenda set` first", status=3)
    items = agenda["items"]
    current = agenda.get("current")
    if current:
        for item in items:
            if item["id"] == current:
                item["status"] = "done"
                break
    pending = next((i for i in items if i["status"] == "pending"), None)
    agenda["current"] = pending["id"] if pending else None
    return {"current": agenda["current"],
            "remaining": [i["title"] for i in items if i["status"] == "pending"]}


def render(holder: dict) -> dict:
    agenda = holder.get("agenda") or {}
    return {"items": [{"id": i["id"], "title": i["title"],
                       "status": "done" if i["id"] == agenda.get("current") and i["status"] == "done" else i["status"],
                       "current": i["id"] == agenda.get("current")} for i in agenda.get("items") or []],
            "current": agenda.get("current")}
