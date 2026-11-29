"""Read-only host registration shapes for the four semantic hooks.

``fstar hook plan --host claude|codex`` outputs the registration entries this
package would need on that host. It never writes host settings: the actual
append/dedup/uninstall belongs to package-install (child design §7). Every
entry carries the exact fields needed for append-with-dedup (dedup key =
event + command) and for precise removal of only fstar's own entries.

Host event names below are implementation-time verified facts where marked;
unverified payload assumptions keep ``to_verify`` flags and the hook logic
itself runs identically at dispatch/recovery/command boundaries when a host
event is unavailable (see hooks.HOST_EVENT_MAP).
"""
from __future__ import annotations

from pathlib import Path
from typing import Dict, Tuple

from ..core.models import DomainError

HOOK_SEMANTICS = ("session-context", "worker-context", "worker-result", "doc-change", "prompt-context")

# The command line the host would execute for each semantic hook. The
# installed launcher (bin/fstar-hook.cjs) is what package-install actually
# registers (installer._hook_command); the ``fstar hook <name>`` CLI entry is
# the same code path the boundary fallback uses, so host-event and fallback
# execution cannot diverge. The launcher path is resolved from this package's
# real location (npm bin symlink compatible); when the launcher file is not
# present next to the package (source checkout without bin/), the plan keeps
# the interpreter form and says so — it never claims an installed launcher
# that does not exist on disk.
def _launcher_command(semantic: str) -> Tuple[str, bool]:
    launcher = Path(__file__).resolve().parents[3] / "bin" / "fstar-hook.cjs"
    # agents/registration.py -> fstar/ -> src/ -> package root: parents[3].
    if launcher.is_file():
        return "%s %s" % (installer_shell_quote(str(launcher)), semantic), True
    return "python3 -m fstar.agents %s" % semantic, False


def installer_shell_quote(value: str) -> str:
    """POSIX single-quote encoding for the fixed launcher path.

    Same rules as the installer's hook command: the path is a package
    constant, no user text is interpolated, and anything outside the safe set
    is single-quoted.
    """
    if not value:
        return "''"
    if all((char.isascii() and char.isalnum()) or char in "@%+=:,./-_" for char in value) \
            and not value.startswith("-"):
        return value
    return "'" + value.replace("'", "'\\''") + "'"


def _hook_commands() -> Dict[str, Tuple[str, bool]]:
    return {semantic: _launcher_command(semantic) for semantic in HOOK_SEMANTICS}

# Claude Code settings.json shape (verified against Claude Code 2.1.312 and
# the locally registered hooks in this repository's .claude/settings.json):
# {"hooks": {"<EventName>": [{"matcher": ..., "hooks": [{"type": "command",
# "command": ..., "timeout": ...}]}]}}. Entries append to the arrays; dedup
# key = event + command.
CLAUDE_PLAN = [
    {
        "host": "claude",
        "settings_path": "~/.claude/settings.json",
        "location": "hooks.<EventName>[] (append, never overwrite other entries)",
        "dedup_key": "event + command",
        "event": "SessionStart",
        "semantic": "session-context",
        "matchers": ["startup", "clear", "compact"],
        "hooks": [{"type": "command", "command": "@@session-context@@", "timeout": 30}],
        "owned_by": "fstar",
        "verified": True,
        "to_verify": [],
    },
    {
        "host": "claude",
        "settings_path": "~/.claude/settings.json",
        "location": "hooks.<EventName>[] (append, never overwrite other entries)",
        "dedup_key": "event + command",
        "event": "PreToolUse",
        "semantic": "worker-context",
        "matchers": ["Task", "Agent"],
        "hooks": [{"type": "command", "command": "@@worker-context@@", "timeout": 30}],
        "owned_by": "fstar",
        "verified": True,
        "to_verify": [],
    },
    {
        "host": "claude",
        "settings_path": "~/.claude/settings.json",
        "location": "hooks.<EventName>[] (append, never overwrite other entries)",
        "dedup_key": "event + command",
        "event": "SubagentStop",
        "semantic": "worker-result",
        "matchers": [],
        "hooks": [{"type": "command", "command": "@@worker-result@@", "timeout": 30}],
        "owned_by": "fstar",
        "verified": True,
        "to_verify": [
            "SubagentStop payload does not carry the dispatch result message; the "
            "runtime-dispatch recovery boundary remains the primary worker-result caller",
        ],
    },
    {
        "host": "claude",
        "settings_path": "~/.claude/settings.json",
        "location": "hooks.<EventName>[] (append, never overwrite other entries)",
        "dedup_key": "event + command",
        "event": "PostToolUse",
        "semantic": "doc-change",
        "matchers": ["Edit", "Write"],
        "hooks": [{"type": "command", "command": "@@doc-change@@", "timeout": 30}],
        "owned_by": "fstar",
        "verified": True,
        "to_verify": [],
    },
    {
        "host": "claude",
        "settings_path": "~/.claude/settings.json",
        "location": "hooks.<EventName>[] (append, never overwrite other entries)",
        "dedup_key": "event + command",
        "event": "UserPromptSubmit",
        "semantic": "prompt-context",
        "matchers": [],
        "hooks": [{"type": "command", "command": "@@prompt-context@@", "timeout": 15}],
        "owned_by": "fstar",
        "verified": True,
        "to_verify": [],
    },
]

