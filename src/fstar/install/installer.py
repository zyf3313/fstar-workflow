"""Install, update, uninstall and doctor for 0.15 (design 5.22, 11.2).

Every host write is previewed first, confirmed by the user, and journaled:
an ownership manifest records the sha256 of each installed file so update
removes only what fstar installed and the user never modified. The 0.14
Magpie hand-over is gone; legacy resources are cleaned once, in update.
"""
from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path
from typing import Optional

from .. import CLI_VERSION
from ..agents import HOOK_NAMES
from ..core.models import DomainError
from ..skills.registry import ROLES, SKILLS, validate_resources

PACKAGE = Path(__file__).resolve().parent.parent
SUPPORTED_HOSTS = ("claude", "codex")
HOOK_EVENTS = {"session-context": "SessionStart", "prompt-context": "UserPromptSubmit",
               "pre-tool": "PreToolUse", "worker-result": "SubagentStop", "turn-end": "Stop"}
MANAGED_BEGIN = "<!-- fstar:begin -->"
MANAGED_END = "<!-- fstar:end -->"
MANAGED_TEXT = """
## fstar 工作流

任务先选模式：`fstar mode discuss|quick|fix|full`。状态、阶段与下一步以注入的
`<fstar-state>` 块为准；命令细节看手册：`~/.fstar/manual/commands.md`。
不使用工作流时忽略即可。
"""
MANIFEST_NAME = "install-manifest.json"
LEGACY_SKILLS = ("fstar-continue", "fstar-debug", "fstar-execute", "fstar-help",
                 "fstar-init", "fstar-learn", "fstar-check")
LEGACY_AGENTS = ("fstar-editor.md", "fstar-learn.md", "fstar-steward.md")


