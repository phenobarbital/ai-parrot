---
type: feature
base_branch: dev
projects: [sdd-tooling, docs]
tags: [sdd-brief, sdd-fix, sdd-worker, sdd-coder, dev-seats, tmux]
---

# Brainstorm: /sdd-brief and /sdd-fix build through sdd-worker + sdd-coder seats

**Date**: 2026-12-04
**Author**: Jesus Lara
**Status**: exploration
**Recommended Option**: Option A

---

## Problem Statement

Only `sdd-worker` dispatches `sdd-coder`. The two fix entry points build code
in the session that invoked them:

- **`/sdd-fix`** implements inline in both lanes. The Fast lane says "Edit
  inside `<wt>`, then test from `<wt>`" (`.claude/commands/sdd-fix.md:76`); the
  SDD lane says "implement and validate the task in that worktree before step
  6" (`.claude/commands/sdd-fix.md:96`). The file never mentions `sdd-coder`,
  `sdd-worker` or `launch worker`.
- **`/sdd-brief`** stops at a hand-off that only *offers* a worker
  (`.claude/commands/sdd-brief.md:172-183`: "Offer either manual implementation
  or `parrot sdd launch worker <KEY>`"). In practice the invoking session keeps
  going and implements the brief itself.

Consequences:

1. **Wrong model for the job.** These sessions run a thinking model (Opus /
   Fable). Most fixes are self-explanatory — a lint finding, an already
   diagnosed bug, a one-file `tech_debt` issue. The expensive model writes code
   a developer seat (Haiku, nova, google-compat, codex) could write.
2. **No sandbox.** The invoking CLI is an ordinary interactive session; the
   worker sandbox (native Claude sandbox / Bubblewrap, read-only primary
   checkout) only exists behind `parrot sdd launch worker`.
3. **No seat distribution.** The `parrot-sdd-coder` roster, the fidelity gate,
   per-attempt dispatch and the feedback telemetry are unused for the
   highest-frequency SDD entry point.

Who is affected: whoever runs `/sdd-fix` and `/sdd-brief` (the repo owner and
unattended fix sessions), and the token budget of the strongest model.

**Answer to the note in the request** ("can sdd-coder run by itself or does it
need sdd-worker?"): the `parrot-sdd-coder` MCP tools are callable from any
session, but the orchestration contract (plan → chunk → merge → SDD state →
review) lives in the `sdd-worker` agent prompt. More important: **the worker
path for briefs already exists.** `sdd-worker` has a Brief Lane
(`.claude/agents/sdd-worker.md:217`), `feature_launcher.resolve_feature`
resolves a brief KEY to its worktree (`feature_launcher.py:435`, `:488`), and
`/sdd-done` has a Brief Lane (`.claude/commands/sdd-done.md:115`). A brief can
already be encapsulated in a tmux session exactly like a feature. What is
missing is that the commands *use* that path by default, and that `/sdd-fix`
produces something a worker can consume.

## Constraints & Requirements

Decisions taken in discovery (2026-12-04):

- Flow: `feature` on `dev`.
- **Orchestrator: `sdd-worker` in tmux**, the same as a regular feature. No
  direct MCP dispatch from the invoking session.
- **Fast lane materializes a mini-brief** (one `HOTFIX-<id>-1` task, the
  `/sdd-brief` format) so both commands share one dispatch mechanism.
- **Delegation is the default**, with an escape flag that keeps today's inline
  behaviour, and an automatic inline fallback when delegation cannot start.
- **Detach + hand-off**: after launching `--tmux --detach` the invoking session
  ends; the issue stays claimed and is reported as handed off to
  `/sdd-done <KEY>`. The expensive model never waits on a worker.
- **Batches**: one worker per group, in parallel, with a configurable cap.
- **Light profile** for one-task briefs: Sonnet orchestrator kept, no full
  adversarial review; the full profile stays for multi-task briefs and high
  severity.
- **Close after a confirmed merge** (the brief rule), with the claiming actor
  recorded in the brief.
- **Cap** in `sdd/config.json`, default 3; groups beyond it stay unclaimed.
- **Linter-autofixable findings stay inline**, identified by a new ledger
  issue kind `lint` and decided by the fix planner.
- **Coder failure**: the worker's existing fallback (it implements the task
  itself; otherwise `done-with-issues`).

Hard constraints from the codebase:

- A worker sandbox cannot push (`.claude/rules/worktree-management.md` §4):
  the PR is opened by `/sdd-done <KEY>` from the host. "ALWAYS a PR" of the
  Fast lane is preserved, but moves from `/sdd-fix` to `/sdd-done`.
- The ledger claim is authoritative and actor-scoped: `ledger close` /
  `unclaim` refuse an issue claimed by another actor
  (`.claude/commands/sdd-fix.md` step 7).
- Never switch or dirty the main checkout; every lane works in a worktree from
  `parrot sdd worktree ensure`.
- The invoking session launches the worker itself (`--tmux --detach`; a
  TTY-less `claude` stalls, tmux does not). If the launch fails or is refused,
  the command degrades to printing the exact launch line.
- Commands ship in several twins (`.claude/commands/`, `.agent/workflows/`,
  `.agents/skills/`, `packages/ai-parrot/src/parrot/sdd/_assets/…`); every
  change regenerates them with the asset-sync check.
- No new dependency.

---

## Options Explored

### Option A: Compose what exists — brief as the common unit, `launch worker` as the only dispatcher

Make the per-brief worktree the single unit of delegated fix work and
`parrot sdd launch worker <KEY> --tmux --detach` the single dispatcher.

- `/sdd-brief` step 12 changes from "offer" to "launch by default". An
  `--inline` flag keeps the current hand-off text.
- `/sdd-fix` Fast lane stops editing. For each claimed group it writes a
  mini-brief in the `fix-<id>-<slug>` worktree it already provisions (same
  `--brief-key <issue-short-id> --base-branch <base_branch>` call that
  `/sdd-brief` uses, so the tree and branch names are identical), commits it,
  pushes the branch, launches the worker detached and reports the issue as
  handed off to `/sdd-done <KEY>`.
- `/sdd-fix` SDD lane, after `/sdd-task`, launches
  `parrot sdd launch worker FEAT-<NNN> --tmux --detach` instead of implementing
  in-session. Its hand-off rule already exists (step 7, "SDD-lane hand-off").
- `sdd-worker` gains a light profile selected for a one-task brief.
- `/sdd-done` Brief Lane becomes the place where a fix group is pushed, PR'd
  and its ledger issues closed.
- A parallel cap limits how many fix workers one `/sdd-fix` run starts.

✅ **Pros:**
- Reuses the sandbox, roster, fidelity gate, fallback loop, telemetry and tmux
  reattach that features already have; no second orchestrator to maintain.
- One mechanism for `/sdd-brief`, Fast lane and SDD lane.
- The expensive session does research + contract only, then exits.
- Mostly prompt-asset changes plus small Python deltas (brief metadata, cap,
  profile signal).

❌ **Cons:**
- A Sonnet orchestrator per fix is overhead for a one-line lint fix; the light
  profile mitigates, does not remove it.
- The fix is no longer end-to-end in one command: a human (or a later session)
  runs `/sdd-done <KEY>`.
- Mini-brief authoring adds a task file + index to what used to be a bare
  commit; trivially small fixes get more ceremony.
- Launch from an auto-mode agent session can be refused; then the user runs
  the printed command.

📊 **Effort:** Medium

📦 **Libraries / Tools:**
| Package | Purpose | Notes |
|---|---|---|
| `tmux` | Detached worker sessions | Already required by `launch worker --tmux` |
| `click` | CLI options for cap / profile | Already used by `launch_cli.py` |

🔗 **Existing Code to Reuse:**
- `packages/ai-parrot/src/parrot/sdd/launch_cli.py` — `worker` command (`--tmux`, `--detach`, `--env`, passthrough `claude_args`)
- `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py` — `launch()`, `resolve_feature()`, `_resolve_briefs()`, `tmux_session_name()`, duplicate-worker guard
- `packages/ai-parrot/src/parrot/sdd/scripts/brief_meta.py` — `BriefMeta`, `brief_task_id()`, `write_brief_index()`
- `.claude/agents/sdd-worker.md` §1b Brief Lane, Orchestrator Loop, Fallback loop
- `.claude/commands/sdd-done.md` §2b Brief Lane + brief ledger close
- `sdd/templates/brief.md`, `sdd/templates/task.md`

---

### Option B: Direct MCP dispatch from the invoking session

The `/sdd-fix` or `/sdd-brief` session calls `coder_begin_execution` →
`coder_plan` → `coder_run_chunk` → `coder_wait` → `coder_merge` itself, with no
worker and no tmux. A shared "mini-orchestrator" section is added to both
command prompts.

✅ **Pros:**
- No tmux, no second process, no `/sdd-done` hand-off: one command end to end.
- No Sonnet orchestrator cost; the seat does the writing.
- Two-key close stays where it is today.

❌ **Cons:**
- The expensive model stays alive and waiting during the whole build — the
  cost this feature exists to remove.
- Duplicates the worker's orchestration contract (state, merge, review,
  retries, fallback) in two more prompts and all their twins; they will drift.