# Codex shape (verified live 2026-11-05 against a real Codex session with
# project .codex/hooks.json hooks trusted in the TUI: project registrations
# use .codex/hooks.json with PascalCase keys mirroring Claude's shape; all
# four events fired with exit code 0. Observed snake_case payload keys:
# SessionStart adds turn_id/transcript_path/model/permission_mode/source;
# SubagentStart adds turn_id/transcript_path/model/permission_mode/agent_id/
# agent_type (a bare agent_type like "default" is not an fstar role, so
# role mapping correctly stays out of another product's sub-agents);
# SubagentStop adds turn_id/transcript_path/agent_transcript_path/model/
# permission_mode/stop_hook_active/agent_id/agent_type AND
# last_assistant_message (so the worker result message IS observable);
# PostToolUse adds turn_id/transcript_path/model/permission_mode/tool_name/
# tool_input/tool_response/tool_use_id, where apply_patch/Bash carry
# tool_input.command rather than a file_path key).
#
# User-level scope verified 2026-11-20 on this machine: ~/.codex/hooks.json
# is a real user-level hooks layer (codex-cli 0.167.0). It carries the same
# PascalCase keys as the project file, and the TUI trust review recorded
# trusted_hash entries for it in config.toml [hooks.state] and the hooks
# fired. Unattended install can write the file but cannot complete that
# first interactive trust review — the installer reports this honestly and
# the user activates the entries in the Codex TUI once.
#
# userPromptSubmit casing verified 2026-11-20 from two independent
# read-only sources on this machine:
#  (1) the installed codex-cli 0.167.0 native binary carries both
#      "user_prompt_submit" (internal/snake payload id) and
#      "userPromptSubmit" (camelCase in the same enum string as
#      sessionStart/subagentStart/subagentStop/postToolUse);
#  (2) a real project hooks.json on this machine
#      (…/kincare-ai/.codex/hooks.json) registers the key "UserPromptSubmit"
#      in PascalCase, and Codex recorded a trusted_hash for it in
#      config.toml [hooks.state] — the host parsed and trusted that key.
# The settings key here is therefore UserPromptSubmit (PascalCase, matching
# the other four events) with schema_event userPromptSubmit. "verified" still
# means the schema was observed, not that the host guarantees a live
# invocation; the fallback stays.
CODEX_PLAN = [
    {
        "host": "codex",
        "settings_path": "~/.codex/hooks.json",
        "location": "hooks.<EventName>[] (append, never overwrite other entries)",
        "dedup_key": "event + command",
        "event": "SessionStart",
        "semantic": "session-context",
        "schema_event": "sessionStart",
        "matchers": [],
        "hooks": [{"type": "command", "command": "@@session-context@@", "timeout": 30}],
        "owned_by": "fstar",
        "verified": True,
        "to_verify": [],
        "fallback": "fstar hook session-context invoked manually or by the entry skill",
    },
    {
        "host": "codex",
        "settings_path": "~/.codex/hooks.json",
        "location": "hooks.<EventName>[] (append, never overwrite other entries)",
        "dedup_key": "event + command",
        "event": "SubagentStart",
        "semantic": "worker-context",
        "schema_event": "subagentStart",
        "matchers": [],
        "hooks": [{"type": "command", "command": "@@worker-context@@", "timeout": 30}],
        "owned_by": "fstar",
        "verified": True,
        "to_verify": [],
        "fallback": "runtime-dispatch dispatch wrapper invokes the same worker-context entry",
    },
    {
        "host": "codex",
        "settings_path": "~/.codex/hooks.json",
        "location": "hooks.<EventName>[] (append, never overwrite other entries)",
        "dedup_key": "event + command",
        "event": "SubagentStop",
        "semantic": "worker-result",
        "schema_event": "subagentStop",
        "matchers": [],
        "hooks": [{"type": "command", "command": "@@worker-result@@", "timeout": 30}],
        "owned_by": "fstar",
        "verified": True,
        "to_verify": [],
        "fallback": "runtime-dispatch recovery boundary invokes the same worker-result entry",
    },
    {
        "host": "codex",
        "settings_path": "~/.codex/hooks.json",
        "location": "hooks.<EventName>[] (append, never overwrite other entries)",
        "dedup_key": "event + command",
        "event": "PostToolUse",
        "semantic": "doc-change",
        "schema_event": "postToolUse",
        "matchers": [],
        "hooks": [{"type": "command", "command": "@@doc-change@@", "timeout": 30}],
        "owned_by": "fstar",
        "verified": True,
        "to_verify": [],
        "fallback": "fstar evidence invalidate plus core read-boundary recalculation (already implemented in core)",
    },
    {
        "host": "codex",
        "settings_path": "~/.codex/hooks.json",
        "location": "hooks.<EventName>[] (append, never overwrite other entries)",
        "dedup_key": "event + command",
        "event": "UserPromptSubmit",
        "semantic": "prompt-context",
        "schema_event": "userPromptSubmit",
        "matchers": [],
        "hooks": [{"type": "command", "command": "@@prompt-context@@", "timeout": 15}],
        "owned_by": "fstar",
        "verified": True,
        "to_verify": [],
        "fallback": "fstar hook prompt-context invoked manually",
    },
]

