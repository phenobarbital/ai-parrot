---
# SDD flow type and base branch (FEAT-145).
# - type: feature  (default)  → base_branch: the base_branch in sdd/config.json (or any non-hotfix branch)
# - type: hotfix              → base_branch MUST be the hotfix_base in sdd/config.json
type: feature
base_branch: dev
# projects: parts of the codebase this doc concerns. Use the project areas of your
#   repository (`sdd/CONVENTIONS.md` § Project areas, or the `projects` list in
#   `sdd/config.json`). Unknown values warn, not fail.
projects: [sdd-tooling, ai-parrot]
# tags: free-form kebab-case keywords for organizing specs (e.g. memory, mcp).
tags: [acceptance-criteria, coverage, traceability, sdd-task, sdd-done]
---

# Brainstorm: Acceptance and coverage for sdd-done

**Date**: 2026-12-29
**Author**: Codex with Jesus Lara
**Status**: exploration
**Recommended Option**: B

---

## Problem Statement

A maintainer can see every task marked done and still have no answer to “Who implemented AC3, and what ran
to check it?” A dropped criterion leaves no task to fail. A passing feature suite can also hide a missing
task record. Reviewers need to see the distinction before the host marks the feature complete.

The proposal in `artifacts/sdd-acceptance-convergence.proposal.md` suggested two specs. Discovery selected
**one feature** spanning spec authoring, task coverage and host closeout. Of 958 non-internal indexes on
`dev` at `473b075181`, 84 of 6,889 task entries already carry `acceptance_criteria`, two headers carry
`acceptance_coverage`, and none declares `acceptance_contract`. A global enforcement switch would disrupt
existing work.

There is also a timing problem. The last task can set the feature's `completed_at` before the host sees the
feature. That would send ordinary acceptance gaps to the completed-feature fix lane. For required indexes,
the host needs to own the final timestamp.

## Constraints & Requirements

- Give each observable §5 criterion a stable ID. Require coverage in both directions for new feature
  indexes. Existing indexes remain advisory, with no automatic edits, task creation or bulk migration.
- Run the deterministic acceptance decision in `sdd-done`. Use verified covering tasks and recorded validation.
  Display evidence and its limits. A task mapping alone cannot establish implementation correctness.
- Block uncovered and failed criteria. Warn on missing executable evidence for otherwise verified tasks.
  An outstanding required check still blocks under the existing host rules.
- Automatically add actionable missing work, reuse open work and pause for implementation. Escalate after
  two unsuccessful remediation rounds. A finished feature stays closed and goes through the issue ledger.
- Preserve dry runs, host confirmation for successful closeout, existing lint, E2E, docs, test, hook, ledger,
  Jira and branch policies. Keep brief and hotfix flows unchanged in v1.
- No extra reviewer, provider calls, worker gate, test selection changes or new dependency. Keep the report
  useful without the local proposal file, a network connection or release escrow.

---

## Options Explored

### Option A: Let the host interpret the files at closeout

Teach the host workflow to read numbered criteria, join task IDs to recorded results and handle missing
work in the same procedure. Keep the existing graph check unchanged.

**Pros**
- Smallest initial change. Authors can try the report immediately.

**Cons**
- Detects missing assignments only after implementation. Each host has to interpret malformed IDs, stale
  evidence and retries consistently. Cannot guarantee the required planning check or reproducible verdicts.

**Effort** Medium

**Libraries / Tools**

| Package | Purpose | Notes |
|---|---|---|
| Existing SDD commands and Git | Gather task and commit evidence | Host interpretation varies |

**Existing Code to Reuse**
- `.claude/commands/sdd-done.md:156-171` and `.agents/skills/sdd-done/SKILL.md:158-176` gather and present evidence.
- `.claude/commands/sdd-task.md:275-319` describes task creation and ID allocation.

---

### Option B: Check coverage during planning and evidence during closeout

Use one §5 parser and coverage map in the spec, graph and closeout commands. A read-only check produces
the criterion table and proposed actions. The host applies those actions only after displaying the report
and confirming its inputs are current.

