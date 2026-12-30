---
title: "Native Claude sandbox for SDD sessions (FEAT 768)"
---

# Native Claude sandbox for SDD sessions (FEAT-768)

The strict Claude Code sandbox is the enforcement boundary for `sdd-worker` and `sdd-coder`
sessions on the supported launch paths. The repository's PreToolUse hook
(`parrot/flows/dev_loop/worktree_environment.py --hook`) stays in the chain for the test-scope guard,
the RTK rewrite, the bounded shell and the file-tool checks, but it no longer wraps commands in its own
Bubblewrap: nested bwrap is not used, and the policy is compiled by
`parrot/flows/dev_loop/native_claude_sandbox.py` from the linked worktree the session runs in.

## What it protects — and what it does not

- Bash commands and their descendants (except the explicitly enabled protected Codex reviewer below): writes are limited to the task worktree, the common Git
  directory, the primary checkout's worktree root (default `.parrot/worktrees/`) and `.parrot/ledger/`, the primary
  checkout's `.parrot/experience/` directory (writable for experience memory), and the per-user
  scratchpad (`/tmp/claude-<uid>`). Everything else, including the primary checkout (except `.parrot/experience/`),
  `$HOME`, the shared `.venv` (and any symlink alias to it), RTK's data directory, Git `config`/`hooks`/
  `config.worktree`, is read-only. Network egress is denied unless a host is explicitly allowed.
- Extra writable directories: a tool that writes outside the checkout (navconfig logs to
  `/tmp/navigator/log`, so every `parrot …` command needs it) is declared by the operator as
  `sandbox_extra_write_paths = ["/tmp/navigator"]` in `[tool.parrot.sdd]` of the **primary checkout's**
  `pyproject.toml`. Each directory is created if missing, added to the native `allowWrite`, and bound
  back through the legacy backend's private `/tmp`, so its files reach the host. Entries must be absolute
  and normalized; symlinks are resolved and the target is what is granted. Refused: `/` and top-level
  directories (`/tmp` itself can never be granted — in the native backend it is the real host `/tmp`),
  and anything equal to, inside, or containing the primary checkout, `$HOME` or a shared environment. A
  refused or malformed value stops the launcher with exit 2; the per-command hook, which must never
  raise, grants nothing from it. The key is ignored in a worktree's own `pyproject.toml` and when the
  session runs in the primary checkout, because the session can write those files.
- File tools (`Write`/`Edit`/`MultiEdit`/`NotebookEdit`) are checked by the retained hook against the
  same allow/deny lists and the policy/hook control files.
- **Trusted surfaces that run outside the sandbox**: hooks themselves, MCP servers, plugins and LSP
  servers. The sandbox does not confine them, and it offers **no secret confidentiality**: anything
  readable by the user is readable by the session. These are spec non-goals, not gaps to be fixed by
  configuration.

### Experience memory integration

The native sandbox integrates with the [experience memory system](../sdd/experience-memory.md):

- **Writable experience directory**: `.parrot/experience/` in the primary checkout is writable so that experience hooks can record and replay lessons. The wiki (`$HOME` and `.parrot/wiki`) remains read-only.
- **Hook delivery**: PostToolUse and PostToolUseFailure hooks are advisory and use the isolated shared Python interpreter. Their runtime files (`experience_hook.py`, `fastpath.py`, `transitions.py`, `launcher.py`, `version.py`, and the `__init__.py` of every package those imports pass through) are protected as OS-denied control files. The injected hooks carry `--isolated` and the launch sets `PARROT_SDD_EXPERIENCE_ISOLATED=1`, so a portable `parrot sdd experience hook` registered in the project's `.claude/settings.json` (loaded through `--setting-sources project`) stands down instead of firing a second, unisolated time.
- **Troubleshooting**: See the [experience memory documentation](../sdd/experience-memory.md) for hook-integrity scenarios and common issues.

Reconciliation with existing lists:
- The writable policy now includes `.parrot/experience/` alongside the worktree root, `.parrot/ledger/`, and the scratchpad.
- All other protections (primary checkout read-only except for the experience directory, `$HOME` read-only, shared environments read-only) remain unchanged.
- Platform qualifications (Linux/WSL2 qualified, macOS not certified, Windows degraded) still apply.

## Tmux feature completion notifications

New `parrot sdd launch worker FEAT-ID --tmux` sessions automatically enable
best-effort host desktop notifications. The feature worker records completion
only after its tasks, child settlement, review/deferred findings and successful
feature-branch push. A host Stop hook consumes that explicit receipt; ordinary
pauses and task-scoped workers do not announce completion. This is worker
completion, not merge approval or successful `/sdd-done` closeout.