# ---------------------------------------------------------------------------
# Host capability matrix (R-001/D-001)
#
# Single declared source of truth for what each supported host can carry.
# Every cell states supported / unsupported / unverified plus the concrete
# location and the evidence note; the installer executes from it, doctor
# reports from it, and nothing outside the matrix is ever attempted. An
# unknown host is an explicit error, never a guess. Values marked unverified
# must never be reported as guaranteed — the wording rules are enforced in
# the doctor/installer reporting layer.


def _hooks_cell(entries, scope: str, notes: str, settings_file: str,
                how_to_verify: str = "") -> dict:
    events = {}
    for entry in entries:
        events[entry["semantic"]] = {
            "event": entry["event"],
            "status": "supported" if entry.get("verified") else "unverified",
            "to_verify": list(entry.get("to_verify") or []),
        }
    cell = {"status": "supported", "scope": scope, "settings_file": settings_file,
            "events": events, "note": notes}
    if how_to_verify:
        cell["how_to_verify"] = how_to_verify
    return cell


HOST_CAPABILITIES = {
    "claude": {
        "hooks": _hooks_cell(
            CLAUDE_PLAN,
            "user-level ~/.claude/settings.json (hooks.<EventName>[])",
            "settings shape verified against Claude Code 2.1.312/2.1.316 and this "
            "repository's live registration; verified means the schema was observed, "
            "not that the host guarantees a live invocation.",
            "settings.json",
            "start a Claude Code session and check that the hook wrote its breadcrumb "
            "into the project data root",
        ),
        "skills": {
            "status": "supported",
            "location": "~/.claude/skills/fstar-<name>/SKILL.md",
            "note": "native channel; always written, because manual /fstar-* slash commands "
                    "are supplied only by the host's native skills directory. A Magpie library "
                    "hand-over is an additional distribution, never a replacement",
            "how_to_verify": "list the host's skills and check that the fstar entry points "
                             "at the installed SKILL.md",
        },
        "agents": {
            "status": "supported",
            "location": "~/.claude/agents/fstar-<role>.md",
            "note": "Claude subagent definitions carry fstar role cards",
            "how_to_verify": "list the host's subagent definitions and check that the fstar "
                             "role cards are there",
        },
        "instructions": {
            "status": "unsupported",
            "note": "no per-host instructions file; the Magpie library instructions "
                    "channel is the shared entry when Magpie is present",
        },
    },
    "codex": {
        "hooks": _hooks_cell(
            CODEX_PLAN,
            "user-level ~/.codex/hooks.json ($CODEX_HOME/hooks.json); the host also "
            "honors per-project <project>/.codex/hooks.json",
            "Live-verified 2026-11-20 on this machine: ~/.codex/hooks.json carries the "
            "four fstar hooks with PascalCase keys (PreToolUse/PostToolUse/SessionStart/"
            "SubagentStop) and they run after the interactive TUI trust review "
            "(config.toml [hooks.state] trusted_hash). Unattended install writes the "
            "file but Codex does not RUN an untrusted hook: first activation requires "
            "the trust review in the Codex TUI. verified means the schema was "
            "observed, not that the host guarantees a live invocation.",
            "hooks.json",
            "approve the entries once in the Codex TUI; the host then records "
            "trusted_hash entries in ~/.codex/config.toml and fires the hooks",
        ),
        "skills": {
            "status": "supported",
            "location": "~/.codex/skills/fstar-<name>/SKILL.md ($CODEX_HOME/skills)",
            "note": "verified from the codex-cli 0.167.0 binary: skills are discovered "
                    "in $CODEX_HOME/skills (~/.codex/skills when CODEX_HOME is unset); "
                    "always written; a Magpie library hand-over is additional, never a replacement",
            "how_to_verify": "put the skill directory under $CODEX_HOME/skills and check "
                             "that the host lists it",
        },
        "agents": {
            "status": "unsupported",
            "note": "not applicable: Codex's agents are coding tools, not fstar role "
                    "definitions; fstar role cards stay in fstar's own dispatch "
                    "protocol (magpie.py evidence).",
            "how_to_verify": "not applicable; the capability is explicitly out of scope",
        },
        "instructions": {
            "status": "unsupported",
            "note": "no per-host instructions file; the Magpie library instructions "
                    "channel is the shared entry when Magpie is present",
        },
    },
}