**Pros**
- Finds uncovered criteria before coding. Reuses one definition of coverage across hosts.
- Separates a repeatable verdict from ID reservation, task creation and issue filing. Supports dry runs
  and lets the host stop cleanly before completion.

**Cons**
- Changes the owner of the feature timestamp for required indexes. Needs coordinated tests for task
  finalization, closeout, worktree status, retries and installed command copies.
- A wrong but syntactically valid mapping can still look convincing.

**Effort** High

**Libraries / Tools**

| Package | Purpose | Notes |
|---|---|---|
| Python standard library and Git | Parse text, normalize IDs, fingerprint inputs and resolve HEAD locally | Python >=3.11.5,<3.14 |
| Pydantic >=2.12.5,<3 | Validate reports at the SDD boundary | Keep the test kernel stdlib-only |
| pytest >=8.0 | Exercise temporary repositories and recorded suites | Existing core test dependency |

**Existing Code to Reuse**
- `packages/ai-parrot/src/parrot/sdd/scripts/check_spec_ladder.py:106-136` and
  `packages/ai-parrot/src/parrot/sdd/scripts/check_task_graph.py:591-614`
  supply the parsing and finding patterns.
- `packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/report.py:487-507` loads structured records.
- `packages/ai-parrot/src/parrot/sdd/scripts/close_task.py:71-100` controls the early completion stamp.

---

### Option C: Install acceptance as a blocking pre-PR hook

Keep the planning checks from B. Register the evidence check as a built-in hook. Have the host consume
the hook's proposed work before it exits on a blocking result.

**Pros**
- Offers a configurable deployment path for projects already using hooks. Reuses hook execution and reporting.

**Cons**
- A missing hook can bypass an index's required policy. The hook currently runs before the host classifies
  tasks. It would need a new context and a special failure path for follow-ups.
- Still needs the timestamp change. Adds configuration and a second place to decide whether to block.

**Effort** High

**Libraries / Tools**

| Package | Purpose | Notes |
|---|---|---|
| Existing closeout hook dispatcher and Pydantic v2 | Configure the check and return its result | Requires a new built-in registration |

**Existing Code to Reuse**
- `packages/ai-parrot/src/parrot/sdd/scripts/closeout_hooks_config.py:15-18,36-57` defines events and hook kinds.
- `.claude/commands/sdd-done.md:324-342` dispatches pre-PR hooks.

---

## Recommendation

Choose **Option B**. It catches an omission while the author can still fix a mapping and gives the host
a precise list of work when implementation falls short. The extra lifecycle work is justified because
both A and C would still need to keep an unaccepted feature open. Ship the parser, graph check, evidence
report and remediation together. Enable the required header only when all consumers understand it.

---

## Feature Description

### User-Facing Behavior

A spec author writes `- [ ] **AC1** Exporting an empty selection returns an empty CSV with the header row.`
A task author adds `Covers: AC1, AC3`. The graph check reports unresolved IDs and uncovered criteria before
the task set is committed. At closeout the maintainer sees a row for every criterion, including the ones
that no task mentions.

| Criterion | Covering tasks | Evidence | Result | Host action |
|---|---|---|---|---|
| AC1 | TASK-101 | Verified, 3 passed | evidenced | Continue |
| AC2 | TASK-102 | Verified, no usable record | unevidenced | Warn |
| AC3 | — | No mapping | uncovered | Add a pending task |
| AC4 | TASK-103, TASK-104 | First passed, second failed validation | failed | Reuse the open repair or append one for TASK-104 |

In this example closeout stops. The host lists the pending IDs and the command to resume implementation.
Running `sdd-done` again immediately shows the same work. After implementation, the next run checks fresh
evidence. If only AC2 still warns, the host may proceed through the usual confirmation and remaining gates.
The verification report and PR retain the warning.

### Internal Behavior