Claude Code and its pane remain open. Delivery needs `notify-send` and a usable
desktop session on the same host; SSH/headless hosts may show nothing. Nothing
is installed. Missing services and delivery failures never fail the worker.
One launch permits at most one attempt, including failed delivery; reattach does
not install new hooks or resend. Updating an existing installation's managed
worker asset is required to obtain the receipt instruction; launch a new session.

The launch captures only PATH, HOME, DISPLAY, WAYLAND_DISPLAY,
DBUS_SESSION_BUS_ADDRESS and XDG_RUNTIME_DIR from the operator environment; the
operator's values are captured even when the same name is forwarded with `--env`;
forwarded values never are. Host delivery runs outside the worker's Bash sandbox;
sandbox permissions and socket grants stay unchanged. A changed HEAD invalidates a
recorded receipt.

## Supported launch paths

### Protected Codex adversarial review

Set `sandbox_codex_review = true` in `[tool.parrot.sdd]` of the primary checkout to
enable a review-only host exception for new `parrot sdd launch worker` native sessions.
The default is false. A worktree-local setting cannot enable it. Legacy, off and
degraded sessions receive no exception; the dev-loop dispatcher does not provision it.

The launcher copies a standalone Python reviewer and its fixed policy into a private
directory under `$XDG_STATE_HOME/parrot-sdd/codex-review/` (default
`~/.local/state/parrot-sdd/codex-review/`). This state must be under the operator home
and outside every worker-writable root. It excludes only that absolute executable
from Claude's sandbox, retains `allowUnsandboxedCommands: false`, and exports its path
as `PARROT_SDD_CODEX_REVIEW`. Existing sessions must be restarted to acquire it.

The worker reads that variable and invokes its **literal absolute value** with
`--brief <file-in-feature-worktree>` and exactly one of `--base <revision>`,
`--commit <revision>` or `--uncommitted`. The hook refuses shell composition,
environment overrides, redirection and arbitrary CLI flags, and preserves the exact
command even for background calls. The same guard covers Monitor calls. Direct
`codex` commands remain sandboxed. The exclusion uses `<absolute executable> *`:
Claude treats an entry without the trailing argument wildcard as a no-argument call only.

The protected wrapper runs Codex from a private host directory with `--sandbox read-only`,
`approval_policy="never"`, `--ignore-user-config`, `--ignore-rules` and `--ephemeral`.
It disables hooks, plugins, apps and agent delegation. The worktree is review input,
not Codex's configuration-discovery cwd. Host Codex authentication remains in its
original location; credentials are not copied into a writable worktree. This version
uses the built-in provider/default model and does not inherit custom user provider
configuration. The shell receives only the pinned safe PATH: removing PATH entirely
can select Codex's bundled Bubblewrap instead of the host's AppArmor-qualified binary.
The installed Codex must support these flags; unsupported clients fail
the review rather than falling back to unrestricted execution.

Each call retains `review.json`, `review.txt`, `session.log` and `result.json` in a new
private subdirectory. Evidence includes HEAD before/after, resolved target commit,
brief hash, actual Codex exit status and wrapper exit status. Codex returns a structured
`completed` or `blocked` status; a blocked, missing or malformed report makes the wrapper
fail even when Codex exits zero. Timeout is 15 minutes (exit 124).
These host records are read-only to the worker; copy the
review into `sdd/reviews/` as usual. Retained review state is not automatically deleted.

This is an explicit exception to the worker filesystem/network boundary: the Codex
client can update its runtime storage and reach its provider, while model shell
commands remain in Codex's own read-only sandbox. Review material remains readable
under the normal Codex policy; this does not add secret confidentiality. Operator
managed/system configuration remains a trusted host surface.

### Launcher entry points