def _digest(path: Path) -> str:
    """sha256 of a file, or of a directory tree (skills are directories)."""
    if path.is_dir():
        return _digest_tree(path)
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _copy(source: Path, target: Path) -> None:
    """Copy a role-card file or a whole skill directory onto ``target``."""
    if source.is_dir():
        if target.exists() and not target.is_dir():
            target.unlink()
        shutil.copytree(source, target, dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    else:
        if target.is_dir():
            shutil.rmtree(target)
        shutil.copy2(source, target)


class Roots:
    """Where host files live for this invocation."""

    def __init__(self, project_root: Optional[Path], user_level: bool, user_home: Path):
        self.project_root = project_root
        self.user_home = user_home
        base = (user_home.parent / ".claude") if user_level else (
            (project_root / ".claude") if project_root else (user_home.parent / ".claude"))
        self.claude = base
        self.settings = base / "settings.json"
        self.skills = base / "skills"
        self.agents = base / "agents"
        self.host_file = (project_root / "CLAUDE.md") if (project_root and not user_level) else (base.parent / "CLAUDE.md")

    def manifest_path(self) -> Path:
        return self.claude / MANIFEST_NAME

    def read_manifest(self) -> dict:
        try:
            data = json.loads(self.manifest_path().read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {"files": {}}
        except (OSError, ValueError):
            return {"files": {}}

    def write_manifest(self, manifest: dict) -> None:
        self.manifest_path().parent.mkdir(parents=True, exist_ok=True)
        self.manifest_path().write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")


def roots_from_args(args) -> Roots:
    project = Path(getattr(args, "project", None) or Path.cwd()).expanduser().resolve()
    marker = project / ".fstar" / ".schema-version"
    project_root = project if marker.is_file() else None
    user_home = Path(getattr(args, "user_data_root", None) or Path.home() / ".fstar").expanduser().resolve()
    return Roots(project_root, bool(getattr(args, "user_level", False)), user_home)


# --- resources -----------------------------------------------------------------

def _resource_files() -> list:
    """(target_relative_path, source_path) for the 6 skills and 3 role cards."""
    items = []
    for name in SKILLS:
        directory = PACKAGE / "skills" / "resources" / ("fstar-%s" % name)
        items.append((Path("skills") / ("fstar-%s" % name), directory))
    for name in ROLES:
        source = PACKAGE / "agents" / "resources" / ("fstar-%s.md" % name)
        items.append((Path("agents") / ("fstar-%s.md" % name), source))
    return items


def _plan_resources(roots: Roots, *, remove: bool = False) -> dict:
    manifest = roots.read_manifest()
    created, kept, modified, removed, missing_source = [], [], [], [], []
    for relative, source in _resource_files():
        target = roots.claude / relative
        if remove:
            if not target.exists():
                continue
            owned = manifest["files"].get(str(relative))
            if owned is None or _digest(target) != owned:
                modified.append(str(relative))
            else:
                removed.append(str(relative))
            continue
        if not source.exists():
            missing_source.append(str(source))
        elif not target.exists():
            created.append(str(relative))
        elif _digest(target) == _digest(source):
            kept.append(str(relative))
        else:
            modified.append(str(relative))
    mode = "remove" if remove else "install"
    return {"created": created, "kept": kept, "modified": modified,
            "removed": removed, "missing_source": missing_source, "mode": mode}


def _apply_resources(roots: Roots, plan: dict) -> None:
    manifest = roots.read_manifest()
    if plan.get("mode") == "remove":
        for relative in plan["removed"]:
            target = roots.claude / relative
            if target.is_dir():
                shutil.rmtree(target)
            elif target.exists():
                target.unlink()
            manifest["files"].pop(str(relative), None)
        manifest["version"] = CLI_VERSION
        roots.write_manifest(manifest)
        return
    for relative, source in _resource_files():
        target = roots.claude / relative
        if str(relative) in plan["modified"] and not plan.get("overwrite"):
            continue  # never overwrite a user-modified file silently
        target.parent.mkdir(parents=True, exist_ok=True)
        _copy(source, target)
        manifest["files"][str(relative)] = _digest(target)
    for relative in plan["removed"]:
        target = roots.claude / relative
        if target.is_dir():
            shutil.rmtree(target)
        elif target.exists():
            target.unlink()
        manifest["files"].pop(str(relative), None)
    manifest["version"] = CLI_VERSION
    roots.write_manifest(manifest)


# --- hooks ----------------------------------------------------------------------

LAUNCHER = PACKAGE.parent.parent / "bin" / "fstar.cjs"


def hook_command(name: str) -> str:
    if LAUNCHER.is_file():
        return '"%s" hook %s' % (LAUNCHER, name)
    return "fstar hook %s" % name


def _is_fstar_hook(command: str, name: str) -> bool:
    """A current registration for ``name`` on THIS package's launcher."""
    return command.startswith('"%s" hook %s' % (LAUNCHER, name))


def _stale_fstar_hooks(hooks: dict) -> int:
    """Registrations that point at another fstar launcher (an upgrade)."""
    stale = 0
    for event in list(hooks):
        kept = []
        for matcher in hooks[event] or []:
            commands = [h.get("command", "") for h in matcher.get("hooks", [])]
            if any(_looks_like_fstar_hook(c) and not any(_is_fstar_hook(c, _hook_name_of(c))
                                                        for c in commands) for c in commands):
                stale += 1
                continue
            kept.append(matcher)
        hooks[event] = kept
    return stale


def _looks_like_fstar_hook(command: str) -> bool:
    return " hook " in command and "fstar" in command and "fstar-hook.cjs" not in command


def _hook_name_of(command: str) -> str:
    return command.rsplit(" hook ", 1)[1].strip() if " hook " in command else ""


def plan_hooks(roots: Roots) -> dict:
    try:
        settings = json.loads(roots.settings.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        settings = {}
    hooks = settings.get("hooks") or {}
    wanted, present = {}, {}
    for name, event in HOOK_EVENTS.items():
        entries = hooks.get(event) or []
        commands = [h.get("command", "") for m in entries for h in m.get("hooks", [])]
        present[event] = any(_is_fstar_hook(c, name) for c in commands)
        wanted[event] = hook_command(name)
    return {"settings": str(roots.settings), "wanted": wanted, "present": present,
            "registered": all(present.values())}


LEGACY_HOOK_MARKER = "fstar-hook.cjs"


def _strip_legacy_hooks(settings: dict) -> int:
    """Drop 0.14 registrations (they call bin/fstar-hook.cjs); returns the count."""
    removed = 0
    hooks = settings.get("hooks") or {}
    for event in list(hooks):
        kept = []
        for matcher in hooks[event] or []:
            commands = [h.get("command", "") for h in matcher.get("hooks", [])]
            if any(LEGACY_HOOK_MARKER in c for c in commands):
                removed += 1
            else:
                kept.append(matcher)
        hooks[event] = kept
    return removed


def legacy_hook_count(path: Path) -> int:
    try:
        settings = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return 0
    return _strip_legacy_hooks(settings)


def remove_legacy_hooks(path: Path) -> int:
    """Remove 0.14 registrations from one settings file, keeping everything else."""
    try:
        settings = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return 0
    removed = _strip_legacy_hooks(settings)
    if removed:
        path.write_text(json.dumps(settings, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return removed


def _apply_hooks(roots: Roots) -> None:
    roots.settings.parent.mkdir(parents=True, exist_ok=True)
    try:
        settings = json.loads(roots.settings.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        settings = {}
    _strip_legacy_hooks(settings)
    hooks = settings.setdefault("hooks", {})
    _stale_fstar_hooks(hooks)  # an older install's launcher path is replaced
    for name, event in HOOK_EVENTS.items():
        entries = hooks.setdefault(event, [])
        commands = [h.get("command", "") for m in entries for h in m.get("hooks", [])]
        if not any(_is_fstar_hook(c, name) for c in commands):
            entries.append({"hooks": [{"type": "command", "command": hook_command(name)}]})
    roots.settings.write_text(json.dumps(settings, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _remove_hooks(roots: Roots) -> None:
    try:
        settings = json.loads(roots.settings.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    hooks = settings.get("hooks") or {}
    changed = False
    for name, event in HOOK_EVENTS.items():
        entries = hooks.get(event) or []
        kept = [m for m in entries
                if not any(_is_fstar_hook(h.get("command", ""), name) for h in m.get("hooks", []))]
        if kept != entries:
            hooks[event] = kept
            changed = True
    if changed:
        roots.settings.write_text(json.dumps(settings, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


# --- managed block ----------------------------------------------------------------

def _replace_managed(text: str, block: str) -> str:
    if MANAGED_BEGIN in text and MANAGED_END in text:
        before, rest = text.split(MANAGED_BEGIN, 1)
        _, after = rest.split(MANAGED_END, 1)
        return before + MANAGED_BEGIN + block + MANAGED_END + after
    return (text.rstrip("\n") + "\n\n" if text.strip() else "") + MANAGED_BEGIN + block + MANAGED_END + "\n"


def _remove_managed(text: str) -> str:
    if MANAGED_BEGIN in text and MANAGED_END in text:
        before, rest = text.split(MANAGED_BEGIN, 1)
        _, after = rest.split(MANAGED_END, 1)
        return (before.rstrip("\n") + "\n" if before.strip() else "") + after.lstrip("\n")
    return text


def plan_managed(roots: Roots) -> dict:
    return {"host_file": str(roots.host_file), "exists": roots.host_file.is_file(),
            "present": roots.host_file.is_file() and MANAGED_BEGIN in roots.host_file.read_text(encoding="utf-8")}


def _apply_managed(roots: Roots, *, remove: bool = False) -> None:
    text = roots.host_file.read_text(encoding="utf-8") if roots.host_file.is_file() else ""
    updated = _remove_managed(text) if remove else _replace_managed(text, MANAGED_TEXT)
    if updated == text:
        return
    if remove and not updated.strip():
        # Only the managed block was there: remove the file instead of
        # leaving an empty one behind.
        roots.host_file.unlink()
        return
    roots.host_file.parent.mkdir(parents=True, exist_ok=True)
    roots.host_file.write_text(updated, encoding="utf-8")


# --- manual ------------------------------------------------------------------------

MANUAL_FILES = ("index", "commands", "phases", "modes", "tasks", "knowledge", "plugins", "init")


def manual_dir(user_home: Path) -> Path:
    return user_home / "manual"


def generate_manual(user_home: Path) -> dict:
    from .manual import render_all
    written = render_all(manual_dir(user_home))
    return {"written": [str(p) for p in written]}


# --- doctor --------------------------------------------------------------------------

def doctor(roots: Roots) -> dict:
    problems = validate_resources(PACKAGE)
    hooks = plan_hooks(roots)
    report = {"version": CLI_VERSION,
              "resources": {"bundled_problems": problems,
                            "installed": _plan_resources(roots)},
              "hooks": hooks,
              "manual": (manual_dir(roots.user_home) / "commands.md").is_file(),
              "managed_block": plan_managed(roots),
              "degraded": []}
    if not hooks["registered"]:
        report["degraded"].append("hooks not fully registered: %s" %
                                  [e for e, ok in hooks["present"].items() if not ok])
    if problems:
        report["degraded"].append("bundled resources invalid")
    return report


# --- commands --------------------------------------------------------------------------

def install(roots: Roots, *, hosts, dry_run: bool = False, nesting: bool = False) -> dict:
    plan = {"resources": _plan_resources(roots),
            "hooks": plan_hooks(roots), "managed": plan_managed(roots),
            "hosts": [h for h in hosts if h in SUPPORTED_HOSTS] or ["claude"]}
    if dry_run:
        return {"dry_run": True, **plan}
    if "claude" in plan["hosts"]:
        _apply_resources(roots, plan["resources"])
        _apply_hooks(roots)
        _apply_managed(roots)
    else:  # codex-only: no hook surface, managed block in AGENTS.md
        roots.host_file = roots.host_file.parent / "AGENTS.md"
        _apply_managed(roots)
    manual = generate_manual(roots.user_home)
    result = {"installed": True, "hosts": plan["hosts"], "manual": manual}
    if nesting and roots.project_root is not None:
        config = roots.project_root / ".fstar" / "config.yaml"
        try:
            current = config.read_text(encoding="utf-8") if config.is_file() else ""
            if "nested_agents" not in current:
                config.write_text(current.rstrip("\n") + "\nnested_agents: \"off\"\n", encoding="utf-8")
            result["nesting"] = "off"
        except OSError as exc:
            result["nesting"] = "write_failed: %s" % exc
    return result


def update(roots: Roots, *, dry_run: bool = False) -> dict:
    plan = {"resources": _plan_resources(roots), "hooks": plan_hooks(roots),
            "managed": plan_managed(roots)}
    legacy = _legacy_cleanup_plan(roots)
    user_settings = roots.user_home.parent / ".claude" / "settings.json"
    legacy["hooks"] = {str(path): legacy_hook_count(path)
                       for path in {roots.settings, user_settings} if path.is_file()}
    if dry_run:
        return {"dry_run": True, **plan, "legacy_cleanup": legacy}
    _apply_resources(roots, {**plan["resources"], "overwrite": False})
    _apply_hooks(roots)
    _apply_managed(roots)
    _legacy_cleanup_apply(roots, legacy)
    if user_settings != roots.settings:
        remove_legacy_hooks(user_settings)
    return {"updated": True, "legacy_cleanup": legacy}


def _legacy_cleanup_plan(roots: Roots) -> dict:
    """0.14 leftovers: remove only unmodified fstar-owned files (A-029)."""
    manifest = roots.read_manifest()
    removable, modified = [], []
    for name in LEGACY_SKILLS:
        target = roots.skills / name
        if not target.exists():
            continue
        owned = manifest["files"].get("skills/%s" % name)
        skill_file = target / "SKILL.md"
        intact = owned is not None and (
            (skill_file.is_file() and _digest(skill_file) == owned) or _digest_tree(target) == owned)
        if intact:
            removable.append(str(target))
        else:
            modified.append(str(target))
    for name in LEGACY_AGENTS:
        target = roots.agents / name
        if not target.exists():
            continue
        owned = manifest["files"].get("agents/%s" % name)
        if owned is not None and _digest(target) == owned:
            removable.append(str(target))
        else:
            modified.append(str(target))
    return {"removable": removable, "kept_modified": modified}


def _digest_tree(directory: Path) -> str:
    digest = hashlib.sha256()
    for path in sorted(directory.rglob("*")):
        if "__pycache__" in path.parts or path.suffix == ".pyc":
            continue
        if path.is_file():
            digest.update(str(path.relative_to(directory)).encode())
            digest.update(path.read_bytes())
    return digest.hexdigest()


def _legacy_cleanup_apply(roots: Roots, legacy: dict) -> None:
    for path in legacy["removable"]:
        target = Path(path)
        if target.is_dir():
            shutil.rmtree(target)
        elif target.exists():
            target.unlink()


def uninstall(roots: Roots, *, dry_run: bool = False) -> dict:
    plan = _plan_resources(roots, remove=True)
    if dry_run:
        return {"dry_run": True, "resources": plan,
                "hooks": plan_hooks(roots), "managed": plan_managed(roots)}
    _apply_resources(roots, plan)
    _remove_hooks(roots)
    _apply_managed(roots, remove=True)
    return {"uninstalled": True, "removed": plan["removed"], "kept_modified": plan["modified"]}


def version_report(roots: Roots) -> dict:
    dev = "dev" in CLI_VERSION
    return {"schema": "fstar.version.v1", "cli": CLI_VERSION, "hooks": list(HOOK_NAMES),
            "skills": list(SKILLS), "roles": list(ROLES),
            "release_readiness": {"release_ready": not dev,
                                  "channel": "next" if dev else "latest"}}


def register_commands(subparsers) -> None:
    from .. import cli as cli_module

    install_parser = subparsers.add_parser("install", help="install resources, hooks, managed block, manual")
    install_parser.add_argument("--host", action="append", choices=list(SUPPORTED_HOSTS), default=[])
    install_parser.add_argument("--user-level", action="store_true")
    install_parser.add_argument("--nesting", action="store_true",
                                help="also turn off nested sub-agents (needs the user's consent)")
    install_parser.add_argument("--dry-run", action="store_true")
    install_parser.set_defaults(**{cli_module.OPTIONAL_HANDLER_ATTR: _handle_install})

    update_parser = subparsers.add_parser("update", help="preview and apply the 0.15 update incl. legacy cleanup")
    update_parser.add_argument("--user-level", action="store_true")
    update_parser.add_argument("--dry-run", action="store_true")
    update_parser.set_defaults(**{cli_module.OPTIONAL_HANDLER_ATTR: _handle_update})

    uninstall_parser = subparsers.add_parser("uninstall", help="remove fstar-installed, unmodified entries")
    uninstall_parser.add_argument("--user-level", action="store_true")
    uninstall_parser.add_argument("--dry-run", action="store_true")
    uninstall_parser.set_defaults(**{cli_module.OPTIONAL_HANDLER_ATTR: _handle_uninstall})

    doctor_parser = subparsers.add_parser("doctor", help="health report incl. degradations")
    doctor_parser.add_argument("--user-level", action="store_true")
    doctor_parser.set_defaults(**{cli_module.OPTIONAL_HANDLER_ATTR: _handle_doctor})

    version_parser = subparsers.add_parser("version", help="cli, hook and resource versions")
    version_parser.add_argument("--user-level", action="store_true")
    version_parser.set_defaults(**{cli_module.OPTIONAL_HANDLER_ATTR: _handle_version})


def _roots(args):
    return roots_from_args(args)


def _handle_install(args):
    roots = _roots(args)
    result = install(roots, hosts=args.host or ["claude"], dry_run=args.dry_run, nesting=args.nesting)
    return result


def _handle_update(args):
    return update(_roots(args), dry_run=args.dry_run)


def _handle_uninstall(args):
    return uninstall(_roots(args), dry_run=args.dry_run)


def _handle_doctor(args):
    return doctor(_roots(args))


def _handle_version(args):
    return version_report(_roots(args))
