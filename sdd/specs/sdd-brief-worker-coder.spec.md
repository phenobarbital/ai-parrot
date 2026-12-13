---
type: feature
base_branch: dev
projects: [sdd-tooling, docs]
tags: [sdd-brief, sdd-fix, sdd-worker, sdd-coder, dev-seats, tmux]
docs:
  policy: required
  pages:
    - wiki/sdd-tooling/sdd/delegated-fix-lane.md
    - wiki/sdd-tooling/sdd/ledger-fix-groups.md
  api_modules:
    - parrot.knowledge.wiki.ledger.fix_planner
    - parrot.sdd.scripts.brief_meta
---

# Feature Specification: /sdd-brief and /sdd-fix build through sdd-worker + sdd-coder seats

**Feature ID**: FEAT-965
**Date**: 2026-12-04
**Author**: Jesus Lara
**Status**: approved
**Target version**: next minor

---

## 1. Motivation & Business Requirements

### Problem Statement

Only `sdd-worker` dispatches `sdd-coder`. The two fix entry points build code
in the session that invoked them:

- **`/sdd-fix`** implements inline in both lanes ("Edit inside `<wt>`, then
  test from `<wt>`", `.claude/commands/sdd-fix.md:76`; "implement and validate
  the task in that worktree before step 6", `:96`). The file never mentions
  `sdd-coder`, `sdd-worker` or `launch worker`.
- **`/sdd-brief`** stops at a hand-off that only *offers* a worker
  (`.claude/commands/sdd-brief.md:172-183`); in practice the invoking session
  implements the brief itself.

Consequences: (1) a thinking model (Opus / Fable) writes code a developer seat
could write — most fixes are self-explanatory; (2) the build runs in an
unsandboxed interactive session; (3) the `parrot-sdd-coder` roster, fidelity
gate and feedback telemetry are unused by the highest-frequency SDD entry point.

The worker path for briefs already exists end to end — `sdd-worker` Brief Lane
(`.claude/agents/sdd-worker.md:217`), `feature_launcher.resolve_feature`
(`feature_launcher.py:435`), `/sdd-done` Brief Lane
(`.claude/commands/sdd-done.md:115`). What is missing: neither command uses it
by default, and `/sdd-fix` produces nothing a worker can consume.

### Goals

- G1. `/sdd-brief` launches a detached `sdd-worker` (tmux) at hand-off by
  default; `--inline` keeps today's hand-off.
- G2. `/sdd-fix` Fast lane materializes a one-task mini-brief and launches a
  detached worker instead of editing; the SDD lane launches a detached worker
  after `/sdd-task`. `--inline` keeps today's behaviour for every selected group.
- G3. The invoking session never waits on a worker: it ends with the issue
  claimed and reported as handed off to `/sdd-done <KEY>`.
- G4. A fix-group brief records every ledger issue of its group and the actor
  that claimed them; `/sdd-done` closes (after a confirmed merge) or unclaims
  with that actor.
- G5. One `/sdd-fix` run starts at most `fix_max_workers` workers (a
  `sdd/config.json` key, default 3); groups beyond the cap stay unclaimed.
- G6. A one-task, non-critical, non-hotfix brief runs the worker's light review
  profile; the orchestrator stays on Sonnet in both profiles.
- G7. A linter-autofixable finding is filed with a new ledger issue kind
  `lint`; the fix planner marks such a group `inline` and `/sdd-fix` fixes it
  without a brief or a worker.
- G8. When the worker cannot be launched the command degrades: no `tmux` →
  inline for that group; any other launch failure → print the exact launch
  line and keep the brief and the claim.

### Non-Goals (explicitly out of scope)

- Direct `coder_*` MCP dispatch from the invoking session — rejected in
  brainstorm (Option B): the expensive model keeps waiting and the
  orchestration contract forks.
- Changing the coder engine, the roster, the fidelity gate or the worker's
  coder-failure fallback (the existing fallback is the chosen behaviour).
- A cheaper orchestrator model for the light profile (decided: keep Sonnet).
- A command flag for the cap (decided: `sdd/config.json` only).
- Re-classifying issues already filed as `tech_debt`; they stay delegated.
- Deferred: `llm-free-fix-runner` — justified if feedback telemetry shows the orchestrator dominates the cost of `lint`-class fixes.
- Deferred: `single-worker-batch-drain` — one worker draining many briefs; justified if the cap proves too small and orchestrator count becomes the bottleneck.
- Deferred: `auto-sdd-done-on-worker-exit` — unattended push/PR/close when the worker ends; justified once host-side push from a completion hook has a reviewed safety story.
- Deferred: `severity-heuristic-routing` — the command choosing inline vs delegated by severity; discovery chose "default with escape" plus the `lint` kind instead.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:19354976ceee123ffb31945c9d34cd28f5b015d5e08673cdc345b268436e44c5 evaluation_digest=sha256:06b11d17b1b03005d15ba52f6dab9670fcae2aaa6991452fcebd08848ff798ca rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

The per-brief worktree becomes the single unit of delegated fix work and
`parrot sdd launch worker <KEY> --tmux --detach` the single dispatcher.

**`/sdd-brief <source>`** — unchanged through step 11. Step 12 launches the
worker detached and prints the tmux session, the attach command and
`/sdd-done <KEY>`. `--inline` prints today's hand-off and launches nothing. A
ledger-sourced brief now also records `ledger_issues` and `claim_actor`.

**`/sdd-fix`** — plan, select, claim and prime are unchanged, except that the
plan contract is `planner_version == "2"` and each group carries `execution`
(`inline` | `delegated`). Per claimed group:

- `execution == "inline"` (a `lint`-only Fast-lane group) or `--inline`: today's
  behaviour, unchanged (edit, test, PR, close at the PR commit, reap).
- Fast lane, delegated: write a mini-brief in the `fix-<id>-<slug>` worktree
  (root cause, one verified `path:line` anchor, one task file with a Codebase
  Contract, validation commands and one `Discovered-from` line per issue),
  build its index, commit, push, launch the worker detached, report
  `handed off to /sdd-done <KEY> (tmux: <session>)`. No edit, no PR, no close.
- SDD lane, delegated: spec + tasks as today, then
  `parrot sdd launch worker FEAT-<NNN> --tmux --detach`; reported as handed off
  to `/sdd-done FEAT-<NNN>` (the existing SDD-lane hand-off rule).
- Before claiming each delegated group the command reads
  `parrot sdd launch workers --json`; with `available == 0` it claims nothing
  more and lists the remaining groups as `not started (worker cap)`.

**`sdd-worker`** reads `review_profile` from the per-brief index header. `light`
(valid only for a brief with exactly one task) skips the review-boundary
checkpoint/compaction step and the external adversarial cross-check, and runs
one `code-reviewer` pass; `full` is today's behaviour. The model is unchanged.
The worker files linter-autofixable deferred findings with `--kind lint`.

**`/sdd-done <KEY>`** — Brief Lane: after verifying tasks and validation it
dry-runs the two-key check over every issue the brief's tasks cite. Issues that
pass close only after a confirmed merge, with the brief's `claim_actor`; a
PR-only finish prints one close command per issue. Issues that fail a key are
unclaimed with the reason and that actor.

### Component Diagram

```
/sdd-fix ──plan-fix (v2: lane + execution)──→ per group
   │  inline ───────────────→ edit · PR · close (unchanged)
   │  delegated (fast) ─→ mini-brief in fix-<id>-<slug> ─┐
   │  delegated (sdd)  ─→ spec + tasks ──────────────────┤
/sdd-brief ─→ brief in hotfix-/fix- worktree ────────────┤
                                                         ▼
                    parrot sdd launch workers --json  (cap gate, /sdd-fix only)
                    parrot sdd launch worker <KEY> --tmux --detach
                                                         ▼
                 sdd-worker (Sonnet, sandbox) ─→ sdd-coder seats
                   review_profile: light | full
                                                         ▼
                 /sdd-done <KEY> (host): push · PR · two-key close/unclaim
                                          with claim_actor, after merge
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `IssueKind` (ledger events) | extends | adds `lint` |
| `fix_planner` | extends | `execution` per group; `PLANNER_VERSION = "2"`; `lint` is a Fast-lane kind |
| `wikitoolkit ledger` CLI + MCP `ledger_open` / `ledger_ready` | modifies | `--kind` choices and field descriptions gain `lint`; golden MCP manifests regenerated |
| `BriefMeta` / `write_brief_index` | extends | `ledger_issues`, `claim_actor`; index header `review_profile`, `ledger_issues`, `claim_actor` |
| `SddConfig` | extends | `fix_max_workers` |
| `feature_launcher` / `launch_cli` | extends | live-worker listing; `parrot sdd launch workers` |
| `close_resolved_issues` | modifies | understands a per-brief index |
| `/sdd-fix`, `/sdd-brief`, `/sdd-done` (3 twins each) | modifies | see Overview |
| `sdd-worker` (4 twins) | modifies | light profile; `--kind lint` |
| `_assets/` copies | regenerated | `scripts/sdd/check_asset_sync.py --write` |

### Data Models

```python
# ledger/events.py
IssueKind = Literal["bug", "tech_debt", "feature_gap", "vulnerability", "lint"]

# ledger/fix_planner.py
Execution = Literal["inline", "delegated"]
class FixGroup(BaseModel):
    ...
    execution: Execution = "delegated"
    execution_reason: str = ""

# sdd/scripts/brief_meta.py
ReviewProfile = Literal["light", "full"]
class BriefMeta(BaseModel):
    ...
    ledger_issues: list[str] = Field(default_factory=list)
    claim_actor: str | None = None

# sdd/config.py
class SddConfig(BaseModel):
    ...
    fix_max_workers: int = Field(default=3, ge=1)
```

Per-brief index header gains `"review_profile": "light" | "full"`,
`"ledger_issues": [...]`, `"claim_actor": "<actor>" | null`.

`parrot sdd launch workers --json` prints
`{"live": ["<tmux session>", ...], "cap": <int>, "available": <int>}`.

### New Public Interfaces

See the Interface Skeletons in §3. New CLI surface: `parrot sdd launch workers
[--json]`; `parrot sdd brief write-index … [--max-severity S] [--kind K]…`.

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: ledger-lint-kind | R6 | `IssueKind` — verified: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/events.py:22`; `click.Choice` lists — `…/wiki/cli.py:3369`; field descriptions — `…/ledger/operations.py:31` | G7, AC1 | one literal value at 7 existing sites + regenerated goldens | ~10 |
| M2: planner-execution | R7 | `decide_lane`, `FixGroup` — verified: `…/ledger/fix_planner.py:165`, `:58`. Nothing reports inline vs delegated: Does NOT Exist "inline/delegated field in the FixPlan" (query: `grep -n "execution\|inline\|delegat" packages/ai-parrot/src/parrot/knowledge/wiki/ledger/fix_planner.py`) | G7, AC2, AC3 | 2 fields, 1 constant, 1 function | ~30 |
| M3: brief-group-metadata | R7 | `BriefMeta`, `write_brief_index`, `main` — verified: `packages/ai-parrot/src/parrot/sdd/scripts/brief_meta.py:86`, `:218`, `:266`. Does NOT Exist `BriefMeta.claim_actor` / `BriefMeta.ledger_issues` (query: `grep -n "actor\|ledger_issues\|review_profile" …/brief_meta.py`) | G4, G6, AC4, AC5 | 2 fields, 1 property, 1 function, 3 header keys, 2 CLI options | ~55 |
| M4: fix-worker-cap | R7 | `tmux_session_exists`, `_session_path`, `_dead_worker_status` — verified: `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py:715`, `:688`, `:732`; `SddConfig` — `packages/ai-parrot/src/parrot/sdd/config.py:48`; `launch` group — `packages/ai-parrot/src/parrot/sdd/launch_cli.py:26`. Does NOT Exist "concurrency / max-workers setting" (query: `grep -n "max_concurrent\|MAX_WORKERS\|concurrency" …/feature_launcher.py`) | G5, AC6, AC7 | 1 config field, 1 function, 1 CLI command | ~55 |
| M5: closeout-brief-index | R6 | `close_resolved_issues`, `_task_file` — verified: `packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py:150`, `:92` | G4, AC8 | task-file lookup by index `file`; brief "verified" rule | ~20 |
| M6: worker-light-profile | R6 | `sdd-worker` §1b + Completion — verified: `.claude/agents/sdd-worker.md:217`, `:636` | G6, G7, AC9 | prompt text in 4 twins | n/a (docs) |
| M7: brief-default-launch | R6 | `/sdd-brief` step 12 — verified: `.claude/commands/sdd-brief.md:172`; `launch worker` — `…/launch_cli.py:31` | G1, G3, G8, AC10 | prompt text in 3 twins | n/a (docs) |
| M8: fix-delegated-dispatch | R6 | `/sdd-fix` steps 1, 5–7 — verified: `.claude/commands/sdd-fix.md:44`, `:76`, `:90`, `:99`; `/sdd-brief` steps 5–11 | G2, G3, G5, G7, G8, AC11–AC13 | prompt text in 3 twins | n/a (docs) |
| M9: done-brief-group-close | R6 | `/sdd-done` §2b + brief ledger close — verified: `.claude/commands/sdd-done.md:115`, `:703`; `parrot sdd closeout resolve-issues` — `packages/ai-parrot/src/parrot/sdd/cli.py:331` | G4, AC14 | prompt text in 3 twins | n/a (docs) |
| M10: docs-and-assets | R7 | `scripts/sdd/check_asset_sync.py`; `docs/sdd/WORKFLOW.md` § Ledger-Driven Fix Lane; `wiki/sdd-tooling/sdd/ledger-fix-groups.md`. No page covers delegation: Does NOT Exist "a wiki page on the delegated fix lane" (query: `ls wiki/sdd-tooling/sdd/ \| grep -i delegat`) | AC15, AC16 | 1 new wiki page, 3 updated docs, regenerated `_assets/` | n/a (docs) |

Totals: 10 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 6 · new 4 · deferred 4 · est. new LOC ~170

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1: ledger-lint-kind | yes | exact literal and the 7 sites are in §6 Edit Sites | |
| M2: planner-execution | yes | signatures, constants and rule table below | |
| M3: brief-group-metadata | yes | fields, rule and CLI options below | |
| M4: fix-worker-cap | yes | signatures and JSON shape below | |
| M5: closeout-brief-index | yes | two edit sites, rule below | |
| M6: worker-light-profile | no | | prompt wording in a long agent file; needs judgement to keep the cardinal rules intact |
| M7: brief-default-launch | no | | prompt wording across three non-identical twins |
| M8: fix-delegated-dispatch | no | | rewrites the routing/close/release steps of a safety-critical command |
| M9: done-brief-group-close | no | | prompt wording; close/unclaim ordering |
| M10: docs-and-assets | yes | page list in §10; `check_asset_sync.py --write` | |

### Module 1: ledger-lint-kind
- **Path**: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/events.py`, `…/ledger/operations.py`, `…/wiki/cli.py`, golden manifests under `packages/ai-parrot/tests/knowledge/wiki/golden/mcp_manifests/`
- **Responsibility**: add the `lint` issue kind — "a finding the repository's configured linter fixes by itself (for example `ruff check --fix`)" — everywhere the kind vocabulary is spelled.
- **Depends on**: none
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot/src/parrot/knowledge/wiki/ledger/events.py  (modifies :22)
  IssueKind = Literal["bug", "tech_debt", "feature_gap", "vulnerability", "lint"]

  # packages/ai-parrot/src/parrot/knowledge/wiki/cli.py  (modifies :3369, :3420, :3448, :3636)
  #   click.Choice(["bug", "tech_debt", "feature_gap", "vulnerability", "lint"])

  # packages/ai-parrot/src/parrot/knowledge/wiki/ledger/operations.py  (modifies :31, :43)
  #   description text: "bug|tech_debt|feature_gap|vulnerability|lint"
  ```
  The four golden MCP manifests are regenerated, never hand-edited.

### Module 2: planner-execution
- **Path**: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/fix_planner.py`
- **Responsibility**: decide, per group, whether the fix is built inline or delegated; make `lint` a Fast-lane kind; bump the plan contract version.
- **Depends on**: Module 1 (`lint` must be a valid `IssueKind`)
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot/src/parrot/knowledge/wiki/ledger/fix_planner.py
  PLANNER_VERSION: Final[str] = "2"                                        # modifies :22
  FAST_LANE_KINDS: Final[frozenset[str]] = frozenset({"tech_debt", "lint"})  # modifies :24
  INLINE_KINDS: Final[frozenset[str]] = frozenset({"lint"})                # new
  Execution = Literal["inline", "delegated"]                               # new

  class FixGroup(BaseModel):                                               # verified: :58
      execution: Execution = "delegated"   # filled by decide_execution; "delegated" is the default
      execution_reason: str = ""

  def decide_execution(group: FixGroup) -> tuple[Execution, str]:
      """Return how the group's fix is built, plus a one-line reason.

      "inline" only when ``group.lane == "fast"`` AND every issue kind is in ``INLINE_KINDS``;
      "delegated" otherwise (any SDD-lane group, any Fast-lane group holding a non-lint issue).
      Pure; reads ``group.lane``, so it runs after ``decide_lane``.
      """
  ```
  `plan_fix_batch` (verified: `:230`) calls `decide_execution` right after
  `decide_lane` (`:264`). A `--lane` override changes `lane` only; `execution`
  is then derived from the overridden lane by the same rule.

### Module 3: brief-group-metadata
- **Path**: `packages/ai-parrot/src/parrot/sdd/scripts/brief_meta.py`, `sdd/templates/brief.md`
- **Responsibility**: let a brief carry every issue of its fix group and the claiming actor; compute the review profile deterministically and write it into the per-brief index.
- **Depends on**: none
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot/src/parrot/sdd/scripts/brief_meta.py
  ReviewProfile = Literal["light", "full"]

  class BriefMeta(BaseModel):                       # verified: :86
      ledger_issue: str | None = None               # verified: :95 — kept (primary issue)
      ledger_issues: list[str] = Field(default_factory=list)
      claim_actor: str | None = None

      @property
      def issue_ids(self) -> list[str]:
          """Every ledger issue of the brief, primary first, de-duplicated:
          ``ledger_issues`` when set, else ``[ledger_issue]``, else ``[]``."""

  def decide_review_profile(
      *,
      task_count: int,
      base_branch: str,
      max_severity: str | None = None,
      kinds: Sequence[str] = (),
      config: SddConfig | None = None,
  ) -> ReviewProfile:
      """Return "light" only when ALL hold: ``task_count == 1``; ``base_branch`` is not the
      configured ``hotfix_base``; ``max_severity`` is None, "minor" or "low"; "vulnerability"
      is not in ``kinds``. Otherwise "full". Pure."""

  def write_brief_index(                             # verified: :218 — two keyword-only additions
      meta: BriefMeta,
      tasks: list[dict[str, Any]],
      worktree_root: Path,
      *,
      max_severity: str | None = None,
      kinds: Sequence[str] = (),
  ) -> Path:
      """Unchanged behaviour, plus three header keys: ``review_profile``
      (``decide_review_profile`` over ``len(tasks)``), ``ledger_issues`` (``meta.issue_ids``)
      and ``claim_actor``."""
  ```
  CLI `write-index` (verified: `:276-279`) gains `--max-severity` (one of
  `critical|major|minor|low`) and a repeatable `--kind`, passed through
  verbatim. A model validator rejects a `ledger_issue` that is set but absent
  from a non-empty `ledger_issues`. `sdd/templates/brief.md` gains
  `ledger_issues: []` and `claim_actor: null` after `ledger_issue: null` (`:11`).

### Module 4: fix-worker-cap
- **Path**: `packages/ai-parrot/src/parrot/sdd/config.py`, `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py`, `packages/ai-parrot/src/parrot/sdd/launch_cli.py`
- **Responsibility**: a configurable cap and a read-only way to count this repository's live worker sessions.
- **Depends on**: none
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot/src/parrot/sdd/config.py
  class SddConfig(BaseModel):                       # verified: :48 (extra="forbid")
      #: FEAT-965 — most workers one /sdd-fix run may leave running.
      fix_max_workers: int = Field(default=3, ge=1)

  # packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py
  def live_worker_sessions(primary: Path) -> list[str]:
      """Names (sorted) of this repository's live worker tmux sessions.

      A session counts when its name starts with ``sdd-``, its start directory is inside
      ``primary`` (``_session_path``, verified: :688) and its pane is not dead
      (``_dead_worker_status``, verified: :732). No tmux, or no server ⇒ ``[]``. Read-only.
      """

  # packages/ai-parrot/src/parrot/sdd/launch_cli.py
  @launch.command("workers")
  @click.option("--json", "as_json", is_flag=True, default=False)
  @click.pass_context
  def workers(ctx: click.Context, as_json: bool) -> None:
      """Print this repository's live workers and the remaining /sdd-fix capacity:
      ``{"live": [...], "cap": <fix_max_workers>, "available": max(cap - len(live), 0)}``."""
  ```
  The cap counts every live worker of the repository (feature and brief
  workers alike): they compete for the same seats and shared environment.

### Module 5: closeout-brief-index
- **Path**: `packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py`
- **Responsibility**: make the two-key check work on a per-brief index.
- **Depends on**: none
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py
  def _task_file(worktree: Path, task_id: str, index_file: str | None = None) -> Path | None:  # modifies :92
      """Locate a task's markdown: the index entry's ``file`` (relative to ``worktree``) when it
      exists, else ``completed/`` then ``active/`` as today."""
  ```
  `collect_links` (verified: `:101`) passes each entry's `file`. The "verified"
  set (verified: `:186`) becomes: `status == "done"` and (`verification ==
  "verified"` OR the index header `type == "brief"`) — a brief closes in place
  and carries no verification stamp. No signature change to
  `close_resolved_issues`; `--actor` and `--dry-run` already exist (`:253-254`).

### Module 6: worker-light-profile
- **Path**: `.claude/agents/sdd-worker.md`, `.agent/agents/sdd-worker/agent.md`, `.agents/agents/sdd-worker/agent.md`, `.codex/agents/sdd-worker.toml`
- **Responsibility**: select and apply the review profile; file `lint` findings.
- **Depends on**: Module 1, Module 3
- **Interface Skeleton** (prompt contract):
  - §1b Brief Lane: read `PROFILE=$(jq -r '.review_profile // "full"' "$INDEX")`;
    force `full` unless the index holds exactly one task.
  - `## Completion`, `PROFILE == light`: skip step 0 (review-boundary
    checkpoint, compaction) and record `checkpoint: skipped (light profile)`;
    run exactly one `code-reviewer` pass whose brief carries the line
    `External cross-check: skip (light profile)`; finding handling, ledger
    filing, "Do NOT push" and the summary are unchanged.
  - `PROFILE == full`: today's text, unchanged.
  - Deferred-finding filing: the `--kind` list becomes
    `bug|tech_debt|feature_gap|vulnerability|lint`, with the rule "use `lint`
    only when the repository's configured linter fixes the finding by itself".
  - `model: sonnet` is not changed.