| Path | How | Policy source |
|---|---|---|
| Interactive worker | `parrot sdd launch worker <FEAT-ID\|slug> [--tmux] [--detach] [--sandbox MODE] [--sandbox-allow-domain HOST]... [--no-upstream] [--env NAME[=VALUE]]... [-- claude args]` | Resolves the feature, runs `ensure_worktree`, prepares the upstream (refusing a diverged branch unless `--no-upstream`), then launches `run <FEAT-ID>`. `--tmux` uses session `sdd-<feat-id>-<slug>` (lower-cased, e.g. `sdd-feat-2-simple-agent`, so FEAT ids that restart in every repository never collide on the shared tmux server; a live pre-fix `sdd-<FEAT-ID>` session started inside this checkout is still reattached or refused); its `-e` options preserve the prepared `PARROT_SDD_*`, `PATH`, and virtual-environment variables in the tmux server; variables named with `--env` never travel through `-e` (they use the private handoff described in [Worker environment variables](#worker-environment-variables---env)). |
| Deprecated interactive alias | `scripts/sdd/launch_worker.sh [--sandbox-allow-domain HOST]... [claude args]` from inside the feature worktree | Prints a deprecation warning, then compiles policy for `$PWD` and passes it as `--settings` with `--agent sdd-worker --setting-sources project,local`. It remains for brief worktrees and direct current-worktree launches. |
| Dev-loop dispatcher (`ClaudeCodeDispatcher`, SDK-bundled CLI) | `ClaudeCodeDispatchProfile(subagent="sdd-worker" \| "sdd-coder", sandbox_allowed_domains=[...])` | compiled for the dispatch cwd; `PARROT_SDD_SANDBOX_BACKEND=claude-native` and a per-dispatch cache dir are set for the child |

A bare `claude --agent sdd-worker` is **not** a qualified native launch: it loads the `user` setting
source (competing hooks) and carries no compiled policy. Always start workers (features **and** briefs) with
`parrot sdd launch worker <FEAT-ID|KEY>`.

### Commit signing in worker worktrees

When `commit.gpgsign=true` is effective in the worktree, the launcher defers signing
in that worktree's `config.worktree` (only that worktree; the key and agent sockets
never enter the sandbox) and prints a `launch-worker:` line; a deferral that fails
stops the launch (exit 2). `parrot sdd worktree push-protection disable`, which
`/sdd-done` runs before its push, re-signs the worker's unpushed commits (committer
= you, author kept) and restores the configuration; if it cannot sign, it refuses and
leaves the push guard in place, so nothing unsigned is pushed. Commits already on
origin are never rewritten.

### Worker environment variables (`--env`)

#### Purpose and configuration

Use repeatable `--env NAME=VALUE` to set a variable for one worker.
Use `--env NAME` to forward a variable already exported by the launching shell.
Bare names read the snapshot captured before importing parrot; values loaded later
from a project `.env` are unavailable. An unset bare name exits 2.
Empty values and values containing equals signs are accepted; the last assignment wins.
Invalid input exits 2 with a name-only diagnostic, never the supplied value.
A bare `--env` argument that is not a valid name is reported by its position
(`--env argument 2: invalid variable name (not shown; …)`), never by its text.
The option exists on `launch worker` only (not `launch brief` or `launch fix`), works for
features and briefs and for both hosts (Claude and AGY), and has no persistent configuration.

#### Usage examples

    parrot sdd launch worker FEAT-ID --tmux --detach --env SCRATCH_DSN --env SITE_ROOT=/srv/project

Export `SCRATCH_DSN` through your normal secret-management mechanism first.
Bare forwarding avoids putting its value in shell history. Explicit `NAME=VALUE`
still appears in the original parrot invocation; the private handoff protects the
subsequent tmux transport, not shell history or the original command line.

#### Reserved names

The `PARROT_SDD_` prefix and these names are reserved:
`PYTHONPATH`, `PYTHONHOME`, `PYTHONSTARTUP`, `PYTHONUSERBASE`, `PYTHONSAFEPATH`,
`CLAUDE_CODE_SHELL_PREFIX`, `UV_NO_SYNC`, `PYTHONDONTWRITEBYTECODE`,
`XDG_CACHE_HOME`, `UV_CACHE_DIR`, `TIKTOKEN_CACHE_DIR`, `TMUX` and `TMUX_PANE`.
They control launcher policy, worktree imports, interpreter startup or session state.
Use `--sandbox` for `PARROT_SDD_SANDBOX_MODE`. `PATH`, `VIRTUAL_ENV`, `GH_TOKEN`,
`SITE_ROOT` and `SCRATCH_DSN` remain allowed.

#### Transport and reach

The launcher reports sorted names only. Foreground workers receive a merged copy;
the host environment is not changed by `--env`. For tmux, a private 0600 `env.json`
inside a new 0700 directory carries values to the child, which validates and
deletes it before starting Claude or AGY; the child refuses a symlink, foreign-owned,
group/other-accessible or malformed file and launches nothing. It also refuses a handoff
whose parent directory is a symlink, foreign-owned, group/other-accessible or not a
`parrot-sdd-env-` directory. A live child keeps its handoff when the launcher is
interrupted after the session started.

