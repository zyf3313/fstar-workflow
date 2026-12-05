"""Knowledge base: one format for rules and knowledge (design 5.11, 6.6, ADR-014).

An entry is a Markdown file with a small frontmatter block. ``trigger``
decides how it reaches the AI:

    always  full text injected every session (this is a "rule")
    auto    only the description is injected; the AI reads it when relevant
    path    full text injected when a matching file is touched
    manual  never injected; used when the user names it

The same entry name in the project overrides the user-level one. Writes go
through ``apply`` only, after the quality gate.
"""
from __future__ import annotations

import fnmatch
import re
from pathlib import Path
from typing import Dict, Iterable, List, Optional

from .fingerprint import digest
from .models import DomainError

TRIGGERS = ("always", "auto", "path", "manual")
FIELDS = ("trigger", "description", "paths", "phases", "agents", "source")
PHASES = ("clarify", "plan", "work", "accept", "archive")
MAX_READ_LINES = 2000
_KEY = re.compile(r"^([a-z]+):\s*(.*)$")
_WIKI = re.compile(r"\[\[([^\]|#]+)(?:#[^\]|]*)?(?:\|[^\]]*)?\]\]")


class Entry:
    def __init__(self, name: str, path: Path, level: str, meta: dict, body: str):
        self.name, self.path, self.level, self.meta, self.body = name, path, level, meta, body

    @property
    def trigger(self) -> str:
        return self.meta["trigger"]

    def as_dict(self) -> dict:
        return {"name": self.name, "level": self.level, "path": str(self.path), "trigger": self.trigger,
                "description": self.meta.get("description", "")}


def _scalar(raw: str) -> str:
    value = raw.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        value = value[1:-1]
    return value


def split_list(value: Optional[str]) -> List[str]:
    return [part.strip() for part in (value or "").split(",") if part.strip()]