- The invoking session is unsandboxed; coders are isolated but merge,
  validation and SDD state run in an ordinary session.
- Rejected in discovery (orchestrator = `sdd-worker` in tmux).

📊 **Effort:** Medium

📦 **Libraries / Tools:**
| Package | Purpose | Notes |
|---|---|---|
| `parrot-sdd-coder` MCP server | Coder dispatch | Already registered in `.mcp.json` |

🔗 **Existing Code to Reuse:**
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/toolkit.py` — the `coder_*` tools
- `.claude/agents/sdd-worker.md` Orchestrator Loop — text to copy

---

### Option C: LLM-free fix runner (`parrot sdd fix run`)

A deterministic Python command drains Fast-lane groups without any LLM
orchestrator: it claims, provisions the worktree, renders a task from the
ledger issue (`about` symbol + `files` + body), dispatches one coder through
the `sdd_coder` engine in-process, runs the validation commands and the
fidelity gate, pushes and opens the PR, closes by the two keys. A model is
involved only as the coder seat.

✅ **Pros:**
- Cheapest possible: zero orchestrator tokens, zero thinking-model tokens.
- End to end and unattended; trivially cron-able to keep the ledger drained.
- Deterministic control flow is testable with ordinary pytest.

❌ **Cons:**
- A ledger issue alone is rarely a sufficient Codebase Contract; without a
  research pass the coder guesses, and there is no orchestrator to catch it or
  to fall back to.
- New kernel-level code path next to `engine.py` (245 KB) — the largest effort
  and the largest new surface.
- Pushing and PR creation from an unattended process needs its own safety
  story; no adversarial review at all.
- Does nothing for `/sdd-brief` or the SDD lane.

📊 **Effort:** High

📦 **Libraries / Tools:**
| Package | Purpose | Notes |
|---|---|---|
| `click` | New `parrot sdd fix run` command | Already a dependency |

🔗 **Existing Code to Reuse:**
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py`, `roster.py`, `fidelity.py`
- `wikitoolkit ledger plan-fix --json` — group/lane planning