### Module 7: brief-default-launch
- **Path**: `.claude/commands/sdd-brief.md`, `.agent/workflows/sdd-brief.md`, `.agents/skills/sdd-brief/SKILL.md`
- **Responsibility**: launch by default; record group metadata.
- **Depends on**: Module 3
- **Interface Skeleton** (prompt contract):
  - Usage gains `[--inline]`.
  - Step 10: frontmatter writes `ledger_issues` and `claim_actor` for a ledger
    source (`[<id>]` and `agent:sdd-brief` when `/sdd-brief` claimed it itself);
    `write-index` receives `--max-severity` / `--kind` from the issue(s).
  - Step 12: without `--inline`, run
    `parrot sdd launch worker <KEY> --tmux --detach`; print session name,
    `tmux attach -t <session>` and `/sdd-done <KEY>`. Launch failure handling
    per G8. With `--inline`: today's text.

### Module 8: fix-delegated-dispatch
- **Path**: `.claude/commands/sdd-fix.md`, `.agent/workflows/sdd-fix.md`, `.agents/skills/sdd-fix/SKILL.md`
- **Responsibility**: route each group to inline or delegated execution; hand claims off.
- **Depends on**: Module 2, Module 3, Module 4, Module 7
- **Interface Skeleton** (prompt contract):
  - Usage gains `--inline`.
  - Step 1: schema adds group keys `execution`, `execution_reason`; require
    `planner_version == "2"`.
  - Step 3: before each delegated group's claims, read
    `parrot sdd launch workers --json`; `available == 0` ⇒ claim nothing more;
    report the rest as `not started (worker cap)`.
  - Step 5 Fast lane: `execution == "inline"` or `--inline` ⇒ today's text.
    Otherwise follow `/sdd-brief` steps 5–11 in no-interview, light-research
    mode with `KEY = <issue-short-id>`, `slug = <suggested_slug>`, without
    step 4 (already claimed); frontmatter `ledger_issue` = first issue,
    `ledger_issues` = every claimed issue of the group, `claim_actor` = this
    session's `ACTOR`; every task carries one
    `` **Discovered-from**: `issue:<id>` `` line per issue; then launch.
    Research floor not met ⇒ no brief; unclaim with the reason.
  - Step 5 SDD lane: after `/sdd-task`, launch
    `parrot sdd launch worker FEAT-<NNN> --tmux --detach` unless `--inline`.
  - Steps 6–7: a delegated issue is never closed here; it stays claimed and is
    reported as `handed off to /sdd-done <KEY|FEAT-ID>` together with the
    unclaim command to use if the worker dies. Inline groups keep both steps.
  - Output: per delegated group, session name, attach command, closing command.