1. **Address the criteria.** Proposed `parrot sdd spec criteria <spec> [--json]` reads only the level-two
   §5 section. Ignore comments and fenced examples, preserve continuation lines, and return ID, text and
   checked state. Write positive `AC<N>` IDs. Read `AC1`, `AC-1` and `AC01` as the same key. Reject duplicates
   after normalization, missing numbers, empty sections and template placeholders. Keep approved IDs stable,
   including across removals. A checkmark never supplies evidence. Proposed exits are 0 pass, 1 findings,
   2 invalid input.
2. **Connect tasks.** Copy each task's `Covers` line to its index entry's `acceptance_criteria` list.
   Use that list as the machine-readable mapping, with a consistency check against the task. New feature
   headers declare `acceptance_contract: required` and `acceptance_contract_sha` over normalized ID/text
   pairs sorted by numeric ID. Ignore checkbox state and formatting-only whitespace. A changed statement
   requires a reviewed remap before refreshing the stamp. Never silently restamp during closeout.
3. **Check both directions.** Extend `parrot sdd task graph` with `criterion-uncovered`, `criterion-unknown`,
   `task-without-criterion`, mapping mismatch and `criteria-stale`. Required indexes fail. Legacy indexes
   warn and may display an unambiguous inverted `acceptance_coverage` map when task lists are absent.
   Conflicting legacy sources get a diagnostic. Report unmappable legacy sections once.
4. **Keep the feature open.** Finalization still closes individual tasks and records their evidence.
   For required feature indexes only, defer the first feature-level `completed_at` to successful host
   closeout. All tasks terminal means ready for verification, subject to normal worktree health checks.
   Preserve an existing completion timestamp on every path.
5. **Evaluate on the host.** After test reconciliation and pre-PR hooks, use the task classifications
   computed in the verification step, before confirmation or writes. Proposed
   `parrot sdd converge check --feature <FEAT> --worktree <path> [--json]` consumes the host's structured
   per-task verdicts and the recorded suites. Resolve HEAD locally. Include a report ID, feature, HEAD,
   §5 digest, mapping and evidence fingerprints, task IDs, outcomes, reasons and proposed actions.
   Recheck these inputs immediately before applying an action or stamping completion. Treat the subsequent
   metadata commit separately from the implementation HEAD evaluated by the report.
6. **Apply the verdict.** No covering task means uncovered. Any unverified covering task or attributable
   failed validation means failed. Otherwise every covering task must have trustworthy passing validation
   to count as evidenced. Missing evidence on any verified task yields unevidenced. For required indexes
   use exit 0 for no blockers (warnings included), 1 for actionable gaps, 2 for invalid inputs and 3 for
   stale inputs. Invalid or stale inputs stop for correction without generating work. Keep an uncovered
   criterion actionable even when the planning check would reject that mapping.
7. **Add only missing work.** On a normal blocked run, show the report, then automatically reuse a matching
   pending or active task or append a pending task to the feature worktree. Match by feature, canonical
   criterion and failed obligation, independently of report ID and HEAD. Link `discovered_from` to
   `converge:<report_id>`, include covered IDs and identify the original failed task or missing requirement.
   Reuse task generation rules for scope, blueprint, dependencies, declared files and validation commands.
   Reserve IDs through the existing feature allocator only after deduplication. Validate the candidate graph
   and commit only the new task files and index together. Pause before completion, push, PR or cleanup.
8. **Recheck the original failure.** A passing repair alone cannot cancel a failed covering task. Re-run
   its failed checks and re-evaluate that task against current files and commits, including the linked
   repair. Retain the earlier failure in history. Close the gap only when all affected obligations verify.
   Record each remediation batch and outcome durably in the feature index. Count a failed round only after
   the assigned work has been attempted and rechecked. After two unsuccessful rounds, show the unresolved
   criteria and evidence to the operator and stop appending. A later successful check can still close.

### Edge Cases & Error Handling

- **Missing versus failed.** Require actual passing execution. Skips alone, zero tests, cache-only results,
  corrupt files and an aggregate `_rerun` cannot establish a task pass. Preserve existing baseline handling.
  A configured feature command still gates the feature. Attribute it to a task only with an explicit link.