---

## Recommendation

**Option A** is recommended because the path already exists end to end for
briefs (launcher → worker Brief Lane → `/sdd-done` Brief Lane) and the missing
pieces are small: the Fast lane does not emit a brief, neither command launches
by default, and nothing caps or lightens the worker for small work. Option B
keeps the expensive model waiting, which is the exact cost being removed, and
forks the orchestration contract. Option C is the cheapest at runtime but moves
the research step — the part a thinking model is actually good for — out of the
loop, and it is the largest build.

What is traded off: a fix is no longer finished by one command. `/sdd-fix`
ends at "handed off", and `/sdd-done <KEY>` (host) pushes, opens the PR and
closes the issue. That is acceptable because the SDD lane already works this
way and the worker sandbox cannot push anyway. The per-fix orchestrator cost is
accepted for v1 and bounded by the light profile; Option C stays available
later as a specialization for `lint`-class issues if telemetry shows the
orchestrator dominates the cost.

---

## Feature Description

### User-Facing Behavior

**`/sdd-brief <source>`** — unchanged through step 11 (research, Q&A,
worktree, brief + tasks, commit, push). Step 12 then launches
`parrot sdd launch worker <KEY> --tmux --detach` and prints the tmux session
name, the attach command and `/sdd-done <KEY>` as the closing step.
`/sdd-brief … --inline` prints today's hand-off and launches nothing.