### Module 9: done-brief-group-close
- **Path**: `.claude/commands/sdd-done.md`, `.agent/workflows/sdd-done.md`, `.agents/skills/sdd-done/SKILL.md`
- **Responsibility**: close or release every issue of a fix-group brief.
- **Depends on**: Module 3, Module 5
- **Interface Skeleton** (prompt contract):
  - §2b reads `ledger_issues` and `claim_actor` from the brief frontmatter
    (`claim_actor` absent ⇒ `agent:sdd-brief`, today's value).
  - After brief validation: `parrot sdd closeout resolve-issues --worktree <wt>
    --index sdd/briefs/<slug>.index.json --base origin/<base> --actor
    <claim_actor> --dry-run`.
  - `would-close` issues: after a confirmed `--merge` on a non-hotfix base, run
    `wikitoolkit ledger close <id> --reason "fixed by <PR url>" --resolved-by
    commit:<merge-sha> --actor <claim_actor>` per issue; PR-only finish prints
    those commands next to the PR URL and closes nothing.
  - `skipped` issues (a failed key): `wikitoolkit ledger unclaim <id> --reason
    "<detail>" --actor <claim_actor>`; reported, never fatal.

### Module 10: docs-and-assets
- **Path**: `wiki/sdd-tooling/sdd/delegated-fix-lane.md` (new), `wiki/sdd-tooling/sdd/ledger-fix-groups.md`, `docs/sdd/WORKFLOW.md`, `sdd/WORKFLOW.md`, `packages/ai-parrot/src/parrot/sdd/_assets/`
- **Responsibility**: document the delegated lane; regenerate packaged assets.
- **Depends on**: Modules 6–9

---

## 4. Test Specification

### Unit Tests
| Test | Module | Description |
|---|---|---|
| `test_lint_only_fast_group_is_inline` | M2 | minor `lint` issue on one file → `lane == "fast"`, `execution == "inline"` |
| `test_mixed_lint_tech_debt_group_is_delegated` | M2 | `lint` + `tech_debt` on one file → fast, delegated |
| `test_major_lint_group_is_sdd_delegated` | M2 | severity rule still wins; SDD lane is always delegated |
| `test_tech_debt_fast_group_is_delegated` | M2 | existing Fast-lane groups are delegated |
| `test_lane_override_drives_execution` | M2 | `--lane sdd` on a lint group → delegated |
| `test_planner_version_is_2` | M2 | contract version bumped |
| `test_decide_review_profile_matrix` | M3 | light only for 1 task, non-hotfix base, minor/low/None, no vulnerability |
| `test_issue_ids_primary_first_deduplicated` | M3 | `issue_ids` ordering and fallback to `ledger_issue` |
| `test_ledger_issue_must_be_in_ledger_issues` | M3 | validator rejects an inconsistent pair |
| `test_write_brief_index_header_keys` | M3 | `review_profile`, `ledger_issues`, `claim_actor` in the header; old callers unaffected |
| `test_write_index_cli_severity_and_kind` | M3 | CLI options reach the header |
| `test_fix_max_workers_default_and_bounds` | M4 | default 3; `0` rejected |
| `test_live_worker_sessions_filters_repo_and_dead` | M4 | foreign-repo and dead-pane sessions excluded; no tmux → `[]` |
| `test_launch_workers_json_shape` | M4 | `live` / `cap` / `available`, never negative |
| `test_task_file_from_brief_index_entry` | M5 | brief task resolved through `file` |
| `test_brief_done_task_counts_as_verified` | M5 | `type: brief` + `done` passes key 1; feature index unchanged |

### Integration Tests
| Test | Description |
|---|---|
| `test_plan_fix_json_carries_execution` | `wikitoolkit ledger plan-fix --json` emits `execution` and version `"2"` |
| `test_ledger_open_accepts_lint_kind` | CLI and MCP tool accept `lint`; goldens match |
| `test_resolve_issues_dry_run_on_brief_worktree` | two-key dry run over a brief index with two cited issues |
| command/twin contract tests | every twin of `/sdd-fix`, `/sdd-brief`, `/sdd-done`, `sdd-worker` carries the new contract lines (below) |

### Validation Contract

tests:
- tests/knowledge/wiki/test_ledger_fix_planner.py
- tests/knowledge/wiki/test_cli_plan_fix.py
- tests/knowledge/wiki/test_ledger_fix_lifecycle.py
- tests/knowledge/wiki/test_ledger_tools.py
- packages/ai-parrot/tests/knowledge/wiki/test_cli_ledger_groups.py
- packages/ai-parrot/tests/knowledge/wiki/test_mcp_manifest_golden.py
- tests/sdd_scripts/test_brief_meta.py
- tests/sdd_scripts/test_brief_template_contract.py
- tests/sdd_scripts/test_brief_scaffold_integration.py
- tests/sdd_scripts/test_close_resolved_issues.py
- tests/sdd_scripts/test_sdd_brief_command_contract.py
- tests/sdd_scripts/test_sdd_brief_twin_contract.py
- tests/sdd_scripts/test_sdd_done_brief_contract.py
- tests/sdd_scripts/test_sdd_worker_brief_contract.py
- tests/sdd_scripts/test_command_twin_parity.py
- tests/sdd_scripts/test_command_contracts.py
- tests/sdd/test_sdd_fix_docs.py
- tests/sdd/test_ledger_workflow_twins.py
- tests/sdd/test_codex_sdd_sync.py
- tests/sdd/test_launch_worker.py
- packages/ai-parrot/tests/sdd/test_fix_group_selection_docs.py
- packages/ai-parrot/tests/sdd/test_sdd_launch.py
- packages/ai-parrot/tests/sdd/test_config.py
- packages/ai-parrot/tests/flows/dev_loop/test_worker_prompt_orchestrator.py
- packages/ai-parrot/tests/sdd/test_agy_worker_prompt.py
- tests/sdd_scripts/test_check_asset_sync.py
markers: none

### Test Data / Fixtures

Planner tests reuse the `snapshot_issues` fixture of
`tests/knowledge/wiki/test_ledger_fix_planner.py`, extended with `lint` rows.
`live_worker_sessions` tests stub `_run` (no real tmux), as
`packages/ai-parrot/tests/sdd/test_sdd_launch.py` does.

---

## 5. Acceptance Criteria

- [ ] AC1. `wikitoolkit ledger open --kind lint …` succeeds; `ledger list`, `ledger ready` and `ledger plan-fix` accept `--kind lint`; the MCP `ledger_open` / `ledger_ready` schemas list `lint`.
- [ ] AC2. `plan-fix --json` reports `planner_version == "2"` and, per group, `execution` and `execution_reason`.
- [ ] AC3. A Fast-lane group is `inline` only when every issue is `lint`; every other group is `delegated`; issues filed as `tech_debt` stay delegated.
- [ ] AC4. A brief's frontmatter can hold `ledger_issues` and `claim_actor`; briefs written before this feature still parse.
- [ ] AC5. The per-brief index header carries `review_profile`, `ledger_issues`, `claim_actor`; `review_profile` is `light` only for one task, a non-hotfix base, minor/low/unknown severity and no vulnerability.
- [ ] AC6. `sdd/config.json` accepts `fix_max_workers`; absent ⇒ 3; a value below 1 is rejected.
- [ ] AC7. `parrot sdd launch workers --json` prints `live`, `cap`, `available` and never starts or stops anything.
- [ ] AC8. `parrot sdd closeout resolve-issues --dry-run` on a per-brief index reports `would-close` for an issue whose citing task is `done` and whose file is in the diff, and `skipped` otherwise.
- [ ] AC9. `sdd-worker` runs the light profile only when the index says `light` and holds exactly one task; the `model` line is still `sonnet`; its `--kind` list includes `lint`.
- [ ] AC10. `/sdd-brief` launches `parrot sdd launch worker <KEY> --tmux --detach` at step 12 unless `--inline`; a failed launch prints the exact line and keeps the brief.
- [ ] AC11. `/sdd-fix` requires `planner_version == "2"`; a delegated Fast-lane group ends with a pushed mini-brief, a launched worker and a claimed issue reported as handed off — with no source edit, no PR and no close in that session.
- [ ] AC12. `/sdd-fix` never claims a delegated group when `available == 0`; such groups are listed as `not started (worker cap)`.
- [ ] AC13. `/sdd-fix --inline`, and any `execution == "inline"` group, behave exactly as before this feature. Without `tmux`, a delegated group falls back to inline with a notice.
- [ ] AC14. `/sdd-done <KEY>` closes each issue of a fix-group brief only after a confirmed merge, with the brief's `claim_actor`; a PR-only finish prints one close command per issue; an issue failing a key is unclaimed with that actor.
- [ ] AC15. Every twin and every `_assets/` copy is in sync (`python scripts/sdd/check_asset_sync.py --check` exits 0).
- [ ] AC16. Documentation pages declared in §10 exist under `wiki/` (`parrot sdd techwiki check`).
- [ ] AC17. Every file in the Validation Contract passes.
- [ ] AC18. No public symbol, file or dependency beyond §3 Interface Skeletons, §6 Edit Sites and §7 External Dependencies.

---

## 6. Codebase Contract

### Verified Imports
```python
from parrot.knowledge.wiki.ledger.events import SEVERITY_ORDER, IssueKind, IssueSeverity  # verified: …/ledger/fix_planner.py:20
from parrot.knowledge.wiki.ledger.fix_planner import FixPlan, Lane, plan_fix_batch        # verified: …/wiki/cli.py:137
from parrot.sdd.config import SddConfig, load_sdd_config, worktree_root_setting           # verified: …/sdd/scripts/brief_meta.py:22
from parrot.flows.dev_loop import feature_launcher                                        # verified: …/sdd/launch_cli.py:67 (import INSIDE the command, after the env snapshot)
```

### Existing Class Signatures
```python
# packages/ai-parrot/src/parrot/knowledge/wiki/ledger/events.py
IssueKind = Literal["bug", "tech_debt", "feature_gap", "vulnerability"]      # line 22
IssueSeverity = Literal["critical", "major", "minor", "low"]                 # line 23

# packages/ai-parrot/src/parrot/knowledge/wiki/ledger/fix_planner.py
PLANNER_VERSION: Final[str] = "1"                                            # line 22
FAST_LANE_MAX_FILES: Final[int] = 1                                          # line 23
FAST_LANE_KINDS: Final[frozenset[str]] = frozenset({"tech_debt"})            # line 24
FAST_LANE_SEVERITIES: Final[frozenset[str]] = frozenset({"minor", "low"})    # line 25
ALWAYS_SDD_KINDS: Final[frozenset[str]] = frozenset({"vulnerability"})       # line 26
Lane = Literal["fast", "sdd"]                                                # line 30
class FixGroup(BaseModel):                                                   # line 58
    group_id: str; issues: list[FixIssue]; files: list[str]; max_severity: IssueSeverity
    lane: Lane = "sdd"; lane_reason: str = ""                                # lines 65-66
    suggested_slug: str = ""; parents: list[ParentFeature]
def decide_lane(group: FixGroup, *, override: Lane | None = None) -> tuple[Lane, str]:  # line 165
def plan_fix_batch(issues, *, kind=None, severity=None, lane_override=None,
                   parent_index_status=None, generated_at=None) -> FixPlan:  # line 230

# packages/ai-parrot/src/parrot/sdd/scripts/brief_meta.py
class BriefMeta(BaseModel):                                                  # line 86
    kind: Literal["brief"]; slug: str; key: str; base_branch: str; source: BriefSource
    jira_issue_key: str | None = None; ledger_issue: str | None = None; created: str
def brief_task_id(meta: BriefMeta, n: int) -> str:                           # line 211
def write_brief_index(meta: BriefMeta, tasks: list[dict[str, Any]], worktree_root: Path) -> Path:  # line 218
def main(argv: Sequence[str] | None = None) -> int:                          # line 266

# packages/ai-parrot/src/parrot/sdd/config.py
class SddConfig(BaseModel):                                                  # line 48 — ConfigDict(extra="forbid")
    base_branch: str = "dev"; hotfix_base: str = "main"; ...                 # lines 53-68

# packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py
def resolve_primary_checkout(cwd: Path) -> Path:                             # line 424
def tmux_session_name(feature_id: str, slug: str) -> str:                    # line 662 → "sdd-<id>-<slug>"
def _session_path(name: str) -> Path | None:                                 # line 688
def tmux_session_exists(name: str) -> bool:                                  # line 715
def _dead_worker_status(name: str) -> str | None:                            # line 732
def launch(key: str, *, tmux: bool, detach: bool, ...) -> int:               # line 868

# packages/ai-parrot/src/parrot/sdd/launch_cli.py
@click.group(name="launch")  def launch() -> None:                           # lines 26-27
@launch.command("worker", ...)                                               # line 31 — --tmux, --detach (requires --tmux)

# packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py
def _task_file(worktree: Path, task_id: str) -> Path | None:                 # line 92
def collect_links(worktree: Path, index: dict) -> dict[str, set[str]]:       # line 101
def close_resolved_issues(*, worktree, index_path, base, feature_id=None,
        actor="agent:sdd-done", dry_run=False, changed_files=None, ledger=...) -> CloseReport:  # line 150
```

### Integration Points
| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| `decide_execution` | `plan_fix_batch` | call after `decide_lane` | `…/ledger/fix_planner.py:264` |
| `FixGroup.execution` | `wikitoolkit ledger plan-fix --json` | model serialization | `…/wiki/cli.py:3635` |
| `decide_review_profile` | `write_brief_index` | call while building the header | `…/sdd/scripts/brief_meta.py:226` |
| `write-index --max-severity/--kind` | `parrot sdd brief write-index` | existing CLI mapping | `packages/ai-parrot/src/parrot/sdd/cli.py:316` |
| `live_worker_sessions` | `parrot sdd launch workers` | call inside the command | `…/sdd/launch_cli.py:26` |
| `SddConfig.fix_max_workers` | `load_sdd_config` | model field | `…/sdd/config.py:303` |
| brief index support | `parrot sdd closeout resolve-issues` | existing CLI mapping | `packages/ai-parrot/src/parrot/sdd/cli.py:331` |

### Does NOT Exist (Anti-Hallucination)
- ~~an issue kind `lint`~~ — `IssueKind` has four values today
- ~~an inline/delegated field in the FixPlan~~ — groups carry `lane` and `lane_reason` only
- ~~`--inline` / `--coder` on `/sdd-fix` or `/sdd-brief`~~ — no such flag today
- ~~any mention of `sdd-coder`, `sdd-worker` or `launch worker` in `.claude/commands/sdd-fix.md`~~
- ~~a concurrency / max-workers setting in `feature_launcher.py` or `SddConfig`~~
- ~~`parrot sdd launch workers`~~ — the `launch` group has `worker`, `brief`, `fix` only
- ~~a "light" review profile in `sdd-worker.md`~~ — one profile only
- ~~`BriefMeta.claim_actor`, `BriefMeta.ledger_issues`, `BriefMeta.issue_ids`~~
- ~~a `verification` stamp on per-brief index tasks~~ — briefs close in place with `status: done`
- ~~`scripts/sdd/brief_meta.py` in this repository~~ — it is `packages/ai-parrot/src/parrot/sdd/scripts/brief_meta.py`
- ~~`parrot sdd fix run`~~ — `parrot sdd launch fix` only opens an interactive session
- ~~a wiki page on the delegated fix lane~~ — `wiki/sdd-tooling/sdd/` has `ledger-fix-groups.md` only

### Edit Sites (Blueprint Anchors)

Verified against: `ca47b97987`

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/events.py` | MODIFY | `IssueKind = Literal["bug", "tech_debt", "feature_gap", "vulnerability"]` | `events.py:22` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/wiki/cli.py` | MODIFY | `click.Choice(["bug", "tech_debt", "feature_gap", "vulnerability"])` — all four are changed (`ledger open` at 3369 with `default="bug"`; `ready`, `list`, `plan-fix` with `default=None`) | `cli.py:3369`, `:3420`, `:3448`, `:3636` | 4 |
| `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/operations.py` | MODIFY | `bug\|tech_debt\|feature_gap\|vulnerability` — both descriptions are changed (`LedgerOpenInput.kind`, `LedgerReadyInput.kind`) | `operations.py:31`, `:43` | 2 |
| `packages/ai-parrot/tests/knowledge/wiki/golden/mcp_manifests/{glossary_present,ledger,schema_absent,schema_present}.json` | MODIFY | regenerated — no anchor | — | — |
| `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/fix_planner.py` | MODIFY | `PLANNER_VERSION: Final[str] = "1"` | `fix_planner.py:22` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/fix_planner.py` | MODIFY | `FAST_LANE_KINDS: Final[frozenset[str]] = frozenset({"tech_debt"})` | `fix_planner.py:24` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/fix_planner.py` | MODIFY | `    lane_reason: str = ""` | `fix_planner.py:66` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/fix_planner.py` | MODIFY | `        group.lane, group.lane_reason = decide_lane(group, override=lane_override)` | `fix_planner.py:264` | 1 |
| `packages/ai-parrot/src/parrot/sdd/scripts/brief_meta.py` | MODIFY | `    ledger_issue: str \| None = None` | `brief_meta.py:95` | 1 |
| `packages/ai-parrot/src/parrot/sdd/scripts/brief_meta.py` | MODIFY | `        "validation_contract": "required",` | `brief_meta.py:235` | 1 |
| `packages/ai-parrot/src/parrot/sdd/scripts/brief_meta.py` | MODIFY | `    index_p.add_argument("--worktree-root", required=True, help="Directory the artifacts are written under.")` | `brief_meta.py:279` | 1 |
| `sdd/templates/brief.md` | MODIFY | `ledger_issue: null` | `brief.md:11` | 1 |
| `packages/ai-parrot/src/parrot/sdd/config.py` | MODIFY | `    procedure: ProcedureSettings \| None = None` | `config.py:68` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py` | MODIFY | `def tmux_session_exists(name: str) -> bool:` | `feature_launcher.py:715` | 1 |
| `packages/ai-parrot/src/parrot/sdd/launch_cli.py` | MODIFY | `@launch.command("fix", context_settings=_PASSTHROUGH, add_help_option=False)` | `launch_cli.py:114` | 1 |
| `packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py` | MODIFY | `def _task_file(worktree: Path, task_id: str) -> Path \| None:` | `close_resolved_issues.py:92` | 1 |
| `packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py` | MODIFY | `        t["id"] for t in index.get("tasks", []) if t.get("status") == "done" and t.get("verification") == "verified"` | `close_resolved_issues.py:186` | 1 |
| `.claude/agents/sdd-worker.md` (+ `.agent/agents/sdd-worker/agent.md`, `.agents/agents/sdd-worker/agent.md`, `.codex/agents/sdd-worker.toml`) | MODIFY | `### 1b. Brief Lane (FEAT-698)` | `sdd-worker.md:217` | 1 |
| same four files | MODIFY | `## Completion` as a heading line (the other hit is the quoted `"## Completion"` inside prose at `:458`) | `sdd-worker.md:636` | 2 |
| same four files | MODIFY | `     --kind bug\|tech_debt\|feature_gap\|vulnerability \` | `sdd-worker.md:721` | 1 |
| `.claude/commands/sdd-brief.md` (+ `.agent/workflows/sdd-brief.md`, `.agents/skills/sdd-brief/SKILL.md`) | MODIFY | `### 12. Hand Off` | `sdd-brief.md:172` | 1 |
| `.claude/commands/sdd-fix.md` (+ `.agent/workflows/sdd-fix.md`, `.agents/skills/sdd-fix/SKILL.md`) | MODIFY | ``   Require a successful exit and `planner_version == "1"` before selecting or claiming anything.`` | `sdd-fix.md:44` | 1 |
| same three files | MODIFY | ``   - **Fast lane** (`lane == "fast"`): one worktree and one PR per group.`` | `sdd-fix.md:76` | 1 |
| same three files | MODIFY | ``   - **SDD lane** (`lane == "sdd"`): if any `group.parents[].open` is true, …`` (line start) | `sdd-fix.md:90` | 1 |
| same three files | MODIFY | `6. **Close** — two keys, fail-closed: …` (line start) | `sdd-fix.md:99` | 1 |
| `.claude/commands/sdd-done.md` (+ `.agent/workflows/sdd-done.md`, `.agents/skills/sdd-done/SKILL.md`) | MODIFY | `### 2b. Brief Lane (FEAT-698)` | `sdd-done.md:115` | 1 |
| same three files | MODIFY | ``**Brief ledger close (FEAT-698):** a brief with `ledger_issue` set closes its ledger issue`` | `sdd-done.md:703` | 1 |
| `wiki/sdd-tooling/sdd/ledger-fix-groups.md`, `docs/sdd/WORKFLOW.md`, `sdd/WORKFLOW.md` | MODIFY | section-level edits — anchors `(unverified — check before use)` | — | — |
| `wiki/sdd-tooling/sdd/delegated-fix-lane.md` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/sdd/_assets/**` | MODIFY | regenerated by `python scripts/sdd/check_asset_sync.py --write` — never hand-edited | — | — |

Line numbers of the non-`.claude` twins differ; `/sdd-task` re-greps each anchor per file.

---

## 7. Implementation Notes & Constraints

### Patterns to Follow

- Ordering, grouping, lane and execution rules live in `fix_planner.py` only; the `/sdd-fix` twins execute the plan and never re-derive it.
- `launch_cli` commands import `parrot.flows` inside the command body, after `base_env = dict(os.environ)` (secrets loaded by navconfig must not reach a worker).
- Prompt assets are edited in their repo sources; `_assets/` is regenerated in the same task that changes a source (`check_asset_sync.py --write`).
- Every lane works in a worktree from `parrot sdd worktree ensure`; the main checkout is never switched or required clean.
- The claim is authoritative and never released across the hand-off; closing and unclaiming use the recorded `claim_actor`.

### Known Risks / Gotchas

- **Plan-contract bump.** `/sdd-fix` twins and the planner ship in the same wheel, but a repository with installed (older) command assets and a newer wheel sees `planner_version == "2"` rejected by its `"1"` check. Fail-closed by design; `parrot sdd install` refreshes the assets. Tests that pin the `"1"` sentence (`packages/ai-parrot/tests/sdd/test_fix_group_selection_docs.py:254`, `:320`) change with it.
- **Name collision.** `parrot.knowledge.lint.routing` files wiki-lint findings as `bug`/`tech_debt` (`routing.py:157`, `:201`). The `lint` kind means "fixable by the repository's configured code linter"; wiki-lint routing is NOT changed.
- **Launch refused or impossible.** No `tmux` ⇒ inline for that group, with a notice. Any other failure (sandbox preflight, refusal) ⇒ print the exact launch line, keep brief and claim, report `launch pending`.
- **Worker dies.** The claim is still held; the hand-off report names the unclaim command with the recorded actor so nothing stays claimed silently. A re-launch reports the dead pane (existing behaviour).
- **Duplicate launch.** The launcher attaches/reports for an existing session of the same key; it never starts a second worker.
- **Research floor not met** for a Fast-lane group: no brief is created; the group's issues are unclaimed with the reason.
- **Coder failure.** Unchanged: the worker's sequential fallback implements the task; otherwise `done-with-issues`, and `/sdd-done` refuses the brief while the issue stays claimed.
- **Post-merge diff is empty.** The two-key check must run before the merge (`--dry-run`); the close after the merge uses its result, not a second evaluation.
- **Cap counts every live worker of the repository**, so a long feature worker reduces fix capacity. Intended (same seats); raise `fix_max_workers` when that hurts.
- **Unknown index-header keys.** `review_profile` / `ledger_issues` / `claim_actor` are additive; `/sdd-task` verifies no strict reader of the per-brief index rejects extra keys (`packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_brief_index_resolution.py`).
- **Hotfix briefs on `main`** always get the `full` profile and are never closed by `/sdd-done` (it never merges into `main`).
- **Scope fixed at claim time** — unchanged; a group sibling is never added after the brief is written.
- A new `parrot sdd` subcommand (`launch workers`) may need an entry in the release wheel-only smoke test (`test_wheel_only_foreign_repo.py`, run by the `smoke-sdd-foreign` job).

### External Dependencies

None. `tmux` (already required by `launch worker --tmux`) and `click` (already used by `launch_cli.py`) are the only tools involved.

---

## Consequences

<!-- decision-audit: input_digest=sha256:19354976ceee123ffb31945c9d34cd28f5b015d5e08673cdc345b268436e44c5 evaluation_digest=sha256:06b11d17b1b03005d15ba52f6dab9670fcae2aaa6991452fcebd08848ff798ca rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- `SPEC_BLOCK_MISSING`; path: /home/jesuslara/proyectos/ai-parrot/sdd/specs/sdd-brief-worker-coder.spec.md; message: no fenced yaml block under '## Decisions'

Coverage:
- Subsystems: sdd-tooling
- Unmapped tags: dev-seats, sdd-brief, sdd-coder, sdd-fix, sdd-worker, tmux
- Targets resolved: 0/0
- Impact complete: true
- Inventory complete: true
- Omitted ids: not recorded

```json
{
  "coverage": {
    "impact_complete": true,
    "inventory_complete": true,
    "omitted_ids": [],
    "subsystems": [
      "sdd-tooling"
    ],
    "targets_resolved": 0,
    "targets_total": 0,
    "unmapped_tags": [
      "dev-seats",
      "sdd-brief",
      "sdd-coder",
      "sdd-fix",
      "sdd-worker",
      "tmux"
    ]
  },
  "diagnostics": [
    {
      "code": "SPEC_BLOCK_MISSING",
      "decision_id": null,
      "message": "no fenced yaml block under '## Decisions'",
      "path": "/home/jesuslara/proyectos/ai-parrot/sdd/specs/sdd-brief-worker-coder.spec.md"
    }
  ],
  "evaluation_digest": "sha256:06b11d17b1b03005d15ba52f6dab9670fcae2aaa6991452fcebd08848ff798ca",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:19354976ceee123ffb31945c9d34cd28f5b015d5e08673cdc345b268436e44c5",
  "snapshot": {
    "approvals_digest": "6e5b5a5fb07d04ec7e7cdbf3afac1a634711ea195aa4061a8261bcf61b19992f",
    "config_digest": "sha256:a6bce9c0800713c30eaa78146ad0c06399f6ec0e9b083129e494abb6fd073343",
    "inventory": {
      "adr:doc:171b17ccd26bdbd2d71040746b22371a335d364d": "b22c79daae2a187f2091ea23449825e8769e2c07",
      "adr:doc:34394c36f5bf140678b8e17d43c3628e3d2c1440": "3fa15352d0e9ed972bd5de7ac1fd60e06906e60b",
      "adr:doc:666d8f740c695673063f76777db7b7b0e9d95a2e": "47f1bebe56724843f6c0981f67bbba72917b4b0b",
      "adr:doc:87781d348dff80cbfb25c253989a8940badd08d1": "49458f64f4bb614a9ff42750b53d9caa806f81a0",
      "adr:doc:89e808b78adee5c727e047ac239817bfd29e5cfe": "9feeb90ec52cb53395d978a3b946323a7b9072ab",
      "adr:doc:96dabb33251cd210186d7ab5c456ded102a4b025": "b537050f62f77a85b651af8c2595f4dc7fd4cebe",
      "adr:doc:c3c29b415ba46e730ee37c6fc520914a1905d022": "0cd9cc9f082b9d988da023e3886d310f8eed8eae",
      "adr:doc:c6b0e17a26d4b1ae2be8569a33db9a3aeedc0fbd": "804496ec336c99570df5502580ff980a38f56bfc",
      "adr:doc:e7c5ae770b06db3b35cdd4cba93001a58bfa7bef": "394f4656c71618a256427d81350fdc32335fa791"
    },
    "rules_version": 1,
    "structural_revision": "sha256:b11fe8e33d80455017c18de7c66615b790b28eae29c88d3cc6defc398db393fb",
    "taxonomy_digest": "65548b9a71329b13ab44f4904dff99814e1aac0da4bb2b58171a7201e3a9ba39"
  },
  "status": "pass"
}
```

## 8. Open Questions

- [x] Who orchestrates the coders? — *Resolved in brainstorm*: `sdd-worker` in tmux, like a regular feature.
- [x] How does the Fast lane obtain a task? — *Resolved in brainstorm*: a materialized mini-brief (`HOTFIX-<id>-1`).
- [x] Default or opt-in? — *Resolved in brainstorm*: default, with an escape flag and automatic inline fallback.
- [x] Wait or detach? — *Resolved in brainstorm*: detach + hand-off to `/sdd-done <KEY>`.
- [x] Batches? — *Resolved in brainstorm*: one worker per group, parallel, with a cap.
- [x] Profile for one-task briefs? — *Resolved in brainstorm*: light profile.
- [x] Coder failure? — *Resolved in brainstorm*: the worker's existing fallback.
- [x] Close timing for a fix-group brief? — *Resolved in brainstorm*: the brief rule — close only after a confirmed merge; a PR-only finish prints the close command.
- [x] Light profile orchestrator model? — *Resolved in brainstorm*: keep Sonnet; the light profile only reduces review.
- [x] Cap default and where it lives? — *Resolved in brainstorm*: a key in `sdd/config.json` only (no flag); default 3 when the key is absent.
- [x] Groups beyond the cap? — *Resolved in brainstorm*: leave them unclaimed; report "not started (worker cap)".
- [x] Linter-autofixable findings? — *Resolved in brainstorm*: they stay inline, without a brief or a worker.
- [x] Claim ownership across the hand-off? — *Resolved in brainstorm*: record the claiming actor (and the group's issue list) in the brief frontmatter; `/sdd-done` closes or unclaims with that actor. The claim is never released in between.
- [x] Can the session launch the worker itself? — *Resolved in brainstorm*: yes; printing the line is only the fallback when the launch fails.
- [x] How is "linter-autofixable" detected? — *Resolved in brainstorm*: by the ledger issue `kind`, decided by the fix planner; no ad-hoc detection in the command.
- [x] Add a kind value? — *Resolved in brainstorm*: yes — add `lint` to `IssueKind`; `sdd-worker` files linter-autofixable findings with it, and the planner emits the inline/delegated decision per group next to `lane`. Issues already filed as `tech_debt` stay delegated.
- [ ] The cap counts every live worker of the repository (feature workers included), not only fix workers — confirm, or restrict it to `fix-*`/`hotfix-*` brief workers. — *Owner: Jesus Lara*
- [ ] A hotfix brief (base = `hotfix_base`) is always `full` profile even with one task — confirm. — *Owner: Jesus Lara*
- [ ] A one-task `/sdd-brief` from a non-ledger source (no severity known) on `dev` gets the `light` profile — confirm. — *Owner: Jesus Lara*

---

## 9. Design Research Cross-Check

> Status: skipped (exploration document status is `exploration`, not `accepted`)

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

Summary: **0** confirmed · **0** rejected · **0** escalated.

---

## 10. Documentation

- **Policy**: `required`
- **Pages**:
  - `wiki/sdd-tooling/sdd/delegated-fix-lane.md` — create: how `/sdd-brief` and `/sdd-fix` hand a fix to `sdd-worker` (mini-brief, launch, cap, light profile, hand-off, close after merge, `--inline`, fallbacks).
  - `wiki/sdd-tooling/sdd/ledger-fix-groups.md` — update: plan contract v2 (`execution`), the `lint` kind.
- **Also updated** (not wiki): `docs/sdd/WORKFLOW.md` § Ledger-Driven Fix Lane, `sdd/WORKFLOW.md` (command table + fix lane).
- **API modules**:
  - `parrot.knowledge.wiki.ledger.fix_planner`
  - `parrot.sdd.scripts.brief_meta`

---

## Worktree Strategy

- **Isolation**: one feature worktree; each task gets its own coder sub-worktree.
- **Module dependency graph**:
  - M2 → M1 (`decide_execution` and `FAST_LANE_KINDS` need `lint` in `IssueKind`).
  - M6 → M1, M3 (`--kind lint`; reads `review_profile` from the index header).
  - M7 → M3 (writes `ledger_issues` / `claim_actor`, passes `--max-severity` / `--kind`).
  - M8 → M2, M3, M4, M7 (plan v2, mini-brief metadata, `launch workers`, `/sdd-brief` steps it reuses).
  - M9 → M3, M5 (frontmatter fields; brief-aware `resolve-issues`).
  - M10 → M6, M7, M8, M9.
  - M1, M3, M4, M5 have no edge between them and run concurrently.
- **Shared files**: `packages/ai-parrot/src/parrot/sdd/_assets/**` and its `manifest.json` are rewritten by M6, M7, M8, M9, M10 — their tasks are serialized. `.claude/agents/sdd-worker.md` is touched by M6 only (the `--kind` line belongs to M6, not M1).
- **Exclusive resources**: `python scripts/sdd/check_asset_sync.py --write` (regenerates the whole `_assets/` tree) and the golden-manifest regeneration in M1 — those tasks are `parallel: false`.
- **Cross-feature dependencies**: none required. Check open `feat-*` branches touching `sdd-worker.md`, `sdd-fix.md` or `feature_launcher.py` before starting.

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-04 | Jesus Lara | Initial draft from `sdd/proposals/sdd-brief-worker-coder.brainstorm.md` |
