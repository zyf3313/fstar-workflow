"""PLUGIN.md loading, detection, phase hints and trusted scripts."""
from __future__ import annotations

import hashlib
import json
import re
import shlex
import subprocess
import time
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional

from ..core.models import DomainError, now_iso
from ..core.store import atomic_write_json

CARD = "PLUGIN.md"
FIELDS = ("name", "description", "cli", "mcp", "skill", "phases", "install")
PHASES = ("clarify", "plan", "work", "accept", "archive")
DETECT_TIMEOUT = 5
SCRIPT_TIMEOUT = 60
_KEY = re.compile(r"^([a-z]+):\s*(.*)$")
_H2 = re.compile(r"^##\s+(.+?)\s*$")


class Card:
    def __init__(self, path: Path, meta: dict, sections: Dict[str, str], level: str):
        self.path, self.meta, self.sections, self.level = path, meta, sections, level

    @property
    def name(self) -> str:
        return self.meta["name"]

    @property
    def directory(self) -> Path:
        return self.path.parent

    def phases(self) -> List[str]:
        return [p.strip() for p in self.meta.get("phases", "").split(",") if p.strip()]


def _scalar(raw: str) -> str:
    value = raw.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        value = value[1:-1]
    return value


def parse_card(text: str, path: Path, level: str = "user") -> Card:
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        raise DomainError("plugin_invalid", "PLUGIN.md starts with a --- frontmatter block", {"path": str(path)})
    try:
        end = next(i for i in range(1, len(lines)) if lines[i].strip() == "---")
    except StopIteration:
        raise DomainError("plugin_invalid", "The frontmatter block is not closed", {"path": str(path)})
    meta = {}
    for line in lines[1:end]:
        if not line.strip():
            continue
        match = _KEY.match(line)
        if not match or match.group(1) not in FIELDS:
            raise DomainError("plugin_invalid", "Unknown or malformed frontmatter line", {"path": str(path), "line": line})
        meta[match.group(1)] = _scalar(match.group(2))
    if not meta.get("name") or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", meta["name"]):
        raise DomainError("plugin_invalid", "A plugin needs a safe name", {"path": str(path)})
    if not meta.get("description"):
        raise DomainError("plugin_invalid", "A plugin needs a description", {"path": str(path)})
    if not any(meta.get(k) for k in ("cli", "mcp", "skill")):
        raise DomainError("plugin_invalid", "A plugin declares at least one of cli, mcp, skill", {"path": str(path)})
    bad = [p for p in (x.strip() for x in meta.get("phases", "").split(",")) if p and p not in PHASES]
    if bad:
        raise DomainError("plugin_invalid", "Unknown phase in a plugin", {"path": str(path), "phases": bad})
    sections, current = {}, None
    for line in lines[end + 1:]:
        match = _H2.match(line)
        if match:
            current = match.group(1).strip()
            sections[current] = []
        elif current is not None:
            sections[current].append(line)
    return Card(path, meta, {k: "\n".join(v).strip() for k, v in sections.items()}, level)


def load_cards(project_dir: Optional[Path], user_dir: Optional[Path]) -> Dict[str, Card]:
    """Project cards override user cards of the same name."""
    found: Dict[str, Card] = {}
    for directory, level in ((user_dir, "user"), (project_dir, "project")):
        if directory is None or not directory.is_dir():
            continue
        for card_path in sorted(directory.glob("*/%s" % CARD)):
            if card_path.is_symlink():
                continue
            card = parse_card(card_path.read_text(encoding="utf-8"), card_path, level)
            found[card.name] = card
    return found


# --- detection --------------------------------------------------------------