def parse(text: str, *, name: str = "<entry>") -> tuple:
    """(meta, body). Raises DomainError with the exact problem."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        raise DomainError("knowledge_invalid", "An entry starts with a --- frontmatter block", {"entry": name})
    try:
        end = next(i for i in range(1, len(lines)) if lines[i].strip() == "---")
    except StopIteration:
        raise DomainError("knowledge_invalid", "The frontmatter block is not closed with ---", {"entry": name})
    meta: Dict[str, str] = {}
    for number, line in enumerate(lines[1:end], start=2):
        if not line.strip():
            continue
        match = _KEY.match(line)
        if not match:
            raise DomainError("knowledge_invalid", "Frontmatter lines are key: value", {"entry": name, "line": number})
        key, value = match.group(1), _scalar(match.group(2))
        if key not in FIELDS:
            raise DomainError("knowledge_invalid", "Unknown frontmatter key", {"entry": name, "key": key, "allowed": list(FIELDS)})
        if key in meta:
            raise DomainError("knowledge_invalid", "Duplicate frontmatter key", {"entry": name, "key": key})
        meta[key] = value
    body = "\n".join(lines[end + 1:]).strip()
    validate(meta, body, name=name)
    return meta, body


def validate(meta: dict, body: str, *, name: str, known_agents: Optional[Iterable[str]] = None) -> None:
    trigger = meta.get("trigger")
    if trigger not in TRIGGERS:
        raise DomainError("knowledge_invalid", "trigger is always, auto, path or manual", {"entry": name, "trigger": trigger})
    if trigger == "auto" and not meta.get("description", "").strip():
        raise DomainError("knowledge_invalid", "An auto entry needs a description saying when to use it", {"entry": name})
    if trigger == "path" and not split_list(meta.get("paths")):
        raise DomainError("knowledge_invalid", "A path entry needs paths", {"entry": name})
    bad = [p for p in split_list(meta.get("phases")) if p not in PHASES]
    if bad:
        raise DomainError("knowledge_invalid", "Unknown phase", {"entry": name, "phases": bad})
    if known_agents is not None:
        unknown = [a for a in split_list(meta.get("agents")) if a not in set(known_agents)]
        if unknown:
            raise DomainError("knowledge_invalid", "Unknown agent", {"entry": name, "agents": unknown})
    if not meta.get("source", "").strip():
        raise DomainError("knowledge_invalid", "An entry needs a source: the user's words or a task record", {"entry": name})
    if not body:
        raise DomainError("knowledge_invalid", "An entry needs a body", {"entry": name})


def render(meta: dict, body: str) -> str:
    lines = ["---"]
    for key in FIELDS:
        value = meta.get(key)
        if value:
            if key in ("paths", "description", "source"):
                lines.append('%s: "%s"' % (key, value.replace('"', "'")))
            else:
                lines.append("%s: %s" % (key, value))
    lines += ["---", "", body.strip(), ""]
    return "\n".join(lines)


def _scan(root: Optional[Path], level: str, errors: Optional[list] = None) -> Dict[str, Entry]:
    found: Dict[str, Entry] = {}
    if root is None or not root.is_dir():
        return found
    for path in sorted(root.rglob("*.md")):
        if path.name == "index.md" or path.is_symlink():
            continue
        name = path.stem
        try:
            meta, body = parse(path.read_text(encoding="utf-8"), name=name)
        except (DomainError, OSError, UnicodeError) as exc:
            if errors is None:
                raise
            errors.append({"entry": name, "level": level, "path": str(path),
                           "reason": getattr(exc, "code", "unreadable")})
            continue
        if name in found:
            raise DomainError("knowledge_duplicate", "Two entries share a name in one level", {"name": name, "level": level})
        found[name] = Entry(name, path, level, meta, body)
    return found


def entries(user_dir: Optional[Path], project_dir: Optional[Path],
            errors: Optional[list] = None) -> Dict[str, Entry]:
    """All entries, project level overriding user level by name (C-171).

    With ``errors`` given, malformed entries are skipped and reported there
    instead of aborting the whole load (injection must degrade per entry)."""
    merged = _scan(user_dir, "user", errors)
    merged.update(_scan(project_dir, "project", errors))
    return merged


def _applies(entry: Entry, phase: Optional[str], agent: Optional[str]) -> bool:
    phases = split_list(entry.meta.get("phases"))
    agents = split_list(entry.meta.get("agents"))
    if phases and phase not in phases:
        return False
    if agents and agent not in agents:
        return False
    return True


def matches_path(entry: Entry, touched: Iterable[str]) -> bool:
    patterns = split_list(entry.meta.get("paths"))
    return any(fnmatch.fnmatch(path, pattern) or fnmatch.fnmatch(Path(path).name, pattern)
               for path in touched for pattern in patterns)


def load(user_dir: Optional[Path], project_dir: Optional[Path], *, phase: Optional[str] = None,
         agent: Optional[str] = None, touched: Iterable[str] = (),
         errors: Optional[list] = None) -> dict:
    """What to inject now: full texts, descriptions, and path matches."""
    touched = list(touched)
    full, described, path_hits = [], [], []
    for entry in entries(user_dir, project_dir, errors).values():
        if not _applies(entry, phase, agent):
            continue
        if entry.trigger == "always":
            full.append(entry)
        elif entry.trigger == "auto":
            described.append(entry)
        elif entry.trigger == "path" and touched and matches_path(entry, touched):
            path_hits.append(entry)
    return {"always": full, "auto": described, "path": path_hits}


# --- index and wiki-links ---------------------------------------------------

def build_index(user_dir: Optional[Path], project_dir: Optional[Path]) -> Dict[str, str]:
    return {name: str(entry.path) for name, entry in entries(user_dir, project_dir).items()}


def write_index(directory: Path, index: Dict[str, str], *, title: str = "知识库索引") -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    lines = ["# %s" % title, "", "<!-- 由 fstar 自动生成，不要手改。 -->", ""]
    lines += ["- [[%s]] → %s" % (name, path) for name, path in sorted(index.items())]
    target = directory / "index.md"
    tmp = target.with_suffix(".md.tmp")
    tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
    tmp.replace(target)
    return target


def resolve_links(text: str, index: Dict[str, str]) -> Dict[str, Optional[str]]:
    """Every ``[[name]]`` in ``text`` with its path, or None when unknown."""
    return {name.strip(): index.get(name.strip()) for name in _WIKI.findall(text)}


# --- quality gate and writes -----------------------------------------------

def _similar(a: str, b: str) -> bool:
    words_a, words_b = set(re.findall(r"\w+", a.lower())), set(re.findall(r"\w+", b.lower()))
    if not words_a or not words_b:
        return False
    return len(words_a & words_b) / len(words_a | words_b) >= 0.8


def quality_gate(proposal: List[dict], *, user_dir: Optional[Path], project_dir: Optional[Path],
                 always_budget: int, known_agents: Optional[Iterable[str]] = None) -> dict:
    """Check every proposed entry; returns accepted entries and per-entry problems."""
    current = entries(user_dir, project_dir)
    accepted, rejected, warnings = [], [], []
    always_total = sum(len(e.body) for e in current.values() if e.trigger == "always")
    for item in proposal:
        name = item.get("name", "")
        level = item.get("level")
        action = item.get("action", "create")
        meta = {k: v for k, v in (item.get("meta") or {}).items() if v}
        body = (item.get("body") or "").strip()
        try:
            if level not in ("user", "project"):
                raise DomainError("knowledge_invalid", "level is user or project", {"entry": name})
            if not re.fullmatch(r"[A-Za-z0-9一-鿿][A-Za-z0-9一-鿿._-]*", name or ""):
                raise DomainError("knowledge_invalid", "Entry name is not a safe file name", {"entry": name})
            if action not in ("create", "update", "delete"):
                raise DomainError("knowledge_invalid", "action is create, update or delete", {"entry": name})
            existing = current.get(name)
            if action != "delete":
                validate(meta, body, name=name, known_agents=known_agents)
            if action == "create":
                if existing is not None and existing.level == level:
                    raise DomainError("knowledge_duplicate", "An entry with this name exists; propose an update", {"entry": name})
                twin = next((e.name for e in current.values() if e.name != name and _similar(e.body, body)), None)
                if twin:
                    raise DomainError("knowledge_duplicate", "A very similar entry exists; propose an update to it", {"entry": name, "similar": twin})
            if action in ("update", "delete") and (existing is None or existing.level != level):
                raise DomainError("knowledge_missing", "There is no such entry at this level", {"entry": name, "level": level})
            if action != "delete" and meta.get("trigger") == "always":
                previous = len(existing.body) if existing is not None and existing.trigger == "always" else 0
                if always_total - previous + len(body) > always_budget:
                    raise DomainError("knowledge_over_budget",
                                      "always entries together would exceed the injection budget; shorten one or use auto",
                                      {"entry": name, "budget": always_budget})
                always_total += len(body) - previous
            if action != "delete" and body.count("\n") + 1 > MAX_READ_LINES:
                warnings.append({"entry": name, "reason": "too_long_to_read_at_once", "lines": body.count("\n") + 1})
            accepted.append({"name": name, "level": level, "action": action, "meta": meta, "body": body})
        except DomainError as exc:
            rejected.append({"entry": name, "code": exc.code, "message": exc.message, "details": exc.details})
    return {"accepted": accepted, "rejected": rejected, "warnings": warnings,
            "hash": digest(repr([(a["name"], a["level"], a["action"], sorted(a["meta"].items()), a["body"]) for a in accepted]))}


def apply(accepted: List[dict], *, user_dir: Path, project_dir: Optional[Path], lock) -> List[str]:
    """Write accepted entries. ``lock`` is a context manager factory (store.transaction)."""
    written = []
    with lock():
        for item in accepted:
            base = user_dir if item["level"] == "user" else project_dir
            if base is None:
                raise DomainError("knowledge_no_project", "No project knowledge directory here", {"entry": item["name"]})
            existing = _scan(base, item["level"]).get(item["name"])
            path = existing.path if existing is not None else base / ("%s.md" % item["name"])
            if item["action"] == "delete":
                if path.is_file():
                    path.unlink()
                written.append(str(path))
                continue
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".md.tmp")
            tmp.write_text(render(item["meta"], item["body"]), encoding="utf-8")
            tmp.replace(path)
            written.append(str(path))
        if user_dir is not None:
            write_index(user_dir, build_index(user_dir, None))
        if project_dir is not None:
            write_index(project_dir, build_index(None, project_dir), title="项目知识库索引")
    return written