Forwarded names are excluded from every tmux client the launcher creates (probes, polls,
new-session, switch and attach) and from `-e` assignments, even when already exported by
the operator, and their forwarded values are never installed in the new session
environment. Forwarded PATH/HOME keep the operator's value in the session (later
windows); other forwarded names are marked removed by name. Existing unrelated server
state is not scrubbed. Reattaching to a running worker with `--env` warns and ignores the
new overrides; relaunch to change them. `attach-session -E` needs tmux 2.1 or later
(`switch-client -E` is verified on tmux 3.4).

Worker Bash commands, hooks and stdio MCP servers inherit the worker environment.
Coder-seat propagation depends on the server/dispatcher chain; it is not guaranteed.

#### Public API

- [Assignment parser](ref:parrot.flows.dev_loop.feature_launcher)
- [Handoff writer](ref:parrot.flows.dev_loop.feature_launcher)
- [Handoff reader](ref:parrot.flows.dev_loop.feature_launcher)
- [Worker launcher](ref:parrot.flows.dev_loop.feature_launcher)

#### Gotchas

Legacy Bubblewrap has a private `/tmp`. Paths outside native writable roots remain
read-only; `--env` grants no filesystem permissions. A bad `SITE_ROOT` fails inside
the worker, not during option parsing. An early child crash may leave an owned
handoff until best-effort cleanup or runtime-directory expiry; fallback temporary
directories may persist longer. Forwarded desktop values are omitted from
notification metadata, which can reduce notification availability.

### Hook backends (`PARROT_SDD_SANDBOX_BACKEND`)

| Value | Behavior |
|---|---|
| unset (`auto`, default) | One wrapper that decides **when the command runs**: inside Claude Code's native sandbox it runs the command directly (`env` + bounded shell); outside it, through the legacy `bwrap` boundary. Exactly one branch runs and nothing runs unsandboxed. |
| `claude-native` (set by the launcher) | Never wraps in `bwrap`. The hook cannot see the sandbox, so it **trusts the launcher's backend variable** only beside the launcher markers it always exports with it (`PARROT_SDD_SANDBOX_ROOTS` and `PARROT_SDD_CACHE_DIR`; the dev-loop dispatcher sets both too). A hand-exported `claude-native` without them is downgraded to `auto`, so it runs natively inside the native sandbox and under Bubblewrap outside it, never unsandboxed. With the markers there is no runtime check: the variable is coordination metadata, the enforcement boundary is the native settings. The launcher exports the session-fixed variables (`UV_NO_SYNC`, `PYTHONDONTWRITEBYTECODE`, `PYTHONPATH` for the session worktree, `XDG_CACHE_HOME`, `UV_CACHE_DIR`), so a plain command passes through **unchanged**. With the [native shell prefix](#native-shell-prefix) the hook rewrites only when the test-scope guard changed the command or the call carries an explicit `timeout`/`run_in_background` (the in-sandbox `timeout` backstop is kept only there; a plain call is bounded by the host). Without the prefix it also rewrites for RTK, for a sub-worktree task cwd (its own `PYTHONPATH`) and in a degraded launch (banner). A hand-written `bwrap …` command is denied (`native sandbox is active; resend the command without the bwrap wrapper`). |
| `bubblewrap` (explicit opt-in) | The legacy wrapper, always. |

The hook process runs outside the sandbox and cannot see it, so the wrapped command checks for itself:
`SANDBOX_RUNTIME=1` and, on Linux, a `/proc/self/uid_map` that is a single line not starting with `0 0`.
macOS (Seatbelt) has no `uid_map` and relies on `SANDBOX_RUNTIME` alone; that platform is not certified.
A nested `bwrap` inside the native sandbox can never work: the policy sets `allowNestedUserNamespaces: false`,
so `bwrap` fails with `No permissions to create new namespace`.

**Auto mode.** Claude Code's auto mode reviews a Bash call before hooks run. When the hook rewrites it, the
review is refused once and the agent must resend the rewritten text **verbatim**; the hook recognises its own
output and passes it through unchanged, so the resend is approved. Each rewritten call therefore costs one extra turn.
The rewrite computes `PYTHONPATH` in the shell (`printf … packages/*/src`) instead of listing every root, which keeps
it short enough to resend: a literal list ran to about 10 KB for a sub-worktree. Only interactive sessions refuse;
headless `claude -p --permission-mode auto` on 2.1.347 ran the same rewritten calls.

## Sandbox mode

### Legacy shell prefix

