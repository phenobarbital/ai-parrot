---
jira: NAV-11046
type: feature
base_branch: dev
projects: [sdd-tooling, docs]
tags: [sdd-brief, plan-mode, sdd-done, lightweight-lane]
docs:
  policy: required
  pages:
    - wiki/sdd-tooling/sdd/plan-lane.md
  api_modules:
    - parrot.sdd.scripts.brief_meta
---

# Feature Specification: Plan lane for /sdd-brief (`--plan`)

**Feature ID**: FEAT-1092
**Date**: 2026-12-29
**Author**: Jesus Lara
**Status**: approved
**Target version**: next minor

---

## 1. Motivation & Business Requirements

### Problem Statement

`/sdd-brief` has one shape: research, a brief, one task file per fix chunk, a per-brief index and a detached
`sdd-worker` in tmux. For a change of 15-60 minutes that is more ceremony than the change needs, and the human
first sees the design as a finished diff, when changing course means rework.

Two references describe a lighter shape. Kiro's plan mode gathers requirements, explores the code read-only,
writes one plan (problem statement, requirements, task breakdown with a "Demo:" line per task) and starts
implementing as soon as the human approves it; it keeps no file. The Claude Code plan-mode playbook has the same
gate and adds a record: the approved plan is committed as `plan.md`, names the files that change, the order of
work and the tests that prove it, cites requirement ids, and is updated in the same commit when the
implementation departs from it.

### Goals

- G1. `/sdd-brief <source> --plan` produces ONE document — the plan — instead of a brief plus task files.
- G2. Nothing is written outside git-ignored staging, and no worktree exists, until a human approves the plan.
- G3. The approval chooses who implements: the invoking session, or a detached `sdd-worker`.
- G4. The approved plan is committed in the worktree with a one-task per-brief index, so `/sdd-done <KEY>`,
  the ledger close and `parrot sdd task close` work on it without a second code path.
- G5. The lane has no size or severity limits: whoever passes `--plan` owns that call (decided 2026-12-29).
- G6. An inline implementation keeps the plan true: each step is ticked, and any departure is written into the
  plan, in the same commit as the code.

### Non-Goals (explicitly out of scope)

- A separate `/sdd-plan` command: rejected on 2026-12-29 in favour of a flag, because steps 1-7 of `/sdd-brief`
  (source fetch, ledger claim, research floor, Q&A) are reused unchanged.
- An approval gate on every `/sdd-brief` run: rejected, it adds a gate to the existing lane and lightens nothing.
- Eligibility thresholds (file count, step count, severity, vulnerability kind): rejected, see G5.
- Changing the `sdd-worker` agent, the `sdd-coder` engine or the regular brief lane.
- Deferred: a hook that fails a commit whose diff departs from the plan — worth building once the share of
  merged diffs that no longer match their plan is measured and is not small.
- Deferred: a `--plan` mode for `/sdd-fix` — worth building once the plan lane has been used on ledger-sourced
  briefs and the hand-off holds.
- Deferred: turning plan steps into several index tasks — worth building if plans regularly need parallel coders;
  `/sdd-brief --split` covers that case today.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:a98ecb319879af88f961960a7b9ccff44257bb938a0f6dce51491344b0451d82 evaluation_digest=sha256:f8ab1ab56fadb36dbd116ec1fb3851f2cfe43d68feec51db4030efab2d6e699f rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

The plan lane is a mode of the existing command, not a new flow. Steps 1-7 of `/sdd-brief` run unchanged. From
there the lane differs in four places:

1. **The draft is a plan.** Step 8 stages `plan.md`, rendered from the new `sdd/templates/plan.md`, in the same
   git-ignored `sdd/state/.brief/<slug>-<RUN_ID>/` directory. The plan is printed in the conversation.
2. **Approval gate.** The session asks one question with four answers: *Implement here*, *Launch worker*,
   *Revise*, *Cancel*. *Revise* takes the correction, rewrites the staged plan and asks again; there is no round
   limit. *Cancel* releases a ledger claim (step 4 rule) and stops; the staged draft is left for inspection.
   Until *Implement here* or *Launch worker* is chosen the lane has written nothing outside staging.
3. **One document, one task.** After approval, steps 9-11 run as today with these differences: the document is
   `sdd/briefs/<slug>.plan.md`; no file is written under `sdd/briefs/<slug>/tasks/`; the per-brief index holds
   exactly one task, `HOTFIX-<KEY>-1`, whose `file` is the plan itself when the session implements (for a worker see point 4). The plan is then both the index
   header's `spec` and its only task file, which is why it carries the task grammar (`**Status**:`,
   `## Files to Create / Modify`, `## Validation Commands`, `## Completion Note`). The frontmatter records
   `approved_at`, `approved_by` (`git config user.name`) and `execution` (`inline` or `worker`).