- **Freshness.** A report for another HEAD is stale. Older task results need traceable validation against
  the task revision and unchanged relevant inputs. A record can retain earlier suites under a newer SHA.
  Treat ambiguous results as unevidenced and explain why. Never erase a known failed obligation through
  missing records, reordering or a later unrelated pass.
- **Repeated or interrupted runs.** Serialize mutation per feature, re-read before reserving IDs, and
  recover an interrupted batch by its stable keys. Never publish a partial graph or fabricate IDs after a
  reservation failure. Polling open work, dry runs and unchanged retries consume no rounds.
- **Unclear task scope.** If the approved spec and existing task contracts cannot supply a valid blueprint,
  show the missing inputs and keep closeout blocked. Avoid inventing edit sites or validation commands.
- **Already completed.** For a required feature with a timestamp, keep the index intact. File or reuse a
  ledger issue with `discovered_from: spec:FEAT-<N>`, record the criterion and report reference separately,
  and direct the operator to `sdd-fix`. A failed ledger write leaves a visible unresolved gap.
- **Overrides.** Dry runs preview actions without reservation, issue creation, writes or retry increments.
  Recommend that `--force` cannot turn an acceptance blocker into a pass. Existing forced or partial task
  labels require fresh host verification. Legacy acceptance warnings never add blockers or launch repairs.

---

## Capabilities

### New Capabilities

- `acceptance-identity` gives §5 stable, validated IDs. *If not built*, revisions cannot be traced reliably.
- `acceptance-coverage` checks the task mapping in both directions. *If not built*, planning can omit AC3 silently.
- `acceptance-evidence` reports current per-criterion validation. *If not built*, a completed task list can hide failed or absent checks.
- `acceptance-remediation` appends or reuses bounded follow-up work. *If not built*, the operator must reconstruct gaps and prevent duplicate tasks manually.

### Modified Capabilities

- `scripts-close-task-fixes` retains task closure and defers the required feature stamp to the host.
- `sdd-done-tests` supplies task evidence to the new report while preserving existing test gates.

### Deferred Capabilities

- Deferred: `criterion-test-tags` — revisit if task-level results routinely overstate coverage.
- Deferred: `semantic-acceptance-review` — revisit if wrong mappings warrant a separate read-only assessment.
- Deferred: `escrow-integration` — revisit when FEAT-841 defines how release policy consumes reports.
- Deferred: `legacy-backfill` — revisit for explicitly reopened features that need enforcement.

---

## Impact & Integration

| Affected component | Impact type | Notes |
|---|---|---|
| Spec and task templates, workflow schema | Extends | Numbered examples, Covers line, index contract and lifecycle |
| SDD CLI and graph | Extends | Two proposed commands and new graph findings |
| Task finalization and worktree status | Modifies | Distinguish readiness from acceptance for required features |
| Host closeout and fix routing | Modifies | Report before writes, pause on gaps, retain completed history |
| Claude, Codex and Antigravity procedures and installed assets | Modifies | Keep source and shipped copies in sync, test fresh installations |
| Test kernel and issue planner | Depends on | Read existing records and use established parent links |

Test the full sequence in a temporary Git repository. Include normalized ID collisions, a fenced fake
criterion, stale §5, unknown tasks or IDs, two tasks covering one criterion, a host-deferred check, a failed
repair, an immediate repeat, two unsuccessful rounds, recovery, completed-feature routing and a legacy
index. Assert both the report and the exact files and ledger operations allowed in each case.

---

## Code Context

### User-Provided Code

No implementation snippets were pasted. The supplied proposal is a local design input. Its proposed field
spellings are `acceptance_criteria: ["AC1", …]`, `"acceptance_contract": "required"` and
`discovered_from: "converge:<report_id>"`. The user chose one feature and deterministic host checks.

### Verified Codebase References

Verified inline at `473b075181`. Paths beginning with `parrot/` below are relative to
`packages/ai-parrot/src/`. All other paths are repository-relative.

#### Classes & Signatures