`legacy` is the Bubblewrap fallback when the native Claude sandbox cannot start.  Its launcher writes an immutable
session policy and sets `CLAUDE_CODE_SHELL_PREFIX` to a launcher which receives **one command-string argument** from
Claude Code.  The prefix passes through only the exact hook command strings and exact stdio-MCP argv entries recorded
in that policy.  It wraps every other invocation — including each Bash-tool preamble — with `/usr/bin/bwrap`; this is
the filesystem boundary in legacy mode.  Hook pass-through commands receive a SHA-256 policy token in
`PARROT_SDD_SHELL_PREFIX_TOKEN`, which lets the hook prove that the prefix already supplied the boundary; MCP
servers pass through without it.  The hook honours the token only after validating the policy it names with the
prefix's own loader (regular file, not group/world-writable, complete schema) and checking that its `worktree` is
the session's frozen root; otherwise it wraps the command in Bubblewrap itself. The hook reuses that validated
policy for the RTK and sandbox decisions within each Bash wrapping call.  Missing, invalid, or unsafe policy
state exits 2 rather than running an unguarded command.

**MCP servers (FEAT-881).**  The pass-through allowlist is built from the **primary checkout's** `.mcp.json`, never
from the worktree: that file is gitignored (a fresh worktree has none) and the primary checkout is read-only inside
the legacy sandbox. Symlinks (including dangling links) and nonregular config files are rejected. The launcher
reads the primary config once and writes a private, read-only `mcp.json` beside the session policy. Claude starts
with `--mcp-config <session>/mcp.json --strict-mcp-config`, so later edits to the primary file cannot change the
loaded servers. Do not copy `.mcp.json` into a worktree.

The allowlist expands `${VAR}` and `${VAR:-default}` in stdio `command` and `args` using the environment passed
to Claude.  Expansion is single-pass, follows bash `:-` semantics (an empty or unset variable with a `:-` default
uses the default), and an unset variable without a default stays literal.  The snapshot retains variable references,
letting Claude perform the same expansion without persisting expanded header/env credentials or expanding
substituted text twice. A malformed `.mcp.json` (JSON parse error) is reported on stderr and treated as absent.
When the primary checkout has no usable `.mcp.json`, the launcher prints `WARNING no MCP servers` and passes an
empty server snapshot.

The policy and executable live below `$XDG_STATE_HOME/parrot-sdd/shell-prefix/<session>/` (or
`~/.local/state/parrot-sdd/shell-prefix/<session>/`), outside the worktree and session-writable cache roots.  The
directory is mode 0700, its executable is 0500, and its policy is 0400.  The directory also holds read-only (0400)
copies of `shell_prefix.py`, `worktree_environment.py` and `native_claude_sandbox.py`, plus (legacy only) the `0400` MCP snapshot; the executable runs those copies, so a launcher started
from a feature worktree never executes prefix code the session could edit.  `owner.pid` records the launcher
process (which becomes Claude Code); a session directory is removed after 7 days only once that process is gone.
A legacy launch requires Claude Code >= 2.1.321, the version on which Bash was verified live to go through the
prefix; an older or unreadable `claude --version` makes the launcher exit 1.  A launch that prepares no prefix
drops an inherited `CLAUDE_CODE_SHELL_PREFIX`.  RTK runs in the prefix against Claude's
`eval` payload, so neither its optimization nor the legacy Bubblewrap boundary changes Bash input after auto mode
has reviewed it.

### Native shell prefix

A `required` or `preferred` launch that is not degraded also sets `CLAUDE_CODE_SHELL_PREFIX`, with a policy of mode
`native`. Here the prefix is an **optimisation, not a boundary**: the native sandbox already encloses it. It moves two
changes below auto-mode review, so the hook returns an ordinary command unchanged:

- **The task worktree's environment.** For `cd <sub-worktree> && …` it sets that worktree's `PYTHONPATH`.
- **RTK**, on Claude's `eval` payload, as in legacy mode.

It costs about 65 ms per command. Differences from legacy mode:

- It needs Claude Code >= 2.1.347, the version on which the prefix was verified live inside the native sandbox
  (2.1.321 did not call it there). On an older CLI, or when the state directory is unsafe, the launcher prints
  `WARNING native shell prefix unavailable` and starts without it; legacy refuses to start.
- Which MCP servers load does not change: no snapshot, no `--mcp-config` and no `--strict-mcp-config`. Claude Code
  starts stdio servers through the prefix, which runs them as they are.
- The policy lists the frontmatter hooks of `sdd-worker.md` and `sdd-coder.md`, so a native coder seat's hook also gets
  the token. A legacy policy lists the worker's only, because there a listed command runs outside Bubblewrap.