**`/sdd-fix`** — plan, select, claim and prime are unchanged. Then per group:

- **Fast lane**: the session writes a mini-brief in the `fix-<id>-<slug>`
  worktree (root cause, one verified `path:line` anchor, one task file with a
  Codebase Contract and validation commands), commits and pushes it, launches
  the worker detached and reports
  `handed off to /sdd-done <KEY> (tmux: <session>)`. No edit, no PR, no close
  in this session.
- **SDD lane**: spec + tasks as today, then
  `parrot sdd launch worker FEAT-<NNN> --tmux --detach`; reported as handed off
  to `/sdd-done FEAT-<NNN>`.
- `/sdd-fix … --inline` keeps today's behaviour for every selected group.
- With several groups, at most *N* workers are started (the cap); groups beyond
  the cap are not claimed and are listed as "not started (worker cap)".

**Output** gains, per group: worker session name, attach command, closing
command. A launch that could not be performed by the session prints the exact
command for the user to run with `!`.

**`/sdd-done <KEY>`** — for a fix-group brief it verifies the tasks, runs the
validation commands, pushes, opens the PR against `base_branch`, and handles
the ledger issues of the brief (all of them, not one).

### Internal Behavior

1. **Mini-brief authoring (Fast lane).** The invoking session does the
   thinking-model part only: read the issue(s), confirm the root cause against
   the code, write the task with a verified Codebase Contract. It reuses the
   `/sdd-brief` artifact steps (template, `parrot sdd brief write-index`,
   `parrot sdd task graph`) in a no-interview, light-research mode. The
   research floor of `/sdd-brief` (root-cause paragraph + one verified anchor)
   applies; a group that cannot meet it falls back to inline or is released.
2. **Issue linkage.** A Fast-lane group can hold several issues on one file;
   the brief frontmatter holds one `ledger_issue`. Each task carries
   `` **Discovered-from**: `issue:<id>` `` (the link the SDD lane already
   uses), and the brief records every issue of the group plus the actor that
   claimed them, so `/sdd-done` can close with the claiming actor.
3. **Launch.** The command runs the launcher with `--tmux --detach`. The
   launcher already resolves a brief KEY to its worktree, refuses a duplicate
   worker for the same key, and returns after the worker starts.
4. **Profile selection.** The worker picks the light profile when the resolved
   index is a brief with exactly one task and no issue of the group is
   `critical` or a `vulnerability`. The orchestrator stays on Sonnet in both
   profiles; only the review changes. Light = the task's validation commands, the
   fidelity gate and one in-process reviewer pass; the external adversarial
   reviewer and the checkpoint/compaction machinery are skipped. Everything
   else runs the full profile.