4. **Hand-off by choice.** *Implement here* is the new inline execution below. *Launch worker* also writes ONE task
   file from the approved plan with the existing step 10 (`sdd/templates/task.md` →
   `sdd/briefs/<slug>/tasks/HOTFIX-<KEY>-1-<task-slug>.md`), points the index `file` at it and then runs step 12 as
   it is today. The engine cannot read the plan as a task file (§8 Q1); the index `spec` is the plan in both cases.

**Inline execution** (inside the worktree, by the session that planned):

- Mark `HOTFIX-<KEY>-1` `in-progress` in the index and commit only the index.
- For each step in order: implement it, run its **Demo** check, tick its checkbox, and commit code and plan
  together: `fix(<slug>): HOTFIX-<KEY>-1 step <N> — <title>`. A step that cannot be done as planned is rewritten
  in the plan in that same commit, with one line under `## Decisions` saying why (G6).
- After the last step: run the plan's `## Validation Commands`, then `parrot sdd lint check` / `lint apply` on
  the files the plan lists.
- When the index header says `review_profile: full`, run one `code-reviewer` subagent with a neutral brief
  (diff, plan requirements, question) and triage each finding CONFIRM / REJECT / ESCALATE. `light` skips it.
  The profile is the one `write_brief_index` already computes; the lane adds no rule of its own.
- Close the task in place with the close script, fill `## Completion Note`, commit
  `sdd: complete HOTFIX-<KEY>-1 — <title>`, and point the owner at `/sdd-done <KEY>`.
- Stop and report, leaving the task `in-progress`, when a Demo check or a validation command stays red after
  one fix attempt. The session never pushes a red tree and never opens the PR itself.

**Flag interplay**

| Combination | Behaviour |
|---|---|
| `--plan --split` | Refused at step 1: a plan is one task. |
| `--plan --no-interview`, or questions cannot be asked | Refused at step 1, before any ledger claim: the approval is the lane's only gate. Message names the plain `/sdd-brief <source>` as the alternative. |
| `--plan --inline` | The approval question omits *Launch worker*. |
| `--plan --research light` | Allowed; the research floor of step 6 still applies. |