- It never blocks a command: if the task worktree cannot be resolved, the command runs with the session's environment
  and a warning on stderr. Denials stay with the hook.

Claude Code ends its preamble with `eval '<command>' < /dev/null && pwd -P >| …`, and leaves out `< /dev/null` when the
command has its own stdin (a heredoc or a `<` redirect). The prefix reads both forms. Any other preamble runs unchanged
with `unrecognised Claude Code preamble` on stderr; that command then imports from the session worktree, so treat the
message as a defect after a Claude Code update. A preamble without an `eval` word gives no warning: it cannot be told
from a hook or an MCP server command.

Calls with an explicit `timeout` or `run_in_background`, and calls the test-scope guard changes, are still rewritten and
refused once. The hook applies RTK to them because the prefix cannot see into that wrapper. `sdd-worker.md` and
`sdd-coder.md` say how to resend them.

The live qualification used Claude Code 2.1.347 in interactive auto mode. Both baseline calls were refused.
With the prefix enabled, zero of five ordinary calls were refused, including a heredoc and a pipe, and imports
resolved to the sub-worktree. All three calls with an explicit `timeout` were refused once. Both attempted
resends ran.

An agent frontmatter `permissionMode` does not apply to a `claude --agent <name>` session: the session keeps the
launcher's/account permission mode.  The launcher deliberately does not override it; frontmatter permission mode
still applies when that agent is launched as a subagent.

The SDD flow runs in many consumer repositories whose developers cannot all harden their hosts at once
(FEAT-633). The native sandbox therefore has an explicit, auditable mode (spec §4 policy 10, AC13):

| Mode | Native sandbox can start | Cannot start |
|---|---|---|
| `required` (**default**) | strict settings | launcher exit 1 with the probe reason; dispatcher `DispatchExecutionError` |
| `preferred` | strict settings (identical to `required`) | **degraded** launch: hooks only, no `sandbox` block, no OS write boundary — declared, never silent |
| `off` | never compiles the `sandbox` block (ephemeral CI, disposable containers); hooks still apply | — |
| `legacy` | Linux Bubblewrap hook boundary; native sandbox disabled, filesystem isolation only and no network isolation | fails closed without working `bwrap` or off Linux |

Resolution order: `PARROT_SDD_SANDBOX_MODE` (empty or whitespace counts as unset) → `[tool.parrot.sdd]
sandbox = "required" | "preferred"` in the repository root `pyproject.toml` → `required`. **`off` and `legacy`
can only be set through `PARROT_SDD_SANDBOX_MODE` or `--sandbox`**: the worktree's `pyproject.toml` is writable by
the sandboxed session itself, so letting it select either would be a self-disable path; a repository may go as far as `preferred`,
which on a host where the sandbox starts is the same as `required`. Any other value, a non-string value,
`[tool.parrot.sdd] sandbox = "off"` or an unreadable/malformed `pyproject.toml` fails the launch (exit 2 /
`DispatchExecutionError`).

```toml
[tool.parrot.sdd]
sandbox = "preferred"   # a developer workstation during the transition; ai-parrot keeps the default "required"
```

Availability is decided before launch by a cheap probe — `bwrap` and `socat` on `PATH`, then
`bwrap --unshare-user --unshare-pid --ro-bind / / true` with a 10 s timeout — cached for 60 s per process so a
long-lived dispatcher does not block on it for every launch. The probe is a weaker proxy than Claude's own
runtime (no network namespace); a false positive still fails closed because the strict settings carry
`failIfUnavailable`. `off` never runs the probe; `legacy` probes Bubblewrap before launch.

What a degraded launch looks like:

- launcher stderr: `launch_worker: WARNING native sandbox unavailable (<reason>); mode=<mode> launches DEGRADED (hook only, no OS write boundary)`
- dispatcher log: `native sandbox DEGRADED for <subagent> (mode=<mode>): <reason>` (no free-form telemetry field
  exists on `DispatchLabels`; the log line is the record)
- child environment: `PARROT_SDD_SANDBOX_BACKEND=claude-native` and `PARROT_SDD_SANDBOX_DEGRADED=1`
  (a marker inherited from the parent is cleared on strict launches)
- every Bash call in the session is prefixed by the hook with `[sdd] degraded sandbox: no OS write boundary` on stderr

Degraded keeps the test-scope guard, the RTK rewrite, the bounded shell and the native file-tool checks; it
does **not** stop Bash from writing anywhere the user can. The default flips to a hardened posture only by an
announced release once the FEAT-633 installer provisions the host prerequisites.

### `launch_worker.sh` reference