5. **Cap.** Before claiming the next group `/sdd-fix` counts live fix workers
   (tmux sessions of the launcher's naming scheme whose worker is alive) and
   stops when the cap is reached. The cap is a key in `sdd/config.json`
   (default 3 when absent; no command flag). Claims stay "immediately before
   executing", so nothing beyond the cap is ever claimed.
6. **Close.** The claim survives the session as a hand-off. `/sdd-done <KEY>`
   applies the same two keys (asserted resolved by a `done` task that cites the
   issue AND a file of the issue in the diff) with the actor recorded in the
   brief, and follows the brief rule for timing: the issue closes only after a
   confirmed merge; a PR-only finish prints the close command next to the PR
   URL. An issue that fails a key is unclaimed with the reason.
7. **Inline exception.** A group whose finding a configured linter fixes by
   itself (for example `ruff check --fix`) is fixed inline as today — no brief,
   no worker. Every other Fast-lane group is delegated. The decision is
   kind-driven and made by the fix planner, not by the command: the planner
   already derives `lane` from each issue's `kind`, severity and files
   (`fix_planner.decide_lane`), and reports inline vs delegated the same way.

### Edge Cases & Error Handling

- **Launch refused or impossible** (auto mode denies it, no tmux, sandbox
  preflight fails): print the exact `parrot sdd launch worker …` line, keep the
  brief and the claim, report "launch pending". With no tmux at all, fall back
  to inline for that group and say so.
- **`parrot-sdd-coder` server unavailable**: the worker's sequential fallback
  loop implements the task itself — unchanged.
- **Coder fails the fidelity gate / validation after retries**: worker
  fallback, then `done-with-issues`; `/sdd-done` refuses the brief and the
  issue stays claimed until a human unclaims or re-runs.
- **Worker dies** (dead pane): the launcher already reports a dead worker on
  re-launch; the claim is still held — the hand-off report must name the
  unclaim command so nothing stays claimed silently.
- **Duplicate launch** for the same key: the launcher attaches/reports instead
  of starting a second worker.
- **Research floor not met** for a Fast-lane group: do not create a brief;
  unclaim with the reason (or fix inline under `--inline`).
- **Stale plan**: the claim is still authoritative; a failed claim drops the
  issue before any brief is written.
- **Hotfix brief on `main`**: launches the same way; `/sdd-done` still never
  merges into `main`.
- **Mixed batch**: Fast and SDD groups share the cap.
- **Group sibling added later**: scope is fixed at claim time, as today.

---

## Capabilities

### New Capabilities
- `brief-default-worker-launch`: `/sdd-brief` launches the detached worker at hand-off; `--inline` opts out. *If not built*: briefs keep being implemented by the thinking model in an unsandboxed session.
- `fix-fast-lane-mini-brief`: the Fast lane emits a one-task brief (task file + per-brief index) instead of editing. *If not built*: a Fast-lane fix has no task a coder seat can consume, so it cannot be delegated.
- `fix-delegated-dispatch`: both `/sdd-fix` lanes launch a detached worker and hand the claim off; `--inline` and an automatic inline fallback remain. *If not built*: `/sdd-fix` keeps building with the invoking model.
- `brief-multi-issue-ledger-link`: a brief records every ledger issue of its group and the claiming actor. *If not built*: `/sdd-done` cannot close a multi-issue group, and its close is refused because the issue is claimed by the `/sdd-fix` session actor.
- `fix-worker-parallel-cap`: a configurable maximum of concurrently started fix workers per run. *If not built*: `--top N` starts N sandboxed sessions at once and exhausts seats and the shared environment.
- `ledger-lint-kind`: a `lint` issue kind, filed by `sdd-worker` for linter-autofixable findings, that the fix planner routes to an inline fix. *If not built*: either every Fast-lane group pays a brief + worker for a one-command autofix, or none is delegated.
- `worker-light-profile`: reduced review/orchestration for a one-task, non-critical brief. *If not built*: every lint fix pays the full adversarial review, eroding the saving that motivates the feature.

### Modified Capabilities
- `sdd-fix-ledger-lane` (`sdd/specs/sdd-fix-ledger-lane.spec.md`): steps 5–7 (route, close, release) change from inline build to delegate + hand-off.
- `sdd-fix-brief-change` (`sdd/specs/sdd-fix-brief-change.spec.md`): the Fast-lane worktree is kept; PR creation and worktree reaping move to `/sdd-done`.
- `sdd-brief-hotfix-flow` (`sdd/specs/sdd-brief-hotfix-flow.spec.md`): step 12 hand-off; brief frontmatter gains group issues + claim actor.
- `/sdd-done` Brief Lane: closes every issue of a fix-group brief by the two keys.

### Deferred Capabilities
- Deferred: `llm-free-fix-runner` (Option C) — justified if feedback telemetry shows the orchestrator dominates the cost of `lint`-class fixes.
- Deferred: `single-worker-batch-drain` — one worker draining many briefs; justified if the cap proves too small and orchestrator count becomes the bottleneck.
- Deferred: `auto-sdd-done-on-worker-exit` — unattended push/PR/close when the worker ends; justified once host-side push from a completion hook has a reviewed safety story.
- Deferred: `severity-heuristic-routing` — the command choosing inline vs delegated by issue kind; discovery chose "default with escape" instead.

---

## Impact & Integration

| Affected Component | Impact Type | Notes |
|---|---|---|
| `.claude/commands/sdd-fix.md` (+ `.agent/workflows/`, `.agents/skills/`, `_assets/` twins) | modifies | Steps 5–7 and Output; new `--inline`; cap |
| `.claude/commands/sdd-brief.md` (+ twins) | modifies | Step 12 launches by default; `--inline`; fix-group mode |
| `.claude/agents/sdd-worker.md` (+ `.agent/`, `.agents/`, `.codex/`, `_assets/` twins) | modifies | Light profile selection and its review path |
| `.claude/commands/sdd-done.md` (+ twins) | modifies | Brief Lane: multi-issue close with recorded actor |
| `parrot/sdd/scripts/brief_meta.py` | extends | Frontmatter fields for group issues and claim actor; index header |
| `sdd/templates/brief.md` | modifies | New frontmatter keys |
| `parrot/flows/dev_loop/feature_launcher.py` / `parrot/sdd/launch_cli.py` | extends | Live-worker count for the cap; profile signal to the worker (env) |
| `sdd/config.json` (+ `parrot/sdd/config.py`) | extends | Cap setting (default 3) |
| `parrot/knowledge/wiki/ledger/events.py`, `fix_planner.py` | extends | New `lint` kind; kind-driven inline/delegated decision per group; every `--kind` choice list (CLI, MCP `ledger_open`, `sdd-worker` prompt) gains it |
| `docs/sdd/WORKFLOW.md`, `sdd/WORKFLOW.md`, `CLAUDE.md` | modifies | Fix-lane description; `/sdd-fix` no longer opens the Fast-lane PR itself |
| Release smoke (`smoke-sdd-foreign` scenarios) | depends on | Any new `parrot sdd` helper needs a scenario entry |

No breaking change for a user who passes `--inline`. Behaviour change by
default: `/sdd-fix` no longer ends with a PR URL and closed issues.

---

## Code Context

### User-Provided Code

None.

### Verified Codebase References

#### Classes & Signatures
```python
# From packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py:39
@dataclass(frozen=True)
class FeatureRef:
    feature_id: str
    slug: str
    spec: str
    index: str
    worktree: str | None = None  # set for a brief            # line 46
    @property
    def is_brief(self) -> bool: ...                            # line 49
    @property
    def prompt_id(self) -> str: ...                            # line 55

def resolve_feature(primary: Path, key: str) -> FeatureRef: ...          # line 435
def _resolve_briefs(primary: Path, key: str) -> list[FeatureRef]: ...    # line 488
def _reattach_brief_branch(primary: Path, key: str) -> list[FeatureRef]: ...  # line 527
def tmux_session_name(feature_id: str, slug: str) -> str: ...            # line 662
def tmux_session_exists(name: str) -> bool: ...                          # line 715
def _dead_worker_status(name: str) -> str | None: ...                    # line 732

def launch(                                                              # line 868
    key: str, *, tmux: bool, detach: bool, sandbox: str | None,
    allowed_domains: Sequence[str], no_upstream: bool, claude_args: Sequence[str],
    base_env: Mapping[str, str] | None = None, gh_token: bool = True,
    host: Literal["claude", "google"] = "claude",
    extra_env: Mapping[str, str] | None = None,
) -> int: ...
# line 960: "A brief: /sdd-brief already provisioned its worktree; never create one here."

def launch_session(initial_prompt: str, *, cwd: Path, claude_args: Sequence[str] = (),
                   base_env: Mapping[str, str] | None = None,
                   host: Literal["claude", "google"] = "claude") -> int: ...  # line 1160
```

```python
# From packages/ai-parrot/src/parrot/sdd/launch_cli.py
@launch.command("worker", ...)   # line 31 — options: --tmux, --detach (requires --tmux), --sandbox,
def worker(...): ...             # line 49   --sandbox-allow-domain, --no-upstream, --no-gh-token, --host, --env
def brief(ctx, host, source, rest): ...   # line 109 — opens a session running `/sdd-brief SOURCE`
def fix(ctx, host, rest): ...             # line 118 — opens a session running `/sdd-fix …`
```

```python
# From packages/ai-parrot/src/parrot/sdd/scripts/brief_meta.py:86
class BriefMeta(BaseModel):
    kind: Literal["brief"]
    slug: str
    key: str
    base_branch: str
    source: BriefSource
    jira_issue_key: str | None = None
    ledger_issue: str | None = None      # line 95 — ONE issue
    created: str

def brief_task_id(meta: BriefMeta, n: int) -> str: ...                                   # line 211 → HOTFIX-<KEY>-<n>
def write_brief_index(meta: BriefMeta, tasks: list[dict[str, Any]], worktree_root: Path) -> Path: ...  # line 218
```

#### Verified Imports
```python
from parrot.flows.dev_loop import feature_launcher   # used at launch_cli.py:67
```

#### Key Attributes & Constants
- `sdd-worker` frontmatter `model: sonnet` (`.claude/agents/sdd-worker.md:23`)
- `sdd-worker` §1b Brief Lane (`.claude/agents/sdd-worker.md:217`) — in-place closure with `jq`, no `parrot sdd task close`
- `sdd-worker` "Fallback: Sequential Loop (no parrot-sdd-coder server)" (`.claude/agents/sdd-worker.md:515`)
- `sdd-worker` adversarial code review before push (`.claude/agents/sdd-worker.md:679`)
- `/sdd-fix` Fast lane (`.claude/commands/sdd-fix.md:76`), SDD lane (`:90`), Close (`:99`)
- `/sdd-fix` session actor `agent:sdd-fix:<8 hex>` (step 3)
- `/sdd-brief` ledger claim `--actor agent:sdd-brief` (`.claude/commands/sdd-brief.md:73`)
- `/sdd-brief` step 12 Hand Off (`.claude/commands/sdd-brief.md:172`)
- `/sdd-done` §2b Brief Lane (`.claude/commands/sdd-done.md:115`); brief ledger close with `--actor agent:sdd-brief`, only after a confirmed merge (`:703-707`)
- Fast-lane and `/sdd-brief` worktrees use the same call: `parrot sdd worktree ensure --json --slug <slug> --brief-key <KEY> --base-branch <base>`
- Coder task-id pattern accepts `HOTFIX-<KEY>-<n>` (`sdd_coder/models.py:114-116`)
- `sdd/config.json`: `base_branch: dev`, `hotfix_base: main`, `reviewer: codex`
- `IssueKind = Literal["bug", "tech_debt", "feature_gap", "vulnerability"]` (`packages/ai-parrot/src/parrot/knowledge/wiki/ledger/events.py:22`)
- `decide_lane(group: FixGroup, *, override: Lane | None = None) -> tuple[Lane, str]` (`packages/ai-parrot/src/parrot/knowledge/wiki/ledger/fix_planner.py:165`) — fast only for minor/low `tech_debt` confined to one file
- `sdd-worker` files deferred findings with `--kind bug|tech_debt|feature_gap|vulnerability` (`.claude/agents/sdd-worker.md:721`)

### Does NOT Exist (Anti-Hallucination)
- ~~`--inline` / `--coder` flag on `/sdd-fix` or `/sdd-brief`~~ — no such flag today
- ~~any mention of `sdd-coder`, `sdd-worker` or `launch worker` in `.claude/commands/sdd-fix.md`~~ — the file has none
- ~~a concurrency / max-workers setting in `feature_launcher.py` or `sdd/config.json`~~ — not present
- ~~a "light" / single-task review profile in `sdd-worker.md`~~ — one profile only
- ~~`BriefMeta.actor`, `BriefMeta.ledger_issues` (plural)~~ — the model has a single `ledger_issue` and no actor
- ~~an issue kind `lint` (or any kind meaning "linter-autofixable")~~ — `IssueKind` has four values only
- ~~an inline/delegated field in the FixPlan~~ — groups carry `lane` and `lane_reason` only
- ~~`parrot sdd fix run`~~ — `parrot sdd launch fix` only opens an interactive `/sdd-fix` session
- ~~`scripts/sdd/brief_meta.py` in this repo~~ — here it is `packages/ai-parrot/src/parrot/sdd/scripts/brief_meta.py` (the wiki lists the `scripts/sdd/` copy of sibling repos)

---

## Parallelism Assessment

- **Internal parallelism**: Limited. Four prompt assets (`sdd-fix`, `sdd-brief`, `sdd-worker`, `sdd-done`) are independent files, but each has 3–4 twins regenerated by the same asset-sync step, and the brief-metadata change is a prerequisite of the `sdd-fix` and `sdd-done` edits.
- **Cross-feature independence**: Conflicts with any in-flight spec that edits `sdd-worker.md`, `sdd-fix.md` or `feature_launcher.py` (the dev-loop / sandbox features touch these often). Check open `feat-*` branches for those files before starting.
- **Recommended isolation**: `per-spec`
- **Rationale**: Shared regenerated asset twins make parallel sub-worktrees collide on `_assets/`; a sequential order (brief metadata → launcher/cap → worker profile → `/sdd-brief` → `/sdd-fix` → `/sdd-done` → docs) is short and conflict-free.

---

## Open Questions

- [x] Who orchestrates the coders? — *Owner: Jesus Lara*: `sdd-worker` in tmux, like a regular feature.
- [x] How does the Fast lane obtain a task? — *Owner: Jesus Lara*: a materialized mini-brief (`HOTFIX-<id>-1`).
- [x] Default or opt-in? — *Owner: Jesus Lara*: default, with an escape flag and automatic inline fallback.
- [x] Wait or detach? — *Owner: Jesus Lara*: detach + hand-off to `/sdd-done <KEY>`.
- [x] Batches? — *Owner: Jesus Lara*: one worker per group, parallel, with a cap.
- [x] Profile for one-task briefs? — *Owner: Jesus Lara*: light profile.
- [x] Coder failure? — *Owner: Jesus Lara*: the worker's existing fallback.
- [x] Close timing: `/sdd-fix` closes on the PR commit, the brief lane only after a confirmed merge. Which rule does a fix-group brief follow? — *Owner: Jesus Lara*: the brief rule — close only after a confirmed merge; a PR-only finish prints the close command.
- [x] Light profile orchestrator model: keep Sonnet and only reduce review, or also pass a cheaper model to the launcher for one-task briefs? — *Owner: Jesus Lara*: keep Sonnet; the light profile only reduces review.
- [x] Cap default and where it lives. — *Owner: Jesus Lara*: a key in `sdd/config.json` only (no flag); default 3 when the key is absent.
- [x] Groups beyond the cap: leave unclaimed for the next run, or write their briefs now and print the launch lines? — *Owner: Jesus Lara*: leave them unclaimed; report "not started (worker cap)".
- [x] Is a mini-brief worth it for a pure `ruff`-autofixable finding, or should that class stay inline automatically? — *Owner: Jesus Lara*: it probably stays inline — a linter-autofixable group is fixed inline without a brief or a worker. Tentative: the spec defines the exact test for "autofixable".
- [x] Claim ownership across the hand-off: record the `/sdd-fix` actor in the brief, or re-claim under a stable actor? — *Owner: Jesus Lara*: record the claiming actor (and the group's issue list) in the brief frontmatter; `/sdd-done` closes or unclaims with that actor. The claim is never released in between.
- [x] Can an auto-mode session run `parrot sdd launch worker … --tmux --detach` itself, or must the command always print the line for the user? — *Owner: Jesus Lara*: the session launches the worker itself; printing the line is only the fallback when the launch fails.
- [x] How is "linter-autofixable" detected for the inline exception? — *Owner: Jesus Lara*: by the ledger issue `kind`, the same mechanism that already routes lanes — `sdd-worker` assigns `kind` when it files a finding and `fix_planner.decide_lane` reads it. No ad-hoc detection in the command (no dry `ruff` run).
- [x] The four existing kinds (`bug|tech_debt|feature_gap|vulnerability`) cannot tell a linter-autofixable finding from any other `tech_debt`. Add a kind value? — *Owner: Jesus Lara*: yes — add `lint` to `IssueKind`; `sdd-worker` files linter-autofixable findings with it, and the planner emits the inline/delegated decision per group next to `lane`. Issues already filed as `tech_debt` stay delegated.
