"""Read-only git queries used by tasks, phase checks and verification.

Nothing here writes to a repository. Every call has a short timeout and
returns None (or an empty result) when git is missing or the path is not a
working tree, so callers degrade instead of crashing.
"""
from __future__ import annotations

import hashlib
import subprocess
from pathlib import Path
from typing import Iterable, Optional


def git(args: list, cwd: Path, *, timeout: int = 10) -> Optional[str]:
    try:
        result = subprocess.run(["git"] + list(args), cwd=str(cwd), capture_output=True,
                                text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode != 0:
        return None
    return result.stdout


def _has_git(start: Path) -> bool:
    current = Path(start).resolve()
    if current.is_file():
        current = current.parent
    return any((candidate / ".git").exists() for candidate in (current,) + tuple(current.parents))


def repo_info(start: Path) -> Optional[dict]:
    """Branch, worktree root and HEAD commit; a detached HEAD has no branch."""
    start = Path(start)
    if not _has_git(start):
        return None
    commit = (git(["rev-parse", "HEAD"], start) or "").strip()
    if not commit:
        return None
    branch = (git(["rev-parse", "--abbrev-ref", "HEAD"], start) or "").strip()
    toplevel = (git(["rev-parse", "--show-toplevel"], start) or "").strip()
    base = (git(["rev-parse", "--abbrev-ref", "origin/HEAD"], start) or "").strip()
    return {"commit": commit, "branch": "" if branch in ("", "HEAD") else branch,
            "worktree": toplevel, "base": "" if base in ("", "origin/HEAD") else base}


def _excluded(path: str, exclude: Iterable[str]) -> bool:
    return any(path == prefix.rstrip("/") or path.startswith(prefix.rstrip("/") + "/") for prefix in exclude if prefix)


NOISE_NAMES = ("__pycache__", ".DS_Store")
NOISE_SUFFIXES = (".pyc", ".pyo")


def _noise(path: str) -> bool:
    """Generated files (bytecode, Finder metadata) are not work to commit."""
    parts = path.split("/")
    return any(part in NOISE_NAMES for part in parts) or path.endswith(NOISE_SUFFIXES)


def dirty_paths(root: Path, *, exclude: Iterable[str] = ()) -> list:
    """Paths with uncommitted changes (modified, staged, untracked), repo-relative."""
    out = git(["status", "--porcelain", "-z", "--untracked-files=all"], root)
    if out is None:
        return []
    paths, parts, index = [], out.split("\0"), 0
    while index < len(parts):
        entry = parts[index]
        index += 1
        if len(entry) < 4:
            continue
        status, path = entry[:2], entry[3:]
        if "R" in status or "C" in status:
            index += 1  # rename/copy carries the original path next
        if not _excluded(path, exclude) and not _noise(path):
            paths.append(path)
    return sorted(set(paths))


def changed_since(root: Path, base: str, *, exclude: Iterable[str] = ()) -> list:
    """Files that differ from ``base`` in the working tree, plus untracked files."""
    tracked = git(["diff", "--name-only", base], root) or ""
    untracked = git(["ls-files", "--others", "--exclude-standard"], root) or ""
    names = {line for line in (tracked + untracked).splitlines() if line}
    return sorted(name for name in names if not _excluded(name, exclude))


def content_digest(root: Path, base: str, *, exclude: Iterable[str] = ()) -> str:
    """Digest of working-tree content changed since ``base``.

    Committing those files later does not change the digest, so a check made
    after the commit plan still recognises the verified content.
    """
    digest = hashlib.sha256()
    for name in changed_since(root, base, exclude=exclude):
        digest.update(name.encode("utf-8") + b"\0")
        path = Path(root) / name
        if path.is_file() and not path.is_symlink():
            digest.update(hashlib.sha256(path.read_bytes()).digest())
        else:
            digest.update(b"<absent>")
    return digest.hexdigest()


def relative_inside(path: Path, root: Path) -> Optional[str]:
    """``path`` relative to ``root`` when it is inside it, else None."""
    try:
        return str(Path(path).resolve().relative_to(Path(root).resolve()))
    except ValueError:
        return None