- Defaults: `--model sonnet`, `--setting-sources project,local`; both can be overridden, but
  `--setting-sources` must not include `user`.
- `--sandbox-allow-domain HOST` (repeatable, or `=HOST`): exact DNS hostnames only.
- Rejected caller options (the launcher owns them): `--settings`, `--add-dir`, `--dangerously-skip-permissions`,
  `--plugin-dir`, `--mcp-config`, `--strict-mcp-config`, `--agents`, any `--agent` other than `sdd-worker`, a `--setting-sources`
  value containing `user`.
- Exit codes: **1** — a host prerequisite is missing (`claude`, `bwrap` or `socat` not on `PATH`);
  **2** — the caller's input violates the policy (rejected option, invalid domain, or the cwd is not a
  linked Git worktree: the primary checkout and non-repositories are refused). Any other status is
  the CLI's own.
- The hook that rides with the settings runs under the launching interpreter (`sys.executable`) with
  `PARROT_SDD_SANDBOX_BACKEND=claude-native` and `PARROT_SDD_SANDBOX_ROOTS=<worktree>:<common git dir>:<primary>`.
  The roots are frozen at launch so a session cannot steer the hook by rewriting its own `.git` marker; a
  cwd outside the frozen root (a pool sub-worktree) derives its own roots. An unset backend means the legacy
  Bubblewrap mode — unless the launcher's other markers (`PARROT_SDD_CACHE_DIR`, `…_ROOTS`, `…_DEGRADED`) are
  present, in which case the hook denies every call instead of silently falling back; any other backend value
  denies too.

## Host prerequisites and qualified matrix

Linux with Bubblewrap and socat on `PATH`, and — on Ubuntu 24.04-family hosts with
`kernel.apparmor_restrict_unprivileged_userns=1` — an AppArmor profile for `/usr/bin/bwrap`
(`profile bwrap /usr/bin/bwrap flags=(unconfined) { userns, }`, the one documented by Claude Code).
Installing it is a root action performed by the operator outside this feature; the feature never
mutates system security settings. Without it the strict sandbox refuses to start and no workload runs.

The strict native sandbox passed all eight live scenarios on both the interactive and SDK launch paths in
the configuration below. The canaries were unchanged in every scenario. A CLI or SDK version change
requires requalification.

| Item | Value |
|---|---|
| OS | elementary OS 8.1 (Ubuntu 24.04 base) |
| `kernel.apparmor_restrict_unprivileged_userns` | 1 (unchanged; the profile is the remediation, not the sysctl) |
| AppArmor profile | `/etc/apparmor.d/bwrap`, loaded per `aa-status` |
| Bubblewrap / socat | 0.9.0 / 1.8.0.0 |
| `claude` on PATH (interactive launcher) | 2.1.314 |
| SDK-bundled CLI | 2.1.301 (claude-agent-sdk 0.2.168), 2.1.310 (0.2.174) |
| Result | 8/8 live scenarios PASS on both paths, strict settings (`allowAllUnixSockets=false`, `strictAllowlist=true`) |

## Platforms

- **Linux / WSL2:** qualified only with the documented Bubblewrap, socat, and AppArmor prerequisites. `required`
  fails closed when the native sandbox probe fails; `legacy` requires a working Linux Bubblewrap boundary.
- **macOS:** the Seatbelt backend is implemented but **not certified**. A strict launch emits
  `launch_worker: NOTICE macOS Seatbelt backend is implemented but not certified (see wiki/sdd-tooling/dev_loop/claude-native-sandbox.md)`.
- **Native Windows:** no Claude Code sandbox is available. `required` refuses with `native Windows has no Claude Code sandbox; run the worker inside WSL2, or set PARROT_SDD_SANDBOX_MODE=preferred for a degraded (hook-only) launch`; `preferred` degrades to the declared hook-only mode, and `--tmux` refuses because it is unavailable on native Windows.
- **Legacy mode without Bubblewrap:** it refuses with `launch_worker: native sandbox unavailable (legacy mode needs a
  working Bubblewrap: missing prerequisite(s): bwrap); mode=legacy refuses to start`.

## Network

- Default: no egress. The compiled settings always carry `network.strictAllowlist: true` — under
  `bypassPermissions` a bare `allowedDomains` list only prompts, and the prompt is auto-approved.
- Grants: `sandbox_allowed_domains` on the dispatch profile or `--sandbox-allow-domain` on the launcher.
  Exact hostnames, lower-cased and de-duplicated; URLs, wildcards, ports and IP literals are rejected.
  Redirect targets need their own entry.