def _cli_detector(command: str) -> bool:
    try:
        argv = shlex.split(command)
    except ValueError:
        return False
    if not argv:
        return False
    try:
        result = subprocess.run(argv, capture_output=True, text=True, timeout=DETECT_TIMEOUT,
                                stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return False
    return result.returncode == 0


def _mcp_names(home: Path, project_root: Optional[Path]) -> set:
    names = set()
    candidates = [home / ".claude.json"]
    if project_root is not None:
        candidates.append(project_root / ".mcp.json")
    for path in candidates:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        servers = dict(data.get("mcpServers") or {})
        for project in (data.get("projects") or {}).values():
            if isinstance(project, dict):
                servers.update(project.get("mcpServers") or {})
        names.update(servers)
    return names


def _mcp_detector(name: str, home: Path, project_root: Optional[Path]) -> bool:
    names = _mcp_names(home, project_root)
    return any(n == name or n.endswith("__" + name) or n.endswith("-" + name) for n in names)


def _skill_detector(name: str, home: Path, project_root: Optional[Path]) -> bool:
    roots = [home / ".claude" / "skills", home / ".agents" / "skills"]
    if project_root is not None:
        roots.append(project_root / ".claude" / "skills")
    return any((root / name / "SKILL.md").is_file() for root in roots)


def detect(card: Card, *, home: Optional[Path] = None, project_root: Optional[Path] = None,
           cli: Callable[[str], bool] = _cli_detector,
           mcp: Optional[Callable[[str], bool]] = None,
           skill: Optional[Callable[[str], bool]] = None) -> dict:
    """Read-only. Any declared form found counts as installed (C-166)."""
    home = home or Path.home()
    mcp = mcp or (lambda n: _mcp_detector(n, home, project_root))
    skill = skill or (lambda n: _skill_detector(n, home, project_root))
    found = []
    if card.meta.get("cli") and cli(card.meta["cli"]):
        found.append("cli")
    if card.meta.get("mcp") and mcp(card.meta["mcp"]):
        found.append("mcp")
    if card.meta.get("skill") and skill(card.meta["skill"]):
        found.append("skill")
    return {"name": card.name, "installed": bool(found), "via": found, "level": card.level}


def installed(cards: Dict[str, Card], cache_path: Path, *, refresh: bool = False,
              detector: Callable[[Card], dict] = detect) -> Dict[str, dict]:
    """Detection results, cached in the runtime directory and refreshed on demand."""
    if not refresh and cache_path.is_file():
        try:
            cached = json.loads(cache_path.read_text(encoding="utf-8"))
            if set(cached.get("results", {})) == set(cards):
                return cached["results"]
        except (OSError, ValueError):
            pass
    results = {name: detector(card) for name, card in cards.items()}
    atomic_write_json(cache_path, {"at": now_iso(), "results": results})
    return results


def phase_hints(cards: Dict[str, Card], results: Dict[str, dict], phase: str) -> List[dict]:
    """Hints to inject: installed plugins attached to this phase that have a section for it."""
    hints = []
    for name, card in sorted(cards.items()):
        if not results.get(name, {}).get("installed") or phase not in card.phases():
            continue
        text = card.sections.get(phase)
        if text:
            hints.append({"name": name, "text": text, "path": str(card.path)})
    return hints


# --- trusted scripts --------------------------------------------------------

def _script_path(card: Card, script: str) -> Path:
    scripts = (card.directory / "scripts").resolve()
    path = (scripts / script).resolve()
    if not str(path).startswith(str(scripts) + "/") or not path.is_file():
        raise DomainError("plugin_script_missing", "No such script in the plugin's scripts/", {"plugin": card.name, "script": script})
    return path


def _fingerprint(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _trust(trust_path: Path) -> dict:
    try:
        return json.loads(trust_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def trust_script(card: Card, script: str, *, quote: str, trust_path: Path) -> dict:
    if not (quote or "").strip():
        raise DomainError("quote_required", "Trusting a plugin script needs the user's own words", status=3)
    path = _script_path(card, script)
    data = _trust(trust_path)
    data[str(path)] = {"fingerprint": _fingerprint(path), "quote": quote.strip(), "at": now_iso()}
    atomic_write_json(trust_path, data)
    return data[str(path)]


def run_script(card: Card, script: str, args: Iterable[str] = (), *, trust_path: Path,
               cwd: Optional[Path] = None, timeout: int = SCRIPT_TIMEOUT) -> dict:
    """Run a trusted script as its own process; never raise on its failure."""
    path = _script_path(card, script)
    record = _trust(trust_path).get(str(path))
    if record is None:
        raise DomainError("plugin_script_untrusted", "Show the script to the user and trust it first",
                          {"plugin": card.name, "script": script}, status=3)
    if record.get("fingerprint") != _fingerprint(path):
        raise DomainError("plugin_script_changed", "The script changed since it was trusted; ask the user again",
                          {"plugin": card.name, "script": script}, status=3)
    started = time.monotonic()
    try:
        result = subprocess.run([str(path), *args], cwd=str(cwd or card.directory), capture_output=True,
                                text=True, timeout=timeout, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        return {"ok": False, "reason": "timeout", "ms": int((time.monotonic() - started) * 1000)}
    except OSError as exc:
        return {"ok": False, "reason": "cannot_run", "detail": str(exc)}
    return {"ok": result.returncode == 0, "exit": result.returncode, "ms": int((time.monotonic() - started) * 1000),
            "tail": (result.stdout + result.stderr)[-2000:]}