def capabilities(host: str) -> dict:
    """The declared capability cells for one host. Pure data, no I/O."""
    if host not in HOST_CAPABILITIES:
        raise DomainError("unknown_host", "Unknown host for capability matrix",
                          {"host": host, "hosts": sorted(HOST_CAPABILITIES)})
    return {"host": host, "capabilities": HOST_CAPABILITIES[host]}


PLANS: Dict[str, list] = {"claude": CLAUDE_PLAN, "codex": CODEX_PLAN}

_LAUNCHER_NOTE = ("command references the packaged bin/fstar-hook.cjs launcher, "
                  "the same executable package-install registers")
_INTERPRETER_NOTE = ("bin/fstar-hook.cjs is not present beside this package; the "
                     "interpreter form is shown. The npm package install registers "
                     "the packaged launcher instead.")


def _resolve_entry(entry: dict, commands: Dict[str, Tuple[str, bool]]) -> dict:
    """Materialize one plan entry with its real command and honest evidence.

    ``verified`` keeps its implementation-time meaning: the host settings
    shape/event name was observed (observed-schema), never that the host
    delivered a live hook invocation. ``launcher_installed`` reports whether
    the referenced launcher file actually exists on disk.
    """
    resolved = dict(entry)
    hooks = []
    for hook in entry.get("hooks", []):
        hook = dict(hook)
        semantic = hook["command"].strip("@")
        command, installed = commands[semantic]
        hook["command"] = command
        hook["launcher_installed"] = installed
        hook["evidence"] = "observed-schema" if entry.get("verified") else "unverified-schema"
        hooks.append(hook)
    resolved["hooks"] = hooks
    resolved["launcher_note"] = _LAUNCHER_NOTE if all(
        hook["launcher_installed"] for hook in hooks) else _INTERPRETER_NOTE
    return resolved


def plan(host: str) -> dict:
    """Read-only registration shapes for one host. Never writes settings."""
    if host not in PLANS:
        raise DomainError("unknown_host", "Unknown host for hook registration plan", {"host": host, "hosts": sorted(PLANS)})
    commands = _hook_commands()
    entries = [_resolve_entry(entry, commands) for entry in PLANS[host]]
    return {
        "host": host,
        "read_only": True,
        "written_by": "package-install",
        "dedup_key": "event + command",
        "uninstall": ("package-install removes only entries recorded in its own install "
                      "manifest that still match the recorded baseline (full event+matcher+"
                      "command+options value); user and unknown entries are never touched. "
                      "This plan itself never writes or removes settings."),
        "entries": entries,
    }