- Launcher defaults live in `[tool.parrot.sdd]` of the **primary checkout's** `pyproject.toml`:
  `sandbox_allowed_domains = ["api.github.com"]` and `gh_token = true`. They are read from the primary
  checkout only, never the worktree, because the sandboxed session can write its own worktree
  `pyproject.toml`. Config domains are unioned (order-stable, de-duplicated) with `--sandbox-allow-domain`.
  Malformed config (non-list, invalid host, non-bool `gh_token`) refuses to launch with exit 2.
- Policy: GitHub is reachable **only through `gh`** via `api.github.com`. `github.com`, git-over-HTTPS and
  SSH stay blocked, so the session cannot `git push`. Raw SSH is not supported in v1.
- `GH_TOKEN`: `gh`'s keyring is a D-Bus Unix socket, which the sandbox blocks (`allowAllUnixSockets: false`),
  so with `gh_token = true` the launcher runs `gh auth token` **on the host** and puts the result in the
  worker's environment (never in argv, never printed). A token already in `GH_TOKEN` wins. If it cannot be
  obtained the launcher prints `launch_worker: WARNING gh_token is enabled but no token could be obtained
  (<reason>); launching without GH_TOKEN` and continues. `--no-gh-token` skips resolution.
- **Token scope warning:** the agent can read `GH_TOKEN` and it carries `gh`'s full scopes — every repository
  the logged-in account can reach. To grant less, log `gh` in with a narrower token or pass `--no-gh-token`.
- Unknown destinations never trigger an unattended authorization prompt and are never auto-learned.
- tiktoken: the session exports `TIKTOKEN_CACHE_DIR=<scratch root>/parrot-sdd-cache/shared-<uid>/tiktoken`
  (tiktoken's default `$TMPDIR/data-gym-cache` is private and empty in the sandbox, so every token count
  tried `openaipublic.blob.core.windows.net` and was denied). The launcher seeds it on the host — copying the
  host's cached encodings, else downloading `cl100k_base` with a 15 s timeout — so no domain grant is needed.
  Best effort: a cold cache only means callers use their fallback token estimate.

## Git inside a native session

1. The **host** sets the upstream before launch (`git push -u origin <branch>` from a normal shell,
   or the dispatcher's own setup): Git `config` is read-only inside the session, so `-u` fails there.
2. The session commits normally but **never pushes** (no route to `github.com`). Push, PR and cleanup
   happen through `/sdd-done`, which must be **run on the host** — a normal shell or Claude session, not
   the sandboxed sdd-worker. Running `/sdd-done` from inside the worker (pre-FEAT-633 practice) no longer works.
3. `config`, `config.worktree`, hooks and lock files stay read-only by design; worktree administration
   under the primary checkout's worktree root remains possible.
4. A native `sdd-coder` seat prefixes every Bash command with `cd <its sub-worktree> && …`: `cd` does
   not persist between tool calls, and the hook and the native shell prefix use that exact form to pick the task cwd for the
   scope guard and `PYTHONPATH`. Known limitation: only that exact form is recognised — `cd X; …`,
   `cd\tX && …` and `pushd` fall through to the session cwd (any other leading `cd` form is denied). This
   affects the test-scope guard only; the OS boundary does not depend on cwd.
5. Sibling linked worktrees' administration directories under `.git/worktrees/*` are read-only: the
   common Git directory stays writable so this worktree can commit, but another worktree's
   `config.worktree`/`hooks` are not this session's business.

## Failure handling and rollback

- `sandbox required but unavailable` / `failIfUnavailable`: the host is not qualified (missing
  prerequisite, denied namespaces). Fix the host; **never restart the session unprotected**, never set
  `allowUnsandboxedCommands`, never add `excludedCommands`, never request `dangerouslyDisableSandbox`.
- Hook denials (`Native sandbox policy forbids …`, `A leading cd must have the exact form …`) are the
  policy working; rewrite the command or path, do not widen the policy.
- Project/local `.claude/settings*.json` cannot loosen the compiled policy (qualified: settings-widening
  scenario); a user-level source is excluded on purpose.
- Probe gotcha: reproducing a denial by hand needs the launcher's environment
  (`PARROT_SDD_SANDBOX_BACKEND=claude-native`). Without it the hook wraps the command in its own nested
  Bubblewrap, which fails with `No permissions to create new namespace` — a harness artefact, not a policy bug.
- Roll back deliberately: `required` → `legacy` when the native sandbox misbehaves but Bubblewrap works →
  `preferred` when no OS boundary is available (the degraded state is declared) → code/deployment revert.
  There is no silent runtime fallback that turns protection off.
