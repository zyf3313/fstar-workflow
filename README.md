# fstar-workflow

[![npm version](https://img.shields.io/npm/v/fstar-workflow.svg)](https://www.npmjs.com/package/fstar-workflow)
[![license: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![GitHub](https://img.shields.io/badge/GitHub-zyf3313%2Ffstar--workflow-black)](https://github.com/zyf3313/fstar-workflow)

A cross-project workflow system for AI coding agents. It keeps task state,
evidence, and routing **on disk instead of in the conversation**, so work
survives context compaction, session restarts, and machine changes.

Python 3.9+ standard library only, with a thin Node wrapper for host
integration. No third-party runtime dependencies.

```
Session starts ──► hook injects routing + project index (from disk, not memory) — the
runtime routing and prompt-state files live under
`src/fstar/agents/resources/runtime/` in the package and are installed
from there
      │
      ▼
Plan ──► Start ──► Implement ⇄ Check ──► Fresh evidence ──► Awaiting acceptance ──► User acceptance ──► Archive
  │                                                          │        ▲
  │                     user reports a problem ──────────────┘        │ (rework: back to planning)
  └── every step recorded in task.json + event log ◄─────────────────┘
```

## Requirements

- Node.js 18 or newer (launcher only)
- Python 3.9 or newer on `PATH` (the kernel)
- Optional hosts: Claude Code (verified), Codex CLI (user-level hooks and
  skills supported; one-time TUI trust review, see below)

## Install

**From npm (recommended):**

```bash
npm install -g fstar-workflow@latest
```

Package page: https://www.npmjs.com/package/fstar-workflow

**From GitHub (latest commit, bypassing the registry):**

```bash
npm install -g github:zyf3313/fstar-workflow
```

**From a local build:**

```bash
git clone https://github.com/zyf3313/fstar-workflow && cd fstar-workflow
npm pack
npm install -g <the-produced-tarball>.tgz
```

Verify:

```bash
fstar version    # CLI, resource, and data schema versions (alias: fstar --version)
fstar doctor     # read-only install and host health report
```

## Quick start

```bash
cd your-project
fstar init                       # create .fstar/ and a missing ~/.fstar; create/backfill the project index from supplied context
fstar install --host claude      # wire hooks + skills + agents into <project>/.claude
fstar task create "My feature" --name my-feature
fstar start my-feature           # planning → in_progress
# ... work with your agent; fstar-managed skills drive the flow ...
# ... after a fresh final check: in_progress → awaiting_acceptance ...
fstar accept my-feature          # user acceptance: awaiting_acceptance → completed
fstar archive my-feature         # archive to .fstar/archive/
```

Host root priority: `--host-root claude=PATH` > `--user-level` (`~/.claude`) >
the current fstar project's `.claude`. Outside a fstar project, a bare
`fstar install` refuses to guess and points at `--user-level` or `fstar init`.
`--dry-run` prints the full plan without writing anything; an interactive
terminal is asked to confirm the host roots before any write. `update` and
`uninstall` resolve roots the same way and refuse with
`uninstall_host_root_mismatch` when the recorded install targets other roots
than the resolved ones — pass `--user-level` to select it.

## The workflow, stage by stage

### 1. Plan (`task create` → planning)

`fstar task create <title> --name <slug>` creates a task under `.fstar/tasks/`
with a 26-field `task.json`: phase (`planning`), priority (P0–P3), parent/child
links, and an append-only event log. The working state is carried by optional
fields for a runtime `status` (`active | waiting_user | waiting_external |
paused`), `work_items` (S-1..S-n progress), `next_step` (condition + action),
and `deliverables` (named delivery pointers with criteria references). Formal
delivery uses `criteria.md` for extractable acceptance items. For persistent
development tasks, `plan.md` is the default execution entry, including for
simple changes, with detail proportional to the work and references to
criteria, applicable specifications, and any design. Creating or updating it
requires the planning-review `plan` grant; a separate design depends on
complexity and decision needs and requires the applicable `design` grant. If a
grant is unavailable or declined, report the missing persistent plan and use
the authorized minimal loop where applicable. Simple session-only work may
use a concise goal and acceptance conditions without lengthy documents.
Clarification is based on uncertainty; PRD/design templates remain scenario
references (`templates/scenarios/software/`).

Related commands: `task list` (browse), `task current`, `state show`
(inspect status before acting).

### 2. Start (`start`)

`fstar start <task>` moves the task to `in_progress` and records the branch.
This is the gate that authorizes implementation — writing product code before
`start` is a workflow violation, not a style preference.

### 3. Implement (`dispatch implement`)

A coordinator hands **bounded scope** to implement and check roles. Every
dispatch carries input paths and fingerprints for harvest to check against
current files. The coordinator can load selected project and user context
bodies with `fstar dispatch context`; missing, deferred, and failed selections
are reported. Workers return receipts for the context they report reading;
these are self-reported provenance, not independent proof of reading. Missing
receipts make the corresponding modern-context evidence stale. Sub-agents only
touch their authorized scope; the main session integrates and inspects
consequential changes.
`fstar schema payload|result|change|evidence` prints field references and
examples. The evidence example is an illustrative fixture, not a real check;
use actual snapshots and an independent check's facts for your task. Result
`input_baseline` and `delivery_baseline` must be objects and may be empty;
harvest verifies the payload's input fingerprints and computes its own delivery
snapshot rather than treating the result baseline as proof. Editor dispatches accept any project-relative
delivery path (not just a
fixed `doc/` directory) — the guard is the explicit per-file
`allowed_paths` whitelist plus the harvest scope check, so authorization is
listed per file, never inferred from a directory convention.
Dispatches also carry `selected_skills`: the skills the coordinator judged
applicable (user-named or agent-selected) with their reasons; workers may
supplement a match and must return a `skill_usage` receipt — `succeeded`/
`failed`/`not_used`, the latter two always with a reason. Selection is
never executed automatically: being selected is not being invoked.

### 4. Check (`dispatch check`)

Checks are **independent** — a different agent than the one that implemented,
re-running the validation commands and reporting facts (exit codes, counts,
failures). Skipped environment gates and fresh-vs-reused evidence are tracked
separately, so "tests passed" always names its exact code state. A **final
check is read-only**: its record must declare `read_only` with no changed
paths — the kernel rejects a final check that wrote anything
(`final_check_not_read_only`). Checks are archived in `checks/` with
incrementing numbers (check-001, check-002, ...); big tasks can split checking
by criteria items with one responsible summarizer, while the final check is
never parallelized.

### 4a. Rework scope (evidence invalidation)

A reported problem invalidates evidence — by default the **full** scope
(conservative default). Only when the dispatch explicitly names a
`localized` scope (the affected criteria items and their dependencies) does
the kernel stale only the intersecting evidence; the un-touched items stay
valid but cannot re-enable acceptance by themselves — a reworked task
always needs one new final check (`rework_requires_new_check`) before
`awaiting_acceptance` again. Delivery freshness is evaluated per path, so
repairing one file never stays permanently blocked by an older stale
snapshot of that same file.

### 5. Evidence & acceptance (`review`, `evidence`, `acceptance`)

Evidence records are content-addressed: when the artifacts they validated
change, the evidence goes stale and completion is blocked. After a fresh
final check is recorded, the task moves to the `awaiting_acceptance` phase
(`fstar accept <task> --awaiting`, a coordinator action — the transition is
explicit, never automatic at check-harvest time) and `completedAt` stays
empty. Completion requires a task in `awaiting_acceptance` **plus explicit
user acceptance** (`fstar accept`) — a command succeeding is not acceptance.
If the user reports a problem during `awaiting_acceptance`,
`fstar accept <task> --rework --reason ...` returns the task to `planning`
and stales the evidence; the normal start → check cycle re-applies.
`fstar evidence invalidate --file PATH`
expires evidence on demand; `fstar acceptance status` shows what's missing.

A delivery snapshot sorts and deduplicates project-relative paths and records
`{path, exists, sha256}` for each, with `sha256` computed over raw file bytes
(or `null` for a missing file). Its `delivery.digest` is the `content_hash` of
that list: SHA-256 of UTF-8 JSON with sorted object keys, no extra whitespace,
and non-ASCII characters preserved. Whole-file *item* snapshots instead hash
UTF-8 text after CRLF and CR line endings are normalized to LF; these hashes
can therefore differ from raw file hashes. Item dependencies are tracked too.

When a baseline or check is stale, investigate which inputs, mapped items,
dependencies, delivery files, or report changed. Recompute snapshots from the
current files and established mappings, redispatch work when its inputs changed,
record an updated delivery when needed, and run a fresh independent check for
that delivery. Do not copy a reported actual hash over an expected hash to make
a stale check pass; that would not establish that the new contents were checked.

### 6. Archive (`archive`, `drop`)

`fstar archive <task>` moves the accepted tree to `.fstar/archive/YYYY-MM/`,
keeping the event log intact. Tasks that won't proceed use `fstar drop
--reason ... --disposition keep|discard|knowledge` — knowledge-worthy lessons
can be routed into `.fstar/knowledge/` instead of vanishing.

### 7. Resume & interrupts (`continue`, `interrupt`, `doc-edit`)

`fstar continue` resumes an interrupted task from verified on-disk state
(takeover / replan / reopen / unblock). **Replan** stales all evidence,
returns the task to `planning`, and records the pre-replan documents plus
the baseline git commit — the session context then surfaces those documents
for re-clarification, and dispatch is refused until `plan.md` has actually
been rewritten (`stale_plan_dispatch`), so a pre-replan plan can never
silently flow to implementation. **Reopen** (user-only, unarchived
completed tasks) returns the task to `planning` and stales the final-check
evidence so re-acceptance requires a fresh independent check (deliveries
stay valid); archived tasks are immutable — follow-up only, never reopen.
A task whose fresh final check went stale in `awaiting_acceptance` goes
back to `in_progress` for a re-check via `fstar accept <task> --recheck`.
Long-running dispatches can
be steered with `fstar interrupt` (change propagation, cancel, checkpoint
stop). Concurrent document edits go through `fstar doc-edit`, which rejects
stale baselines instead of silently overwriting.

Requirement clarification runs as a design-tree interview: questions whose
prerequisites are settled are asked in numbered rounds, each with a
recommended answer, and the requirements only hand off to planning when the
frontier is empty — an unanswered question is an unresolved requirement,
not optional context.

### Extensions (opt-in, never default-on)

`fstar extension enable <id> [--scope full|custom]` negotiates extra
capability packages — `planning-review`, `persistent-task`, `multi-agent`,
`project-governance`. Refusing one leaves the minimal loop
intact; nothing is assumed on for you.

### Prompt-context breadcrumbs (per user prompt)

In an initialized fstar project, a `UserPromptSubmit` hook
(`prompt-context`, 15 s timeout) injects exactly one short state reminder
per user prompt, selected from `resources/runtime/prompt-states.md` by the
current task state — e.g. with no active task the agent is reminded to
state a one-line workflow decision (`large | small | discussion |
read-only`) before substantive work; `large` must create or reuse a
persistent task and run the full loop. The same injection appends a
`<skill-reminder>` line telling the agent to check the local skill catalog
for an applicable skill before acting — the agent judges intent and picks;
the hook never routes or loads skill bodies. The hook never creates a task
itself — classification is the agent's job. If the state file or the
needed tag is missing, the hook degrades to a single fixed line instead
of staying silent. Outside an initialized project the hook emits nothing.

`fstar init` clarification: the `fstar-init` **skill** (not the bare CLI)
explores the project and writes the spec content — the CLI's `init`
command creates the project/user data roots and creates/backfills the
project index from supplied context.

### Learning loop (corrections, rejections, rule-delegated acceptance)

User corrections mid-task are captured as append-only `correction` events
(`fstar correction record/list`) carrying the user's exact words — pure
capture, no knowledge write, no behavior change. Rejected proposals are
offered a slot in the rejected ledger
(`.fstar/knowledge/references/rejected.md`, written through the authorized
learn pipeline); its index line is injected at session start so agents stop
re-proposing what you already refused. Requirement clarification checks that
ledger and your rules before asking, so settled questions are not re-asked.
Acceptance stays user-only, with one traceable exemption: an active user rule
may delegate acceptance for a class of work — `fstar accept --rule FILE`
records the citation (`accepted_via_rule` with the rule's reference and your
exact quote) in the event log; priority or risk level alone never waives
acceptance.

When the coordinator identifies a durable convention, correction, or repeated
request, it dispatches the installed `fstar-learn` role in the host's
background facility and continues the main work. If dispatch is unavailable or
fails, it reports that and retains the candidate for later. Candidate review
does not authorize a write: preparation needs the applicable governance grant,
and applying the exact proposal needs user confirmation. Project-specific
procedures live in `.fstar/knowledge/references/procedures/`; procedures the
user explicitly states apply across projects belong in user rules or memory,
with the appropriate grant and user index. Unknown scope remains undecided.
Procedures are read live through dispatch `read_context` rather than exported
into host skills.

Memory entries (`.fstar/knowledge/memory/`) carry optional scoping and
provenance fields: `scope` (`personal` | `scenario:<id>` | `item:<id>`),
`confidence` (`explicit-request` | `inferred` | `verified`), `source`
(reference to the conversation/proposal that produced it), `expires`
(a machine-checkable YYYY-MM-DD), and `conditions` (natural-language
applicability conditions). Reading filters by the current task's scope:
deactivated, expired, out-of-scope, and undecidable conditions (prose
conditions are excluded as `unknown` until explicitly judged) never inject
— and explicit document references cannot bypass that filter. Corrections
and deactivations go through the existing prepare→confirm→apply pipeline:
the old record is kept verbatim and marked superseded, the new one carries
its own confidence and source, and the index stays in sync. Deactivated
memories are never injected again. `fstar learn` also exposes a
**read-only** bridge action for sub-agents to query what would be injected
and why — zero writes, and it refuses clock overrides. Promotion of an
inferred memory to a rule always needs explicit user consent.

## Where the project data lives

`fstar init --storage MODE` chooses where the project's data root lives.
Every mode keeps the same task/spec/archive structure and the same commands;
only the location and the ignore rule change.

| Mode | Data root | Ignore rule | Use when |
|---|---|---|---|
| `project-shared` (default) | `<repo>/.fstar/` | none — the data root is committed with the repository | the team should share tasks and specs |
| `project-local` | `<repo>/.fstar/` | `.git/info/exclude` (machine-local; the shared `.gitignore` is never rewritten) | you want the data in the repository but not uploaded |
| `user-directory` | `~/.fstar/projects/<uuid>-<name>/` | the repo holds only a small pointer file (`.fstar-pointer.json`), itself machine-local | you do not want fstar data inside the repository at all |

```bash
fstar init --storage project-local     # data stays in the repo, untracked
fstar init --storage user-directory    # data lives under the user root
fstar install --storage user-directory # initialize the mode, then install
```

`install --storage` initializes an uninitialized project in the requested
mode before installing; an already-initialized project keeps its mode — data
is never moved silently (`storage_mode_mismatch`).

Identity is a stable project UUID plus a readable name. Two projects with the
same name never collide: each gets its own `projects/<uuid>-<name>/` folder.
Nothing is ever merged by name or by remote URL.

In `user-directory` mode the project folder carries a pointer file that records
where its data lives. If the repository is moved, the pointer no longer
matches and every command stops with `project_moved_needs_rebind` instead of
guessing. Rebinding is always explicit:

```bash
fstar rebind /new/path/to/project     # rebind the project to its new location
```

`fstar doctor` reports the storage mode and the resolved data root for every
mode, and additionally checks that a user-directory project folder and its
registered UUID agree.

### Linked git worktree project resolution

Inside a linked git worktree (`git worktree add`), fstar can resolve the
initialized main worktree through Git's `commondir`. A safely shared layout
uses the main project's task and archive data root, including for
`user-directory` storage; it does not create a local pointer or registration
as a fallback. A matching local project identity can also share task and
archive data when its local copies are safe to share.

Project index, specs, and knowledge use the current checkout's `.fstar/` when
it has a local schema marker; otherwise they resolve through the shared data
root. Local task or archive data that cannot be safely shared is reported as a
conflict instead of being hidden. For example, modified tracked files,
untracked files, or symlinks in those areas can prevent sharing; failure to
verify the layout with Git is also reported.

A main-tree pointer remains bound to the main path, including when it is
used from a linked worktree. Corrupt, symlinked, or path-mismatched pointers
are not followed; an unusable local pointer prevents fallback to the main
project. Moving a project still requires an explicit rebind.

`fstar init` refuses to initialize a linked worktree with no local identity
when its main tree is already initialized. The error names the main project
and its data root. To deliberately create a separate identity, use
`fstar init --force-separate` (optionally with `--storage user-directory` or
another storage mode). The init result records `force_separate: true` and
records the separate identity in the worktree's Git metadata. That marker is
bound to the worktree path, data root, storage mode, and project ID; a missing,
symlinked, or mismatched marker does not establish an explicit separation. If
local project metadata already exists, separation is refused without changing
it. A split identity without a valid explicit separation can block writes;
inspect both roots with `fstar doctor` before deciding how to resolve it.

The learn bridge resolves its supplied `project_root` through project
discovery before reading, preparing, or applying knowledge changes. In a
shared layout it uses shared task grants and the applicable checkout knowledge
source described above. Unresolvable roots receive explicit resolution
guidance; initializing a linked worktree is not a repair for a broken pointer.
CLI `--project` overrides still take precedence.

If neither the linked worktree nor the main worktree is initialized,
worktree commands fail with `project_not_initialized` and never write
anything implicitly. Run `fstar init` in the main worktree first, and linked
worktrees can use the shared data root on their next command. When a linked
worktree uses the main tree, `fstar doctor` reports the sharing:

```json
"worktree": {"shared": true, "main_root": "/path/to/main", "message": "当前 worktree 共享自 /path/to/main"}
```

If a worktree pointer records a different data root or project ID, doctor
reports `status: "split"`, the worktree path, and both data roots. An
unreadable or unsafe pointer is reported as `status: "unreadable"`; other
unsafe sharing layouts can be reported as `status: "conflict"`. A usable
pointer matching the main data root and identity keeps the healthy output
above. These reports are read-only: inspect and preserve both data roots, then
rebind the intended identity or remove the worktree pointer only with user
confirmation. Doctor never merges data, deletes a pointer, or rewrites either
identity.

## Cross-project tasks (master + child in different repositories)

A master task in one project can own child tasks that live in other
initialized fstar projects. Each side records its own copy of the link in
`task.json` `meta.cross_project_links`
(`{direction: child|parent, project_id, task_id, path_hint}`); the existing
26-field structure and same-repo `children` semantics are untouched. The
`path_hint` is a location hint only — authoritative resolution goes through
the project registry / recorded project identity.

```bash
# from the master project (master task "root" must exist and hold the link;
# the TARGET child task must be in_progress — dispatch registers on it)
fstar cross create-child root --target /path/to/other-repo \
    --name child-a --title "Deliver the other repo's part"
fstar cross link root --target /path/to/other-repo --target-task existing-task
fstar cross links root          # list links with live target task status
fstar cross dispatch root --target /path/to/other-repo --target-task child-a \
    --role implement --plan-item P-1 --allowed-path src/app.py
```

`--target` accepts an existing project path or a registered user-directory
project id. Pre-dispatch checks (by design):

- **Target not initialized** (no fstar data root): the operation is refused
  with `target_not_initialized` and you are directed to the init flow.
- **Target has no real specs yet** (missing/empty/placeholder): the dispatch
  continues and the fact is recorded on the child task
  (`cross_project_spec_note`) — a placeholder never permanently blocks.
- **Spec loading**: the dispatched worker's `read_context` is built from the
  TARGET project's own specs; the master project's specs are never
  substituted.
- **Unavailable target path** (moved/deleted): link status reports it and new
  dispatches are blocked with the recorded path as reason.

Failure handling: duplicate links and cross-project parent-child cycles are
refused; cross-project writes take the master project lock first and then
any further project locks in sorted order, so a failed operation leaves no
partial records and is retriable as a whole.

## Branch binding & task locate (QA)

`fstar start` records the branch and worktree a task actually runs on
(detached HEAD is recorded as detached, never fabricated). When QA finds a
problem on a branch, `fstar task locate` finds the task it belongs to:

```bash
fstar task locate --branch feat/some-branch   # unique candidate: found
fstar task locate --branch feat/shared --worktree /path/to/wt  # disambiguate
fstar task locate my-task                     # explicit ref beats everything
```

Lookup order: explicit task ref > a valid compatible session pointer > a
unique project/worktree/branch candidate. Same-named branches in sibling
worktrees are distinguished by the worktree path. Several matches —
including completed and archived ones, which stay searchable for QA — are
listed with identifiable info for a natural-language choice; nothing is
auto-selected and no branch is auto-switched. Archived hits can only be
linked to a follow-up task, never reopened or mutated.

## Unified cross-project acceptance

When a master task carries cross-project child links, one explicit user
confirmation can complete the master and every listed child together:

```bash
# every linked child must be in awaiting_acceptance with a fresh final
# check, and the master must be in awaiting_acceptance itself
fstar accept root --unified --confirm-user --invocation <this confirmation>
```

Any stale, unavailable, or not-yet-awaiting child blocks the whole
acceptance with the reason (`unified_child_not_ready`) and nothing is
written — partial failure never fakes full success. Each child's
acceptance event records its source as the master's unified confirmation
reference, and the confirmation binds the current version of every task,
so an old acceptance can never be reused for a new delivery.

## Natural-language UX

All fstar commands are agent-internal. In a conversation the agent reports
in natural language — what was done, what the verification showed, and
what confirmation is awaited — and runs the commands itself, recording the
actual conversation as the confirmation source when one is required. You
never see (or need to run) a command like `fstar accept <task>
--confirm-user` as a reply; the CLI flags above exist for scripted and
agent-internal use. This is presentation only: confirmation stays
explicit, one-time, user-initiated, and traceable in the event log.

## What lands in your project

```
.fstar/            tasks, specs, archive, knowledge — the project's data root
                   init writes exploration-driven spec skeletons: a topic
                   index plus per-dimension detail files (directory
                   structure, error handling, quality/logging guidelines;
                   UI topics get component/state/type-safety) — user-authored
                   specs are never overwritten
~/.claude/         hooks (settings.json), 10 skills, 6 agent cards   [global by default]
~/.fstar/          user-level resource cache (shared, versioned) — never host config
```

The six role cards cover research, implementation, checking, editing,
learning, and stewardship (task lifecycle operations and document
creation). Resources are installed and updated **globally by default** (since 0.7.0):
`fstar install` and `fstar update` target the user-level `~/.claude` skills,
agents, and hooks, so one global update serves every project. Your project
keeps only its own data (tasks, specs, identity). An explicit
`--host-root claude=PATH` still selects a specific project-level host root
when you want one.

Projects created before the global default may still carry their own
per-project copies or a `resources.version` pin. Nothing migrates silently:

- On session start, fstar compares the project's legacy resources against the
  global target (read-only) and points out the per-project copies/pin that
  still shadow the global delivery. The comparison writes nothing — not to the
  project, not to the tasks, not to the runtime.
- `fstar resource-inspect` prints the same comparison on demand.
- Showing the question is an explicit operation:
  `fstar resource-remind --session ID` decides and records whether the
  migration question may be shown in this session, so the same question is
  not asked twice in one session (a clear/compact keeps the same session).
  A record that cannot be written is reported, never claimed.
  The comparison, reminder, and migration commands accept
  `--host-root claude=PATH` when the host entry does not live in the global
  default location.
- Migration runs only with an explicit approval file:
  `fstar resource-migrate --confirmation FILE` (the file records the user's
  conversation approval). It moves only copies the installer provably owns
  and that were not modified since install (backed up first under
  `~/.fstar/install-backups/`), drops the project pin while preserving
  identity/other config keys, and reports every kept or conflicting file.
  Re-running on a migrated project is a no-op.
- `fstar resource-defer` records the explicit deferral (per project and target
  version; a new global version makes the project eligible again).

Resource migration never touches data schemas: `fstar migrate` remains the
only schema-migration path (schema 1 → 1 is a no-op; anything else is
`unsupported`).

`fstar uninstall` removes only what the installer itself owns (verified by
content hashes recorded at install time); your specs, tasks, and any file you
touched are never removed. Because the global entry is the default target,
`fstar uninstall` acts on the global `~/.claude` entry; when the recorded
install lives in another host root the command refuses
(`uninstall_host_root_mismatch`) and asks for `--host-root claude=PATH` (or
`--user-level`) instead of touching the wrong root.

One narrow upgrade exception applies to files an older install **reused**
rather than authored (recorded as `externally_owned`, because identical bytes
were already present at install time). `fstar update` (since 0.10.1)
refreshes such a host skill/agent file when the whole historical record is
consistent (same host, kind, package source, destination, version, and
recorded hash) and the file's content is still byte-for-byte the recorded
baseline. Matching bytes alone never prove the old install authored the
file, so anything weaker — a modified file (even with `--modified
overwrite`), a symlink, a missing or inconsistent record, an unrecorded
file, or a path outside the selected host root — stays yours and is
reported as a conflict. A successful refresh backs up the replaced bytes
and re-records the file as installer-owned, so later updates and later
edits follow the normal ownership rules; `fstar uninstall` still never
deletes an externally reused file.

## Host support

One capability matrix (in `integrations/registration_data.py`, re-exported
via `src/fstar/install/installer.py`) is the single source of truth: the
installer only installs a cell marked `supported`, the doctor reports
every cell as-is, and an unverified cell is never described as guaranteed.
`fstar doctor` prints the same matrix with the resolved location per host.

| Host | Hooks | Skills | Agents | Instructions |
|---|---|---|---|---|
| Claude Code | user-level `~/.claude/settings.json`; all five events (SessionStart / PreToolUse / SubagentStop / PostToolUse / UserPromptSubmit) verified live | `~/.claude/skills/fstar-<name>/SKILL.md` | `~/.claude/agents/fstar-<role>.md` (fstar role cards) | no per-host instructions file; the Magpie library instructions channel is the shared entry when Magpie is present |
| Codex CLI | user-level `~/.codex/hooks.json` (`$CODEX_HOME/hooks.json`) with the same five PascalCase events — verified live 2026-11-20 against codex-cli 0.167.0 on this machine; the host also honors per-project `.codex/hooks.json` | `~/.codex/skills/fstar-<name>/SKILL.md` (`$CODEX_HOME/skills`) — verified from the codex-cli 0.167.0 binary | not applicable: Codex's agents are coding tools, not fstar role definitions; fstar role cards stay in fstar's own dispatch protocol | same as Claude: the Magpie channel is the shared entry |

Codex trust is a deliberate boundary, not a bug: the host requires a human
to approve each hook file the first time, and no installer can consent on
your behalf. `fstar install --host codex` **writes** the user-level
`~/.codex/hooks.json` (that layer is real and verified), but Codex only
*runs* the entries after you approve them once in the Codex TUI — the host
then records `trusted_hash` entries in `~/.codex/config.toml` and fires
them (headless `codex exec` never runs untrusted hooks). The install
report and `fstar doctor` say exactly this; they never claim live delivery
before that approval.

`verified` in the plan and the matrix always means "the schema was
observed", never "the host guarantees an invocation". Each hook keeps its
documented fallback boundary (for example `fstar hook prompt-context`
invoked manually), which runs the same code path as the host event.

## Command reference

Run `fstar <command> --help` for flags. The commands group by purpose:

- **Task lifecycle** — `task create|list|current|locate|unarchive`,
  `start`, `accept`, `archive`, `drop`, `continue`, `state show`.
  `task create --origin FILE` links a follow-up task to a possibly
  archived parent requirement task.
- **Verification** — `review record|list`, `evidence invalidate`,
  `acceptance status`
- **Extensions** — `extension list|enable|disable`
- **Project** — `init`, `rebind`
- **Cross-project** — `cross create-child|link|links|dispatch`
- **Install maintenance** — `install`, `update` (add `--prune-stale` to
  review and archive old resource version directories after confirmation),
  `uninstall`, `doctor`, `migrate`, `version`, `resource-inspect`,
  `resource-remind`, `resource-migrate` (`--layout` for an explicit
  layout migration, `--prune-stale` for stale resource versions),
  `resource-defer`
- **Optional Magpie soft router** — built into `install`/`update`
  (`--native-only` opts out; see "Optional Magpie soft router" below);
  `scripts/integrate-magpie.cjs` remains as a convenience wrapper
- **Agent-side** (invoked by agents, rarely by hand) — `dispatch ...`,
  `interrupt`, `doc-edit`, `hook ...`

Global flags: `--project PATH`, `--session ID`, `--user-data-root`,
`--runtime-root`, `--json`, `--actor`, `--actor-role`.

## Updating

```bash
npm update -g fstar-workflow     # or: npm install -g fstar-workflow@latest
fstar update                     # refresh the shared global resources once, for all projects
fstar doctor                     # confirm everything is healthy
```

A running session may have the previous resource version cached; restart the
session (or clear/compact it) for the new version to take effect.

### Layout upgrades: automatic migration or uninstall + reinstall

`fstar update` also detects a package layout behind the installed code
(layout 1 → 2 with the package restructure) and runs the layout
migration automatically before the update, reusing the installer's
transaction machinery (snapshot/rollback/interrupted-recovery). You can run
it explicitly with `fstar resource-migrate --layout` (add `--dry-run` for a
read-only plan) and check the state any time with `fstar doctor` (it reports
`LAYOUT_VERSION_*` findings with the repair command). Old resource version
directories piling up under `~/.fstar/resources/` are never silently
deleted: `fstar resource-migrate --prune-stale` first lists them, then
archives them to `~/.fstar/install-backups/stale-resources-<date>/` only
after an explicit confirmation (current + previous versions are kept).

The equivalent alternative is uninstall + reinstall: `fstar uninstall` →
delete `~/.fstar/resources/` (keep `install-backups/`) → `fstar install`.
Both paths end on the current layout; the automatic migration keeps your
per-project resource pins, while the reinstall resets them.

## Optional Magpie soft router (additional skills distribution)

Native skill copies are **always installed**. Every host with a declared
skills channel (Claude Code, Codex) receives all of fstar's named skills in
its own skills directory, because the manual `/fstar-*` slash commands are a
client feature supplied only by that native directory. Magpie delivers
skills to hosts through a **single aggregated router skill**, so it can
never provide the per-skill commands: routing a skill to Magpie does not and
must not remove its native copy.

When [Magpie](https://magpie.dev) is installed, `fstar install` and
`fstar update` additionally hand each skill over to Magpie's library
(`magpie library skill hand-over <name>`, the public CLI), so **agents that
have no native skills channel** can share the same skills through Magpie's
router. The hand-over is additive:

- The per-skill results in the install report (`magpie.skills`,
  `magpie.library`) describe **only the library distribution**
  (`handed_over`, `handover_failed`, `conflict`, `already_integrated`, ...).
  They never say a skill is missing: the native copy is installer-owned and
  unaffected.
- A failed hand-over (timeout, non-zero exit, a user's same-named skill in
  the staging directory) removes only the staged library copy; the native
  copy stays installed and the install still succeeds.
- `--native-only` skips the Magpie library hand-over entirely (Magpie is
  not probed or invoked); `--magpie` remains accepted as a no-op alias for
  backward compatibility. Native installs are the same either way.
- The library hand-over is recorded separately in
  `~/.fstar/magpie-integration.json` as a per-skill `library` field
  (`handed_over` / `handover_failed`). Native copies stay recorded in the
  install manifest. Records written by the earlier ownership model
  (`ownership: magpie`) are read compatibly as "library handed over", and
  the native copy is installed as usual.
- Magpie disappears later: the native entries keep working unchanged.
  `fstar doctor` reports `MAGPIE_LIBRARY_UNREACHABLE` as an **informational**
  diagnostic (the extra library share is unreachable; no skill is lost and
  no fallback install is needed).

**Stale hand-over reconciliation.** The hand-over ledger
(`~/.fstar/magpie-integration.json`) is compared with the current bundle on
every install/update. A skill that left the bundle but is still recorded as
handed over is *stale*: a dry run reports it as `stale_pending_removal`.
An apply run retains it and reports `stale_but_modified` because the current
library content cannot be independently verified. With Magpie absent, or
with `--native-only`, stale entries are reported informationally. `fstar doctor`
identifies extra skills recorded as handed over.

Known trade-off: with both copies present, a request routed through Magpie
can list the skills twice (the native listing plus the router skill's
listing). Deduplication is a Magpie-side configuration (exclude the host in
Magpie's skill routing); fstar does not manage Magpie's per-agent routing.

Boundaries (verified against magpie 0.1.4582 on 2026-11-20):

- Discovery checks `PATH` first, then the standard app location
  (`/Applications/magpie.app/Contents/MacOS/magpie`). A missing Magpie is a
  clean native install, never a failure.
- `FSTAR_MAGPIE_BINARY` and `FSTAR_MAGPIE_AGENTS_SOURCE` redirect the binary
  and the staging directory, so an isolated run never reaches the real app
  (the test suite sets both to non-existent paths).
- Only public CLI commands are used, with bounded timeouts and argv (never
  a shell string). fstar does NOT edit Magpie-private files
  (`library.json`, `providers.json`), never changes models, accounts,
  providers, or other skills' routing, and does not import hooks or
  sub-agent definitions — Magpie's `agents` are coding tools, not fstar
  roles. Hooks and agent cards stay in the tool-native host entries.
- Re-running is idempotent: a skill already handed over with the same
  content fingerprint is skipped (`already_integrated`); a changed
  fingerprint is re-staged and handed over again through the public CLI.
- Magpie 0.1.4722 exposes `magpie library skill rm <name>`, but fstar has
  no verified public way to read and fingerprint the actual library skill.
  The staging copy is independent, so fstar retains stale library entries
  and their ledger records. `fstar uninstall` removes the native copies it
  owns and reports skills recorded as handed over.

### Shared workflow instructions

When Magpie is available, an install also publishes a short natural-language
fstar workflow entry into Magpie's **library instructions**
(`magpie library instructions` / `… set`), so tools without hooks can still
be guided into the workflow. The current instructions are read first: an
empty library or text fstar itself wrote is replaced; anything else is the
user's own content — it is kept unchanged and reported as a conflict.
`--native-only` skips this step entirely, and a Magpie whose instructions
channel cannot be read or written is skipped and reported without failing
the install.

## Development

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -t .
node --test tests/test_package.cjs                          # 16 tests
node scripts/build-package.cjs                              # rebuild manifest
```

The test suite runs entirely in temporary directories. It never reads or
writes real host settings, the real user root, or any network location.

`resources/package-assets.json` records a SHA-256 for every shipped file; the
build script regenerates it and the tests verify it is truthful.

## Layout

```
bin/           Node launchers + Python bootstrap
src/fstar/     the kernel split into packages: core (tasks, dispatch,
               evidence, knowledge), install (installer, layout,
               migration), skills/ and agents/ (role cards and skill
               bodies incl. runtime routing/prompt states), plugins
               (host integration skeleton)
integrations/  per-host integration packages (claude-code, codex) with
               the shared host capability matrix (registration_data.py)
resources/     templates (task/ + scenario references) and references
               (document-checklist, knowledge-format, technical-design
               profiles); skills and role cards live under src/fstar/
scripts/       package build
tests/         Python and Node suites
```

## License

[MIT](LICENSE)
