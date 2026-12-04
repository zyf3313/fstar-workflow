"""Bug report collection, redaction and submission (design 5.14, 10, A-021).

Everything is redacted BEFORE the user sees the full text, and submission
needs their explicit confirmation. Without gh the report lands in
~/.fstar/inbox/bugs/ with a prefilled issue link.
"""
from __future__ import annotations

import json
import re
import subprocess
import time
import urllib.parse
from pathlib import Path
from typing import Optional

from .models import DomainError, now_iso
from . import modes

REPO = "zyf3313/fstar-workflow"
HOME = re.compile(r"(?<=/)(?:home|Users)/[^/\s]+")
HOSTNAME = re.compile(r"\b[a-z0-9][a-z0-9-]{2,}\.(?:local|lan|internal|example\.com)\b", re.I)
IP = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
EMAIL = re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.]+\b")
SECRET_ASSIGN = re.compile(r"(token|key|secret|password|authorization)=[^\s&'\"]+", re.I)
LONG_SECRET = re.compile(r"\b(?:[A-Fa-f0-9]{20,}|[A-Za-z0-9+/]{27,}={0,2})\b")
TOKEN_JS = re.compile(r"(sk|ghp|gho|xox[baprs])[-_][A-Za-z0-9]{16,}")

REDACTIONS = ((TOKEN_JS, "<token>"), (SECRET_ASSIGN, lambda m: m.group(0).split("=", 1)[0] + "=<redacted>"),
              (EMAIL, "<email>"), (HOME, "~"), (HOSTNAME, "<host>"), (IP, "<ip>"), (LONG_SECRET, "<secret>"))


def redact(text: str) -> str:
    for pattern, replacement in REDACTIONS:
        text = pattern.sub(replacement if callable(replacement) else (lambda m, r=replacement: r), text)
    return text


def collect(store, *, hook_lines: int = 20) -> dict:
    """Read-only collection from the runtime state; paths are redacted after."""
    log = []
    log_path = store.hook_log_path()
    if log_path.is_file():
        log = log_path.read_text(encoding="utf-8").splitlines()[-hook_lines:]
    from .tasks import TaskService
    service = TaskService(store)
    mode_state = modes.load(store)
    open_tasks = [t for t, _ in service.top_level() if not t.get("dropped")]
    task = open_tasks[0] if len(open_tasks) == 1 else None
    return {"version": _version(), "mode": mode_state["mode"] if mode_state else None,
            "phase": task["phase"] if task else (mode_state["phase"] if mode_state else None),
            "task": task["name"] if task else None,
            "hook_log": [redact(line) for line in log],
            "at": now_iso()}


def _version() -> str:
    try:
        from .. import CLI_VERSION
        return CLI_VERSION
    except ImportError:
        return "unknown"


def render(report: dict, body: str) -> str:
    return "\n".join([
        "## fstar bug 报告",
        "",
        "- 版本：%s" % report.get("version"),
        "- 模式/阶段：%s / %s（任务 %s）" % (report.get("mode"), report.get("phase"), report.get("task")),
        "- 时间：%s" % report.get("at"),
        "",
        "### 现象",
        redact(body or "（未填写）"),
        "",
        "### 最近 hook 日志",
        "```", *(report.get("hook_log") or ["（无）"]), "```",
    ])


def gh_available(runner=None) -> bool:
    run = runner or (lambda args: subprocess.run(args, capture_output=True, timeout=15))
    try:
        return run(["gh", "--version"]).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def submit(markdown: str, *, quote: str, runner=None, repo: str = REPO) -> dict:
    if not (quote or "").strip():
        raise DomainError("quote_required", "Submitting needs the user's confirmation (--quote)", status=3)
    run = runner or (lambda args: subprocess.run(args, capture_output=True, text=True, timeout=60))
    title = markdown.splitlines()[0].lstrip("# ").strip() or "fstar bug"
    result = run(["gh", "issue", "create", "--repo", repo,
                  "--title", title, "--body", markdown, "--label", "bug"])
    if result.returncode != 0:
        raise DomainError("bug_submit_failed", "gh issue create failed",
                          {"output": (result.stderr or result.stdout)[-500:]})
    return {"submitted": True, "url": result.stdout.strip()}


def save(markdown: str, user_root: Path) -> dict:
    directory = user_root / "inbox" / "bugs"
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / ("bug-%s.md" % time.strftime("%Y%m%d-%H%M%S"))
    path.write_text(markdown, encoding="utf-8")
    query = urllib.parse.urlencode({"title": "fstar bug", "body": markdown[:1800]})
    return {"path": str(path),
            "link": "https://github.com/%s/issues/new?%s" % (REPO, query[:1900])}
