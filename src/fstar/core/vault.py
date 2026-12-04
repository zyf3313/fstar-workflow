"""Move the user knowledge library between machines (design 5.13, C-088, C-151).

export/import use a zip archive of the library; sync uses git when the
library is a repository. runtime/ never leaves the machine; inbox/ is
excluded from sync by default because it holds raw conversation quotes.
"""
from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path
from typing import Callable, List, Optional

from .models import DomainError

INCLUDE = ("knowledge", "inbox", "plugins", "index.md")
SYNC_IGNORE = ("runtime/", "inbox/", "*.tmp")


def _files(user_root: Path) -> List[Path]:
    found = []
    for name in INCLUDE:
        path = user_root / name
        if path.is_file():
            found.append(path)
        elif path.is_dir():
            found += [p for p in sorted(path.rglob("*")) if p.is_file() and not p.is_symlink() and not p.name.endswith(".tmp")]
    return found


def export(user_root: Path, target: Path) -> dict:
    files = _files(user_root)
    target.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in files:
            archive.write(path, str(path.relative_to(user_root)))
        archive.writestr("fstar-vault.json", json.dumps({"schema": "fstar.vault.v1", "files": len(files)}))
    return {"path": str(target), "files": len(files)}


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def plan_import(user_root: Path, source: Path) -> dict:
    """Unpack to a temporary directory and compare; nothing is written yet."""
    if not zipfile.is_zipfile(source):
        raise DomainError("vault_invalid", "Not a vault archive", {"path": str(source)})
    staging = Path(tempfile.mkdtemp(prefix="fstar-vault-"))
    with zipfile.ZipFile(source) as archive:
        for member in archive.namelist():
            parts = Path(member).parts
            if Path(member).is_absolute() or ".." in parts or (parts and parts[0] not in INCLUDE + ("fstar-vault.json",)):
                shutil.rmtree(staging, ignore_errors=True)
                raise DomainError("vault_unsafe", "The archive contains a path outside the library", {"member": member})
        archive.extractall(staging)
    new, same, conflicts = [], [], []
    for path in sorted(staging.rglob("*")):
        if not path.is_file() or path.name == "fstar-vault.json":
            continue
        relative = path.relative_to(staging)
        local = user_root / relative
        if not local.exists():
            new.append(str(relative))
        elif _digest(local) == _digest(path):
            same.append(str(relative))
        else:
            conflicts.append(str(relative))
    return {"staging": str(staging), "new": new, "same": same, "conflicts": conflicts}


def apply_import(user_root: Path, plan: dict, *, decisions: Optional[dict] = None) -> dict:
    """Copy new files; a conflict needs a decision: keep (local) or take (archive)."""
    decisions = decisions or {}
    undecided = [c for c in plan["conflicts"] if decisions.get(c) not in ("keep", "take")]
    if undecided:
        raise DomainError("vault_conflicts", "Decide each conflict before importing", {"conflicts": undecided}, status=3)
    staging = Path(plan["staging"])
    written = []
    for relative in plan["new"] + [c for c in plan["conflicts"] if decisions[c] == "take"]:
        target = user_root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(staging / relative, target)
        written.append(relative)
    shutil.rmtree(staging, ignore_errors=True)
    return {"written": written}


def _git(args: list, cwd: Path) -> subprocess.CompletedProcess:
    return subprocess.run(["git"] + args, cwd=str(cwd), capture_output=True, text=True, timeout=120)


def ensure_ignore(user_root: Path) -> None:
    path = user_root / ".gitignore"
    existing = path.read_text(encoding="utf-8").splitlines() if path.is_file() else []
    missing = [line for line in SYNC_IGNORE if line not in existing]
    if missing:
        path.write_text("\n".join(existing + missing) + "\n", encoding="utf-8")


def sync_plan(user_root: Path) -> dict:
    if not (user_root / ".git").exists():
        raise DomainError("vault_not_git", "The library is not a git repository; clone one with `fstar import <url>` first", status=3)
    ensure_ignore(user_root)
    status = _git(["status", "--porcelain", "--untracked-files=all"], user_root)
    files = [line[3:] for line in status.stdout.splitlines() if line]
    first = _git(["rev-parse", "--verify", "@{u}"], user_root).returncode != 0
    remote = _git(["remote", "get-url", "origin"], user_root).stdout.strip()
    return {"files": files, "first_sync": first, "remote": remote}


def check_private(remote: str, runner: Optional[Callable[[list], subprocess.CompletedProcess]] = None) -> Optional[bool]:
    """True/False when gh can tell; None when it cannot (caller warns)."""
    if "github.com" not in remote:
        return None
    slug = remote.rstrip("/")
    if slug.endswith(".git"):
        slug = slug[:-4]
    slug = slug.split("github.com")[-1].lstrip(":/")
    run = runner or (lambda args: subprocess.run(args, capture_output=True, text=True, timeout=30))
    try:
        result = run(["gh", "repo", "view", slug, "--json", "isPrivate", "-q", ".isPrivate"])
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode != 0:
        return None
    return result.stdout.strip() == "true"


def sync(user_root: Path, *, confirmed: bool, private: Optional[bool]) -> dict:
    plan = sync_plan(user_root)
    if private is False:
        raise DomainError("vault_public_repo", "The library repository is public; make it private before syncing", status=3)
    if plan["first_sync"] and not confirmed:
        raise DomainError("vault_first_sync", "First sync: show the files to the user and rerun with --yes",
                          {"files": plan["files"], "remote": plan["remote"]}, status=3)
    if plan["files"]:
        _git(["add", "-A"], user_root)
        commit = _git(["commit", "-q", "-m", "fstar sync"], user_root)
        if commit.returncode != 0:
            raise DomainError("vault_commit_failed",
                              "git commit failed in the library; set git user.name and user.email, then retry",
                              {"output": (commit.stderr or commit.stdout)[-1000:]})
    pull = _git(["pull", "--rebase", "--autostash"], user_root) if not plan["first_sync"] else None
    if pull is not None and pull.returncode != 0:
        raise DomainError("vault_pull_failed", "git pull failed; resolve it in the library directory", {"output": pull.stderr[-1000:]})
    push = _git(["push", "-u", "origin", "HEAD"], user_root)
    if push.returncode != 0:
        raise DomainError("vault_push_failed", "git push failed", {"output": push.stderr[-1000:]})
    return {"synced": True, "files": plan["files"], "private": private}