### Component Diagram
```
/sdd-brief <source> --plan
  steps 1-7 (unchanged: fetch, identity, claim, research, floor, Q&A)
        │
        ▼
  stage plan.md (git-ignored) ──► print ──► approval ──┬─ Revise ──► restage ──► approval
                                                        ├─ Cancel ──► unclaim, stop
                                                        ▼
                       worktree ensure ─► <slug>.plan.md + <slug>.index.json (1 task) ─► commit, push
                                                        │
                              ┌─────────────────────────┴───────────────┐
                              ▼                                         ▼
                   Implement here (inline steps)            parrot sdd launch worker <KEY>
                              └───────────────► /sdd-done <KEY> ◄───────┘
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `BriefMeta` (`brief_meta.py:89`) | extends | new `lane` field; `brief_path` follows it |
| `write_brief_index` (`brief_meta.py:270`) | uses, unchanged | header `spec` comes from `meta.brief_path`; one task record |
| `_close_brief_task` (`close_task.py:155`) | uses, unchanged | closes in place; rewrites the plan's `**Status**:` line |
| `check_graph` (`check_task_graph.py:591`) | uses, unchanged | reads the plan as the task file |
| `collect_links` (`close_resolved_issues.py:131`) | uses, unchanged | reads issue ids from the `spec` frontmatter |
| `resolve_base_branch` (`worktree_sync.py:189`) | modifies | also reads `<slug>.plan.md` |
| `/sdd-done` Brief Lane step 2 | modifies | reads the document named by the index `spec` |
| `check_asset_sync.py` | uses, unchanged | `sdd/templates/*` already ships every template |

### Data Models
```python
BriefLane = Literal["brief", "plan"]

class BriefMeta(BaseModel):
    lane: BriefLane = "brief"   # absent in every existing brief ⇒ "brief"
```
`approved_at`, `approved_by` and `execution` are plan frontmatter keys only. No Python reads them, so they are
not model fields.

### New Public Interfaces

None beyond the `--plan` flag of `/sdd-brief` and the `lane` field above.

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: Plan template | R7 | brief frontmatter — verified: `sdd/templates/brief.md:1`; task grammar — verified: `sdd/templates/task.md:35`. Nothing covers a plan document: Does NOT Exist `sdd/templates/plan.md` (query: `ls sdd/templates | grep -ci plan`) | G1, G4, AC1, AC2 | 1 markdown template | ~55 |
| M2: Brief lane field | R6 | `BriefMeta` — verified: `packages/ai-parrot/src/parrot/sdd/scripts/brief_meta.py:89` | G4, AC3 | 1 field, 1 property branch | ~4 |
| M3: Base-branch resolution for a plan | R6 | `resolve_base_branch` — verified: `packages/ai-parrot/src/parrot/sdd/scripts/worktree_sync.py:189` | G4, AC4 | 1 loop over two file names | ~3 |
| M4: /sdd-brief plan-lane procedure | R7 | steps 1-12 — verified: `.claude/commands/sdd-brief.md:112`. Nothing covers an approval gate or inline execution: Does NOT Exist `--plan` in `/sdd-brief` (query: `grep -c -- '--plan' .claude/commands/sdd-brief.md`) | G1, G2, G3, G5, G6, AC5-AC9 | 1 procedure section in 2 command files, 1 summary in the skill | ~90 |
| M5: /sdd-done reads the indexed document | R6 | Brief Lane step 2 — verified: `.claude/commands/sdd-done.md:125` | G4, AC10 | 1 sentence in 2 files | ~2 |
| M6: Shipped assets and workflow row | R2 | `ASSET_SOURCES` `sdd/templates/*` — verified: `scripts/sdd/check_asset_sync.py:50` | AC11 | 1 fixture line, 1 table row | ~2 |
| M8: Jira intent for a plan | R6 | `_source_details` — verified: `packages/ai-parrot/src/parrot/sdd/jira_auto.py:139` | G4, AC15 | 1 suffix added to one check | ~2 |
| M7: Wiki page | R7 | sibling page — verified: `wiki/sdd-tooling/sdd/delegated-fix-lane.md:1`. Does NOT Exist `wiki/sdd-tooling/sdd/plan-lane.md` (query: `ls wiki/sdd-tooling/sdd | grep -c plan-lane`) | AC12 | 1 wiki page | ~60 |

Totals: 8 modules — reuse 1 · stdlib/platform 0 · dependency 0 · single change 4 · new 3 · deferred 3 · est. new LOC 218

- This table is binding downstream. A task that needs a public symbol, a file or a dependency that is not here
  goes back to the spec; it is not added during implementation.
- Only M2, M3 and M8 are Python (~9 lines). The rest of the estimate is markdown.

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1: Plan template | yes | frontmatter keys and heading list fixed in the skeleton | — |
| M2: Brief lane field | yes | field name, type, default and the two path suffixes fixed | — |
| M3: Base-branch resolution | yes | file order (`.brief.md` then `.plan.md`) fixed | — |
| M4: /sdd-brief procedure | no | — | procedure prose; wording of the gate and of inline execution is authored, not mechanical |
| M5: /sdd-done sentence | yes | replacement sentence fixed | — |
| M6: Assets and workflow row | yes | `check_asset_sync.py --write`, one fixture line, one row | — |
| M7: Wiki page | no | — | authored documentation |
| M8: Jira intent | yes | accepted suffixes `.brief.md` and `.plan.md` fixed | — |

### Module 1: Plan template
- **Path**: `sdd/templates/plan.md` (new; `git add -f`, the repo ignores `templates/` at `.gitignore:274`)
- **Responsibility**: the single document of a plan-lane run — brief frontmatter plus task grammar.
- **Depends on**: M2 (the `lane` key must parse)
- **Interface Skeleton** *(keys and headings only)*:
  ```markdown
  ---
  kind: brief                 # stays "brief": FlowMeta inference keys on it (sdd_meta.py:198)
  lane: plan
  slug: <slug>
  key: <key>
  base_branch: <base_branch>
  source: {type: <source_type>, ref: <source_ref>, url: <source_url>}
  jira_issue_key: null
  ledger_issue: null
  ledger_issues: []
  claim_actor: null
  created: <created>
  approved_at: null           # UTC ISO-8601, set at the approval
  approved_by: null           # git config user.name
  execution: null             # inline | worker
  ---
  # Plan: <Title>
  **Status**: pending
  ## Problem
  ## Root cause               <!-- research floor: source, root cause, one verified path:line -->
  ## Requirements             <!-- numbered R1..Rn; each step cites the ones it serves -->
  ## Files to Create / Modify <!-- task grammar: | `path` | CREATE or MODIFY | why | -->
  ## Steps                    <!-- "- [ ] Step N: <title> (R<n>)", sub-bullets, then "**Demo:** <observable check>" -->
  ## Risks                    <!-- what the change could break; the riskiest step -->
  ## Decisions                <!-- Q&A answers; departures from the plan, one line each -->
  ## Validation Commands      <!-- file-level pytest only -->
  ## Completion Note
  ```

### Module 2: Brief lane field
- **Path**: `packages/ai-parrot/src/parrot/sdd/scripts/brief_meta.py`
- **Responsibility**: let the frontmatter say which document a brief index points at.
- **Depends on**: none
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot/src/parrot/sdd/scripts/brief_meta.py  (modifies :89 and :164)
  BriefLane = Literal["brief", "plan"]

  class BriefMeta(BaseModel):  # verified: brief_meta.py:89
      lane: BriefLane = "brief"
      """Which document this is. Absent in every pre-existing brief, which stays "brief"."""

      @property
      def brief_path(self) -> str:  # verified: brief_meta.py:164
          """Repo-relative path of the document: ``<slug>.plan.md`` when ``lane == "plan"``, else ``<slug>.brief.md``."""
  ```

### Module 3: Base-branch resolution for a plan
- **Path**: `packages/ai-parrot/src/parrot/sdd/scripts/worktree_sync.py`
- **Responsibility**: `parrot sdd worktree sync-base` resolves the base of a plan-lane worktree.
- **Depends on**: none
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot/src/parrot/sdd/scripts/worktree_sync.py  (modifies :201)
  def resolve_base_branch(wt: Path, override: str | None) -> str:  # verified: worktree_sync.py:189
      """Resolve override, selected per-spec index, brief or plan frontmatter, then dev.

      For each slug candidate ``sdd/briefs/<slug>.brief.md`` is tried first, then ``<slug>.plan.md``;
      both are parsed and validated exactly as the brief is today.
      """
  ```

### Module 4: /sdd-brief plan-lane procedure
- **Path**: `.claude/commands/sdd-brief.md`, `.agent/workflows/sdd-brief.md`, `.agents/skills/sdd-brief/SKILL.md`
- **Responsibility**: the `--plan` flag, the refusals, the approval gate, the one-task materialization and
  inline execution, exactly as §2 Overview states them.
- **Depends on**: M1, M2
- **Interface Skeleton**:
  ```markdown
  /sdd-brief <source> [--base-branch <branch>] [--no-interview] [--split] [--research full|light] [--inline] [--plan]

  ### 1. Parse Input        + the two refusals of the flag-interplay table, before step 4
  ### 7b. Plan Lane (--plan) — new section between step 7 and step 8
    7b.1 Stage the plan     (replaces what step 8 stages)
    7b.2 Approval           (Implement here | Launch worker | Revise | Cancel)
    7b.3 Materialize        (steps 9-11 with: <slug>.plan.md, no tasks/ directory, one task HOTFIX-<KEY>-1 whose file is the plan)
    7b.4 Implement here     (inline execution)   |   Launch worker → one task file from the plan (step 10), then step 12 unchanged
  ```
  The skill file gets the new usage line and one gate bullet ("`--plan`: nothing is written outside staging
  before the approval").

### Module 5: /sdd-done reads the indexed document
- **Path**: `.claude/commands/sdd-done.md`, `.agent/workflows/sdd-done.md`
- **Responsibility**: Brief Lane step 2 stops assuming the file name.
- **Depends on**: none
- **Interface Skeleton**:
  ```markdown
  2. Read `base_branch` and `ledger_issue` from the frontmatter of the document the index header names in
     `spec` (`sdd/briefs/<slug>.brief.md`, or `<slug>.plan.md` for a plan-lane run).
  ```

### Module 6: Shipped assets and workflow row
- **Path**: `packages/ai-parrot/tests/sdd/fixtures/asset_targets.json`, `docs/sdd/WORKFLOW.md`, generated
  `packages/ai-parrot/src/parrot/sdd/_assets/`
- **Responsibility**: the template and the changed commands reach installed repositories; the always-loaded
  workflow page names the flag.
- **Depends on**: M1, M4, M5
- **Delivery**: not a task of its own. `test_repo_assets_in_sync` checks the real tree, so each task that changes a
  shipped source runs `check_asset_sync.py --write` and commits its own `_assets/` copy. The template's task also
  owns `manifest.json` and `asset_targets.json`; the documentation task owns the `docs/sdd/WORKFLOW.md` row.
- **Interface Skeleton**:
  ```text
  python scripts/sdd/check_asset_sync.py --write      # copies sdd/templates/plan.md and the changed commands, rewrites manifest.json
  asset_targets.json: add "sdd/templates/plan.md" after "sdd/templates/intake.schema.json" (sorted order)
  docs/sdd/WORKFLOW.md command row: "... then launch its worker (`--inline` opts out); `--plan`: one approved plan instead of a brief"
  ```

### Module 7: Wiki page
- **Path**: `wiki/sdd-tooling/sdd/plan-lane.md` (new)
- **Responsibility**: when to use the lane, the approval gate, the two executions, how it closes, what it does
  not check.
- **Depends on**: M4

### Module 8: Jira intent for a plan
- **Path**: `packages/ai-parrot/src/parrot/sdd/jira_auto.py`
- **Responsibility**: `parrot sdd jira prepare` (step 11) accepts the plan as a brief source.
- **Depends on**: none
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot/src/parrot/sdd/jira_auto.py  (modifies :139)
  def _source_details(root: Path, source: Path, config: object) -> tuple[str, str, str | None]:  # verified: jira_auto.py:122
      """Unchanged contract; a source under sdd/briefs/ may end in ``.brief.md`` or ``.plan.md``, anything else still raises ValueError."""
  ```

---

## 4. Test Specification

### Unit Tests
| Test | Module | Description |
|---|---|---|
| `test_plan_template_sections_present` | M1 | every heading of the M1 skeleton is in the template |
| `test_filled_plan_template_parses` | M1, M2 | a filled template parses; `lane == "plan"`; `brief_path` ends in `.plan.md` |
| `test_plan_template_is_task_grammar` | M1 | `parse_declared_files` returns the declared rows and the validation-command parser returns at least one command |
| `test_brief_lane_defaults_to_brief` | M2 | the existing brief template still yields `lane == "brief"` and `.brief.md` |
| `test_brief_lane_rejects_unknown` | M2 | `lane: other` fails validation |
| `test_resolve_base_branch_reads_plan_frontmatter` | M3 | a worktree holding only `<slug>.plan.md` resolves its base branch |
| `test_prepare_accepts_plan_source` | M8 | `prepare` writes an intent for `<slug>.plan.md` and still rejects another suffix |
| `test_plan_lane_*` | M4 | refusals sit before the ledger claim; the four answers, the gate and inline execution are stated; the skill names the flag |

> Ladder warnings, justified: M7 is markdown with no logic; its content test lives in the command-contract file.
> M2, M3 and M8 are single changes, but the lines they add are new behaviour (a field default, a second file name,
> a second suffix), so each keeps its rows.

### Integration Tests
| Test | Description |
|---|---|
| `test_plan_scaffold_round_trip` | ensure a brief worktree, write a filled plan, `write_brief_index` with one task whose `file` is the plan: header `spec` is the plan path, `check_graph` reports no error, the close script closes `HOTFIX-<KEY>-1` in place and the plan's status line reads `done` |

### Validation Contract

tests:
- tests/sdd_scripts/test_brief_template_contract.py
- tests/sdd_scripts/test_brief_scaffold_integration.py
- tests/sdd_scripts/test_sdd_brief_command_contract.py
- tests/sdd_scripts/test_sdd_brief_twin_contract.py
- tests/sdd_scripts/test_sdd_done_brief_contract.py
- tests/sdd_scripts/test_check_asset_sync.py
- packages/ai-parrot/tests/sdd/test_brief_flow_meta.py
- packages/ai-parrot/tests/sdd/test_jira_auto.py
- packages/ai-parrot/tests/sdd/test_installer.py
- packages/ai-parrot/tests/sdd/test_no_repo_script_refs.py
markers: none

### Test Data / Fixtures

The new tests reuse `tmp_git_repo` (`tests/sdd_scripts/test_brief_scaffold_integration.py:38`) and the
placeholder-replacement pattern of `test_filled_template_parses`
(`tests/sdd_scripts/test_brief_template_contract.py`).

---

## 5. Acceptance Criteria

- [ ] AC1. `sdd/templates/plan.md` exists, is tracked, and carries every key and heading of the M1 skeleton.
- [ ] AC2. A filled plan passes `parrot sdd task graph` as the only task file of a brief index with
      `validation_contract: required`.
- [ ] AC3. `BriefMeta` accepts `lane: plan`, defaults to `brief`, rejects any other value; `brief_path` follows it.
- [ ] AC4. `resolve_base_branch` resolves a worktree that holds `<slug>.plan.md` and no `<slug>.brief.md`.
- [ ] AC5. `/sdd-brief` documents `--plan` in its usage line in all three command files.
- [ ] AC6. The procedure refuses `--plan --split` and `--plan --no-interview` (or a session that cannot ask)
      at step 1, before the ledger claim of step 4.
- [ ] AC7. The procedure states that before the approval nothing is written outside
      `sdd/state/.brief/<slug>-<RUN_ID>/` and no worktree is provisioned, and that *Cancel* releases a ledger claim.
- [ ] AC8. The approval offers *Implement here*, *Launch worker*, *Revise*, *Cancel*; `--inline` removes
      *Launch worker*; the choice is written to `execution` with `approved_at` and `approved_by`.
- [ ] AC9. Inline execution is specified as in §2: one commit per step holding code and the ticked plan,
      departures written into the plan in that commit, validation and lint after the last step, the
      `review_profile` rule, in-place close, no push of a red tree, no PR.
- [ ] AC10. `/sdd-done` Brief Lane step 2 reads the document named by the index `spec`, in both command files.
- [ ] AC11. `python scripts/sdd/check_asset_sync.py --check` passes and `asset_targets.json` lists the template.
- [ ] AC12. `wiki/sdd-tooling/sdd/plan-lane.md` exists (`parrot sdd techwiki check`).
- [ ] AC13. The regular lane is unchanged: every existing test of the Validation Contract passes unmodified.
- [ ] AC15. `parrot sdd jira prepare` accepts `sdd/briefs/<slug>.plan.md`; other suffixes are still refused.
- [ ] AC16. *Launch worker* writes one task file from `sdd/templates/task.md` and the index `file` points at it.
- [ ] AC14. No public symbol, file or dependency beyond §3 Interface Skeletons, §6 Edit Sites and §7 External
      Dependencies.

---

## 6. Codebase Contract

### Verified Imports
```python
from parrot.sdd.scripts.brief_meta import BriefMeta, parse_brief, write_brief_index, brief_task_id  # verified: brief_meta.py:89, :179, :270, :238
from scripts.sdd.brief_meta import parse_brief  # verified: scripts/sdd/brief_meta.py:4 (shim re-exporting the module above)
from parrot.sdd.scripts.check_task_graph import check_graph, parse_declared_files  # verified: check_task_graph.py:591, :127
```

### Existing Class Signatures
```python
# packages/ai-parrot/src/parrot/sdd/scripts/brief_meta.py
class BriefMeta(BaseModel):                       # line 89 — no model_config: unknown keys are ignored
    kind: Literal["brief"]
    slug: str
    key: str
    base_branch: str
    source: BriefSource
    jira_issue_key: str | None = None
    ledger_issue: str | None = None
    ledger_issues: list[str] = Field(default_factory=list)
    claim_actor: str | None = None                # line 102
    created: str
    @property
    def feature_id(self) -> str: ...              # line 159 — "BRIEF-<KEY>"
    @property
    def brief_path(self) -> str: ...              # line 164 — f"{BRIEFS_DIR}/{self.slug}.brief.md"
    @property
    def index_path(self) -> str: ...              # line 169
def parse_brief(doc_path: Path, *, config: SddConfig | None = None) -> BriefMeta: ...   # line 179
def brief_task_id(meta: BriefMeta, n: int) -> str: ...                                   # line 238 — "HOTFIX-<KEY>-<n>"
def decide_review_profile(*, task_count: int, base_branch: str, max_severity: str | None = None,
                          kinds: Sequence[str] = (), config: SddConfig | None = None) -> ReviewProfile: ...  # line 245
def write_brief_index(meta: BriefMeta, tasks: list[dict[str, Any]], worktree_root: Path, *,
                      max_severity: str | None = None, kinds: Sequence[str] = ()) -> Path: ...  # line 270
#   header "spec": meta.brief_path (line 290); each task needs id, slug, title, file (line 321)

# packages/ai-parrot/src/parrot/sdd/scripts/worktree_sync.py
def resolve_base_branch(wt: Path, override: str | None) -> str: ...   # line 189; brief lookup at line 201

# packages/ai-parrot/src/parrot/sdd/scripts/close_task.py
def sync_status_header(task_file: Path) -> bool: ...                  # line 57 — first "**Status**: pending|in-progress" → done
def _close_brief_task(repo_root, index_rel, task_id, feature_slug, verification, now) -> int: ...  # line 155 — exit 2 when entry "file" is missing

# packages/ai-parrot/src/parrot/sdd/scripts/check_task_graph.py
def parse_declared_files(task_md: str) -> dict[str, bool]: ...        # line 127 — rows under "## Files to Create / Modify"
#   "missing-validation-commands" is an error when the header says validation_contract: required (line 355)

# packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py
def collect_links(worktree: Path, index: dict) -> dict[str, set[str]]: ...   # line 131 — also reads the "spec" frontmatter (line 151)
```

### Integration Points
| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| plan document | `write_brief_index` | `parrot sdd brief write-index <plan.md> --tasks <tasks.json> --worktree-root <wt>` | `packages/ai-parrot/src/parrot/sdd/cli.py:371`, `brief_meta.py:342` |
| plan document | FlowMeta inference | `kind: brief` block without `type` | `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/sdd_meta.py:198` |
| one-task index | `sdd-worker` Brief Lane | "task files come from `tasks[].file`" | `.claude/agents/sdd-worker.md:234` |
| one-task index | `/sdd-done` Brief Lane | scans `sdd/briefs/<slug>.index.json` | `.claude/commands/sdd-done.md:120` |
| template | shipped assets | `("sdd/templates/*", HOST_ORDER)` | `scripts/sdd/check_asset_sync.py:50` |

### Does NOT Exist (Anti-Hallucination)
- ~~`sdd/templates/plan.md`~~ — does not exist (query: `ls sdd/templates | grep -ci plan` counts only `research_plan.*`)
- ~~`--plan` in `/sdd-brief`~~ — `grep -c -- '--plan'` is 0 in all three command files
- ~~`BriefMeta.lane`~~ — `grep -c 'lane' brief_meta.py` is 0
- ~~`wiki/sdd-tooling/sdd/plan-lane.md`~~ — does not exist
- ~~`/sdd-plan`~~ — no such command, and this spec adds none
- ~~`parrot sdd brief write-plan` / any new `parrot sdd` verb~~ — the `brief` noun has only `plan` and `write-index` (`cli.py:371`); `brief plan` prints a *worktree* plan and is unrelated to this lane
- ~~`BriefMeta.approved_at` / `approved_by` / `execution`~~ — frontmatter keys only, never model fields
- ~~a task file under `sdd/briefs/<slug>/tasks/` for an inline plan-lane run~~ — the plan is the task file; only *Launch worker* writes one

### Edit Sites (Blueprint Anchors)

Verified against: be1d853256

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `sdd/templates/plan.md` | CREATE | — | — | — |
| `wiki/sdd-tooling/sdd/plan-lane.md` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/sdd/scripts/brief_meta.py` | MODIFY | `    claim_actor: str | None = None` | `brief_meta.py:102` | 1 |
| `packages/ai-parrot/src/parrot/sdd/scripts/brief_meta.py` | MODIFY | `        return f"{BRIEFS_DIR}/{self.slug}.brief.md"` | `brief_meta.py:166` | 1 |
| `packages/ai-parrot/src/parrot/sdd/scripts/worktree_sync.py` | MODIFY | `        brief = wt / "sdd" / "briefs" / f"{slug}.brief.md"` | `worktree_sync.py:201` | 1 |
| `.claude/commands/sdd-brief.md` | MODIFY | `/sdd-brief <source> [--base-branch <branch>] [--no-interview] [--split] [--research full|light] [--inline]` | `sdd-brief.md:10` | 1 |
| `.claude/commands/sdd-brief.md` | MODIFY | `### 8. Stage the Draft` | `sdd-brief.md:118` | 1 |
| `.agent/workflows/sdd-brief.md` | MODIFY | `### 8. Stage the Draft` | `sdd-brief.md:122` | 1 |
| `.agent/workflows/sdd-brief.md` | MODIFY | usage line, same text as the command file | `sdd-brief.md:14` | 1 |
| `.agents/skills/sdd-brief/SKILL.md` | MODIFY | `Codex invocation: ` + the usage line | `SKILL.md:16` | 1 |
| `packages/ai-parrot/src/parrot/sdd/jira_auto.py` | MODIFY | `    if not source.name.endswith(".brief.md"):` | `jira_auto.py:139` | 1 |
| `.claude/commands/sdd-done.md` | MODIFY | `2. Read \`base_branch\` and \`ledger_issue\` from \`sdd/briefs/<slug>.brief.md\`` | `sdd-done.md:125` | 1 |
| `.agent/workflows/sdd-done.md` | MODIFY | same line | `sdd-done.md:124` | 1 |
| `packages/ai-parrot/tests/sdd/fixtures/asset_targets.json` | MODIFY | `  "sdd/templates/brief.md",` | `asset_targets.json:83` | 1 |
| `docs/sdd/WORKFLOW.md` | MODIFY | the `/sdd-brief <source>` row of the Commands table | `WORKFLOW.md:161` | 1 |
| `tests/sdd_scripts/test_brief_template_contract.py` | MODIFY | `def test_filled_template_parses(tmp_path: Path) -> None:` | `test_brief_template_contract.py:28` | 1 |
| `tests/sdd_scripts/test_brief_scaffold_integration.py` | MODIFY | `def test_brief_scaffold_round_trip(tmp_git_repo: Path, capsys, monkeypatch) -> None:` | `test_brief_scaffold_integration.py:38` | 1 |
| `packages/ai-parrot/tests/sdd/test_brief_flow_meta.py` | MODIFY | `def test_resolve_base_branch_reads_brief_frontmatter(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:` | `test_brief_flow_meta.py:61` | 1 |

`packages/ai-parrot/src/parrot/sdd/_assets/` is regenerated by `check_asset_sync.py --write`; it is never edited
by hand and has no row.

---

## 7. Implementation Notes & Constraints

### Patterns to Follow
- The plan keeps `kind: brief`. `lane` is the only discriminator; a new `kind` would break the FlowMeta
  inference at `sdd_meta.py:198`, which ships in the wikitoolkit wheel.
- Command twins: `.claude/commands/sdd-brief.md` and `.agent/workflows/sdd-brief.md` are separate sources with
  the same step numbering; the skill file is a summary that links to the command. All three change together.
- New template files need `git add -f` (`.gitignore:274`).
- From inside a worktree close the task with `close_task.sh`; `parrot sdd task close` resolves the main checkout.

### Known Risks / Gotchas
- **The plan is rewritten by the close script.** `sync_status_header` rewrites the first
  `**Status**: pending|in-progress` line of the task file. The template therefore has exactly one such line,
  directly under the title, and no step or section may repeat that text.
- **The engine cannot read a plan as a task file.** `_extract_task_id` (`complexity_collectors.py:178`) looks for the
  id in a `# ` heading within the first 10 lines, and the plan's frontmatter is longer. Hence the task file that
  *Launch worker* writes; see §8 Q1.
- **Host-applied files.** `.claude/commands/` is protected (`protected_paths.py:12`): the engine blocks any task that
  declares a file there, so M4 and M5 are implemented from a host session, not by a coder seat.
- **The agy command twin is derived.** `test_agy_preserves_full_procedure_with_native_handoff` rebuilds it from the
  Claude command, so both get the same text, and the new section must not repeat the step 12 launch command.
- **Step checkboxes are ticked only by inline execution.** A coder seat may not write under `sdd/`, so under
  worker execution the index task status is the record and the boxes stay open. `/sdd-done` reads the index,
  never the boxes.
- **Approval fields are not model fields.** `emit_brief_frontmatter` dumps only `BriefMeta`; a tool that
  round-trips a plan through it would drop `approved_at`, `approved_by` and `execution`. Nothing in the lane
  does; the command writes the frontmatter as text.
- **No limits (G5).** A vulnerability or a `critical` ledger issue may go through `--plan`. What still applies:
  the research floor, the human approval, `review_profile: full` whenever `decide_review_profile` says so, and
  every `/sdd-done` check.
- **Auto mode and the worker launch.** *Launch worker* runs the same command step 12 runs today and is subject
  to the same permission checks.

### External Dependencies

None.

---

## Consequences

<!-- decision-audit: input_digest=sha256:a98ecb319879af88f961960a7b9ccff44257bb938a0f6dce51491344b0451d82 evaluation_digest=sha256:f8ab1ab56fadb36dbd116ec1fb3851f2cfe43d68feec51db4030efab2d6e699f rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- `SPEC_BLOCK_MISSING`; path: /home/jesuslara/proyectos/ai-parrot/sdd/specs/sdd-brief-plan-lane.spec.md; message: no fenced yaml block under '## Decisions'

Coverage:
- Subsystems: sdd-tooling
- Unmapped tags: lightweight-lane, plan-mode, sdd-brief, sdd-done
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
      "lightweight-lane",
      "plan-mode",
      "sdd-brief",
      "sdd-done"
    ]
  },
  "diagnostics": [
    {
      "code": "SPEC_BLOCK_MISSING",
      "decision_id": null,
      "message": "no fenced yaml block under '## Decisions'",
      "path": "/home/jesuslara/proyectos/ai-parrot/sdd/specs/sdd-brief-plan-lane.spec.md"
    }
  ],
  "evaluation_digest": "sha256:f8ab1ab56fadb36dbd116ec1fb3851f2cfe43d68feec51db4030efab2d6e699f",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:a98ecb319879af88f961960a7b9ccff44257bb938a0f6dce51491344b0451d82",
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
    "taxonomy_digest": "27e82ce95be2f39f18b60533117a3fe30f38b4a95c87fb24c1911ecf4d2e4bda"
  },
  "status": "pass"
}
```

## 8. Open Questions

- [x] Shape of the lane — *Resolved by Jesus Lara, 2026-12-29*: a `--plan` flag on `/sdd-brief`.
- [x] Artifact — *Resolved by Jesus Lara, 2026-12-29*: `sdd/briefs/<slug>.plan.md` plus a minimal per-brief index.
- [x] Who implements — *Resolved by Jesus Lara, 2026-12-29*: chosen at the approval (here, or a worker).
- [x] Eligibility — *Resolved by Jesus Lara, 2026-12-29*: no limits.
- [x] Q1. Does the `sdd-coder` engine accept the plan as its task file? — *Resolved by a probe at `/sdd-task` time,
      2026-12-29*: no. `_extract_task_id` raises `Could not extract task ID from task content` on a document with the
      plan's frontmatter. The fallback written here applies: *Launch worker* writes one task file from the plan and
      points the index `file` at it; the inline branch and the engine are unchanged.
- [x] Q2. "Minimal index" means ONE task (`HOTFIX-<KEY>-1`) with the steps as checkboxes inside the plan —
      *Resolved by Jesus Lara, 2026-12-29*: yes. A brief is for a feature or mini-feature of one task; multi-step,
      multi-task work goes through the `sdd-worker` lane.
- [x] Q3. `--plan --no-interview` is refused — *Resolved by Jesus Lara, 2026-12-29*: yes, the approval is the
      lane's only gate.

---

## 9. Design Research Cross-Check

> Model: `gpt-5.6-luna` · Status: skipped (no accepted exploration document and no intake run — the spec was
> written from `--` notes plus a four-question clarification round)

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

Summary: **0** confirmed · **0** rejected · **0** escalated.

---

## 10. Documentation

- **Policy**: `required`
- **Pages**:
  - `wiki/sdd-tooling/sdd/plan-lane.md` — create: when to use `--plan`, the approval gate, inline and worker
    execution, closing with `/sdd-done`, what the lane does not check.
- **Also updated** (not wiki): `docs/sdd/WORKFLOW.md` Commands table.
- **API modules**:
  - `parrot.sdd.scripts.brief_meta`

---

## Worktree Strategy

- **Isolation**: one feature worktree; the `sdd-coder` engine gives each task its own sub-worktree inside it.
- **Module dependency graph**: M1 → M2 (the template's `lane` key parses only with the field); M4 → M1, M2, M8 (the
  procedure names the template, the path `brief_path` returns and the Jira step on a plan); M7 → M4, M5 (it documents
  both). M2, M3, M5 and M8 have no edge between them and run concurrently.
- **Shared files**: `test_brief_template_contract.py` (M1, M2) and `test_sdd_brief_command_contract.py` (M4, M7); both
  pairs are already serialized by their dependency.
- **Exclusive resources**: none. Each task commits only the `_assets/` copies of the sources it changes.
- **Cross-feature dependencies**: none.

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-29 | Jesus Lara (with Claude) | Initial draft |
| 0.2 | 2026-12-29 | Jesus Lara (with Claude) | Q2 and Q3 resolved; approved |
| 0.3 | 2026-12-29 | Jesus Lara (with Claude) | Found while decomposing: Q1 resolved (worker branch writes one task file), M8 added (Jira intent rejected `.plan.md`), assets regenerated per task, Validation Contract extended |