| Source | Existing signature or declaration | Reuse or limit |
|---|---|---|
| `parrot/sdd/scripts/check_spec_ladder.py:106-136` | `def _mask_fences(spec_md: str) -> str`, `def _prose(spec_md: str) -> str`, `def _section(prose: str, heading: str) -> str` | Prose filtering fits. The section helper only matches level three, while §5 is level two. |
| `parrot/sdd/scripts/check_task_graph.py:94-124,591-614,771-777` | `class Finding(BaseModel)`, `class GraphReport(BaseModel)`, `def check_graph(index_path: Path, root: Path) -> GraphReport` | Add coverage findings before returning the report. The internal task projection drops extra keys. |
| `parrot/sdd/scripts/close_task.py:71-100` | `def update_index(index: Path, task_id: str, verification: str, completed_file: str, now: str) -> None` | Writes the task and feature timestamps when the last task closes. |
| `parrot/sdd/scripts/finalize_task.py:107-121,719-727` | `def _verification_for(evidence: TaskCompletionEvidence) -> str` | Deferred checks yield partial verification. Finalization invokes closure and checks postconditions. |
| `parrot/flows/dev_loop/test_scope/report.py:37-70,487-507` | `class SuiteResult`, `class TaskTestRecord`, `def load_records(feature_id: str) -> tuple[dict[str, TaskTestRecord], list[str]]` | Frozen dataclasses and loader diagnostics. Check feature and task identity before joining. |
| `parrot/sdd/scripts/closeout_hooks_config.py:36-57` | `class HookKind(str, Enum)`, `class HookSpec(BaseModel)` | Existing alternative hook boundary for Option C. |

#### Verified Imports

Direct imports resolved against the checkout. The package initializers at `parrot/sdd/__init__.py:1-5`
and `parrot/sdd/scripts/__init__.py:1-5` deliberately avoid re-exports.

```python
from parrot.sdd.scripts.check_spec_ladder import _prose  # parrot/sdd/scripts/check_spec_ladder.py:124
from parrot.sdd.scripts.check_task_graph import Finding, GraphReport, check_graph  # parrot/sdd/scripts/check_task_graph.py:94-103,591
from parrot.sdd.scripts.close_task import update_index  # parrot/sdd/scripts/close_task.py:71
from parrot.flows.dev_loop.test_scope.report import SuiteResult, TaskTestRecord, load_records  # parrot/flows/dev_loop/test_scope/report.py:38-57,487
```

#### Key Attributes & Constants

- `sdd/templates/spec.md:271-283`, `sdd/templates/task.md:275-291` and `sdd/WORKFLOW.md:247-284`
  currently show generic checkboxes, task validation and the per-spec schema. Compare numbered examples in
  `sdd/specs/wikitoolkit-new-ingestion.spec.md:863-867`, padded IDs in
  `sdd/tasks/index/video-reel-omni-veo-reliability.json:52-55` and the reverse mapping in
  `sdd/tasks/index/lancedb-vector-store.json:12-19`.
- `parrot/sdd/scripts/check_task_graph.py:83-84,97-115` defines `VALIDATION_CONTRACT = "required"`,
  `Finding.level: str`, `Finding.code: str` and `GraphReport.findings: list[Finding]`.
  Keep acceptance enforcement independent. `parrot/sdd/scripts/check_spec_ladder.py:19` shows fixed exit codes.
- `parrot/sdd/cli.py:327-334,367-370,378-381` registers task, spec and test commands.
  `.claude/commands/sdd-spec.md:683-710` and `.claude/commands/sdd-task.md:474-481,528-536` are the planning gates.
  `.claude/commands/sdd-task.md:279-302,314-341,380-389` covers the remote reservation side effect,
  active files, pending entries, blueprint and completed-feature handoff.
- `parrot/flows/dev_loop/test_scope/report.py:31-33,42-53,60-70,413-428` defines
  `RERUN_RECORD = "_rerun"`, `SuiteResult.status: str`, `SuiteResult.exit_code: int`,
  `TaskTestRecord.head_sha: str` and `TaskTestRecord.suites: tuple[SuiteResult, ...]`. Prior suites survive
  a merge into a new record. `parrot/sdd/scripts/test_report.py:107-113,133-136` handles missing data and
  separates the feature rerun. `parrot/sdd/scripts/review_checkpoint.py:1-8` documents local Git provenance.
- `.claude/commands/sdd-done.md:281-324,372-429,475-478` orders host evidence, classification, confirmation
  and stamping. Compare `.agents/skills/sdd-done/SKILL.md:158-192`. Integrate by behavior across hosts.
  `parrot/sdd/scripts/worktree_status.py:428-440,542-544` separates readiness checks from a closed-state
  heuristic that also treats all terminal tasks as closed. Audit that heuristic for required indexes.
- `parrot/knowledge/wiki/ledger/fix_planner.py:166,236-244` matches a parent via `spec:FEAT-<N>` and uses
  the feature timestamp. A convergence report ID alone loses that parent link.
- `parrot/sdd/_assets/manifest.json:33-34,75-76,96-97,226-227,282-283,306-307,428-429,491-492,518-519,682-683,709-710`
  maps the three host surfaces and both templates. Check installed copies alongside the source procedures.
- `packages/ai-parrot/pyproject.toml:18,54,891` pins the Python, Pydantic and pytest ranges.
  `packages/ai-parrot/tests/sdd/test_check_spec_ladder.py:113-161` provides parser fixture examples.
- Recent changes worth regression tests include deferred host checks (`297de3bd37`), task ID guidance
  (`9ad06eb1c1`), graph protections (`745aa7810e`) and in-place brief closure (`dc3327fb89`).

### Does NOT Exist (Anti-Hallucination)

- The SDD CLI has no `spec criteria` or `converge check` registration. No `ConvergenceReport`,
  `criterion-uncovered` finding or `acceptance_contract` reader was found under `parrot/sdd/`.
- There is no §5 checkbox model in the existing dev-loop `AcceptanceCriterion` alias.
  `parrot/flows/dev_loop/models/base.py:116-119` defines a discriminated union of flowtask, shell and manual
  criteria. A parsed checkbox should never become an executable instruction.
- No per-suite HEAD exists on `SuiteResult` (`parrot/flows/dev_loop/test_scope/report.py:37-70`).
  The task record owns the SHA. A successful renderer exit cannot substitute for validation.

---

## Parallelism Assessment

- **Internal parallelism** — Parser fixtures and host report examples can be drafted independently.
  Land the shared contract first, then coverage, timestamp ownership, evaluation and remediation. Enable
  enforcement and synchronize installed copies last.
- **Cross-feature independence** — FEAT-1092 has an active worktree and edits the same closeout procedures
  and packaged manifest (`sdd/specs/sdd-brief-plan-lane.spec.md:287-305`). Coordinate those edits.
  `sdd/proposals/sdd-migration.proposal.md:2-12` discusses moving the package. Verify paths again at spec time.
  FEAT-841 lists scope completeness in `sdd/proposals/monitor-agent.proposal.md:196` and remains independent.
- **Recommended isolation** — `per-spec`.
- **Rationale** — One worktree keeps the CLI, host contracts and index lifecycle consistent across commits.

---

## Open Questions

- [x] One feature or separate deliveries? — *Owner: Jesus Lara*: One feature on dev covering planning and closeout.
- [x] Who evaluates acceptance? — *Owner: Jesus Lara*: The sdd-done host uses verified covering tasks and recorded validation without an extra reviewer.
- [x] What blocks? — *Owner: Jesus Lara*: Uncovered or failed criteria block. Missing executable evidence warns. Legacy indexes stay advisory.
- [x] Where does remediation go? — *Owner: Jesus Lara*: Reuse open tasks or append missing work automatically. Route completed features through sdd-fix.
- [x] When does the host retry? — *Owner: Jesus Lara*: Pause for implementation, recheck on the next sdd-done and escalate after two unsuccessful rounds.
- [ ] Which existing records can safely establish an older suite's provenance without re-execution? — *Owner: SDD maintainers*
- [ ] Which task blueprint fields can be derived for a wholly uncovered criterion when the spec names no edit site? — *Owner: SDD maintainers*
