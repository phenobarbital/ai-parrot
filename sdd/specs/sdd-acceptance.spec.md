---
jira: NAV-11050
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
docs:
  policy: required
  pages: [wiki/sdd-tooling/sdd/acceptance.md]
  api_modules: [parrot.sdd.scripts.check_spec_criteria, parrot.sdd.scripts.converge]
---

# Feature Specification: Acceptance and coverage for sdd-done

**Feature ID**: FEAT-1093
**Date**: 2026-12-29
**Author**: Codex with Jesus Lara
**Status**: approved
**Target version**: next minor
**Source**: `sdd/proposals/sdd-acceptance.brainstorm.md` (Option B)

---

## 1. Motivation & Business Requirements

### Problem Statement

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

### Goals

- G1. One feature on dev covering planning and closeout. Give every observable §5 criterion a stable ID and check ownership in both directions.
- G2. The sdd-done host uses verified covering tasks and recorded validation without an extra reviewer.
- G3. Uncovered or failed criteria block. Missing executable evidence warns. Legacy indexes stay advisory.
- G4. Reuse open tasks or append missing work automatically. Route completed features through sdd-fix.
- G5. Pause for implementation, recheck on the next sdd-done and escalate after two unsuccessful rounds.
- G6. Keep required features open until host acceptance. Preserve existing gates, host parity and installed workflows.

### Non-Goals (explicitly out of scope)

- No new reviewer, model calls, worker gate, test selection changes, automatic implementation, new dependencies or changes to brief and hotfix behavior.
- Deferred: `criterion-test-tags` — revisit if task-level results routinely overstate coverage.
- Deferred: `semantic-acceptance-review` — revisit if wrong mappings warrant a separate read-only assessment.
- Deferred: `escrow-integration` — revisit when FEAT-841 defines how release policy consumes reports.
- Deferred: `legacy-backfill` — revisit for explicitly reopened features that need enforcement.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:9c3e43b29b116f2277bfdd93cc65326e9c553585c17d90caabe6fa9223cab60e evaluation_digest=sha256:681b75ef225f007ae64db31ae8ec05cb21601a112d36cd74ca97fab1bf98566e rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

Use one §5 parser during authoring, planning and closeout. The task graph catches missing assignments
before implementation. At closeout the host shows one row per criterion, including the task IDs, actual
validation outcomes, missing evidence and next action. The table answers which tasks support an outcome.
It cannot prove that the author chose the right tasks.

For example, AC1 has verified work and three passes. AC2 has a verified task whose temporary record is
gone. AC3 has no task. AC4 has two owners and the second failed. The host warns about AC2, creates a
pending task for AC3, and reuses or adds a repair for AC4. It prints the IDs and pauses. A repeat with
unchanged inputs returns the same actions. If the next check verifies AC3 and the original AC4 failure
has cleared, only AC2 warns. The normal confirmation and release checks can proceed.

### Component Diagram

```text
§5 checkboxes ──→ canonical criteria ───┬──→ task graph ←── task Covers + index
                                      │
local Git + host verification ────────┼──→ convergence report ←── task suites
                                      │          │
                                      │          ├── invalid/stale → correct inputs
                                      │          ├── gaps → open work or ledger → pause
                                      │          └── clear → confirm → recheck → stamp
                                      └── revised §5 → review mapping before reuse
```

### Integration Points

| Existing component | Integration type | Contract |
|---|---|---|
| Spec and task templates | Extend | Numbered outcomes, one Covers line, existing Validation Commands section |
| SDD CLI and graph | Extend | Same parser for authoring and graph findings. Existing validation and dependency checks remain independent. |
| Finalization and status | Modify | Keep individual task notes, timestamps and verification. Defer feature completion on required indexes. |
| Test kernel | Read | Read task records and diagnostics. Preserve selection, configured commands, baseline classification and required host reconciliation. |
| Host verification | Modify | Classify tasks after host tests and blocking hooks. Print criteria before any acceptance mutation or confirmation. |
| Task allocator and issue ledger | Reuse | Reserve only missing work from the base checkout. Use ledger parent links for completed features. |
| Installed procedures | Modify | Deliver the same semantics in Claude, Antigravity and Codex with their existing host rules. |

### Data Models

Use strict Pydantic v2 models at the new SDD boundaries. Reject extra fields in new payloads, duplicate
JSON keys, invalid enums, contradictory identifiers and non-finite numbers. Preserve unrelated index keys.
Keep the existing test kernel independent of Pydantic. All digest strings below are lowercase SHA-256
hex of compact UTF-8 JSON with sorted object keys. Lists only sort where explicitly stated.

| Record | Required data and invariants |
|---|---|
| CriteriaReport | Ordered criteria with canonical ID, display text, checked flag and source line. Findings carry code, line, message and optional ID. Digest present only for a valid set. |
| Feature index | Existing fields plus `acceptance_contract: "required"`, `acceptance_contract_sha`, task `acceptance_criteria: list[str]` and optional append-only `acceptance_rounds`. New ordinary features opt in at creation. Never silently upgrade an existing index. |
| Host input | Schema 1, feature ID, local implementation HEAD, index digest, one unique verdict per indexed task with task ID, verification, commit and file evidence, required check outcomes, and attributable run references. A run reference includes task, revision, validated command identity, outcome, counts and source. No raw environment, output or secrets. |
| ConvergenceReport | Schema 1, report ID, feature, policy, HEAD, contract SHA, index/mapping and evidence digests, diagnostics, rows in §5 order, proposed actions, exit code. Each row names criterion, text, sorted owners, reasons, evidence references, state and action keys. |
| Remediation history | Round number, triggering report ID and input digests, stable obligation keys, original task/check, assigned task IDs, attempt fingerprint, outcome and follow-up report ID. Append events for assignment and recheck. Keep earlier failure evidence. |

The report ID hashes the normalized inputs and policy version, excluding wall time and report location.
A stable obligation key hashes feature ID, canonical criterion, original failed task and check identity
(or a single missing-owner sentinel). A repair inherits its original key. A change to HEAD or report ID
alone never creates a second obligation.

Use the following JSON keys at the host boundary. Arrays are ordered and empty arrays are explicit.

| Payload | Fields |
|---|---|
| Check stdin | `schema_version=1`, `feature_id`, `head_sha`, `index_sha`, `tasks[]`. Compute `index_sha` from the complete parsed index before any host edits. |
| Task | `task_id`, `verification` (verified, partial, forced or missing), `commits[]` (full local commit IDs), `files[]` (declared relative paths), `required_checks[]`, `runs[]` |
| Required check | `check_id`, `outcome` (passed, failed or pending). The host builds the list from the task's `host_deferred` lines and Validation Commands. |
| Run | `task_id`, `head_sha`, `command_sha` (digest of the validated argument vector), `outcome` (passed, failed, timed_out or unavailable), integer `passed`, `failed`, `errors`, `skipped`, plus `source` (host or task) and `check_ids[]` (the required checks this run covers, empty when none). Require nonnegative counts. |
| Report | `schema_version`, `report_id`, `feature_id`, `policy`, `head_sha`, `acceptance_contract_sha`, `index_sha`, `mapping_sha`, `evidence_sha`, `diagnostics[]`, `rows[]`, `actions[]`, `exit_code`. Invalid inputs may omit unavailable facts and never carry actions. |
| Apply stdin | `verification` (check stdin), `packets[]` (one per new task with `obligation_key`, `title`, `task_markdown`, `depends_on[]`). The host supplies task content using approved contracts. The writer derives ownership, provenance, IDs and paths. Reused work and issue filing need no packets. |

Check that referenced commits are ancestors of the evaluated HEAD, file evidence matches declared
operations and outcomes agree with the available records. A successful host recheck for the same
obligation supersedes a prior failure only with fresh evidence. Runs carry no ordering, so a failure in
the current input wins over any pass there. A failure recorded in `acceptance_rounds` is superseded only
by a `source: host` pass at the evaluated HEAD.

The host owns required check identity. A `check_id` is the test ID or suite named by a `host_deferred`
line, or the `command_sha` of a Validation Command. `converge` trusts that list and treats a `partial`
task with no required check entry as invalid input. A deferred check is cleared only by a `source: host`
pass at the evaluated HEAD that lists its `check_id` in `check_ids[]`. Reject conflicting or duplicate
packets. On malformed evidence distinguish a broken host envelope (invalid) from an absent optional
suite (warning). No task can supply its own host verdict.

### Remediation history

`acceptance_rounds` is an append-only array of events. Array order is event order. Every event has exactly
these keys.

| Key | Value |
|---|---|
| `event` | assigned or rechecked |
| `round` | positive integer |
| `report_id` | report that triggered the assignment |
| `index_sha`, `evidence_sha` | input digests of the report that produced the event |
| `obligation_key`, `criterion` | stable obligation key and canonical criterion ID |
| `original_task_id`, `check_id` | original failed task and check, both null for a missing owner |
| `task_ids[]` | tasks assigned to the obligation |
| `attempt_fingerprint` | implementation attempt identity, null on assigned |
| `outcome` | failed or passed on rechecked, null on assigned |
| `followup_report_id` | report of the recheck, null on assigned |

An obligation stays open until its latest event is `rechecked` with `outcome: passed`.

### Encoding and report shape

- **Digests.** `index_sha`, `command_sha`, `mapping_sha`, `evidence_sha` and `report_id` are the lowercase
  SHA-256 of the UTF-8 bytes of `json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
  allow_nan=False)`. `index_sha` hashes the parsed index, `command_sha` the argument vector as a list of
  strings (no normalization), `mapping_sha` the criterion-to-owners map, `evidence_sha` the host input plus
  the task records read, and `report_id` every other report field plus the policy version.
- **Rows.** `criterion`, `state` (uncovered, failed, unevidenced or evidenced), `owners[]` and `reasons[]`.
- **Actions.** `kind` (plan_owner or repair), `obligation_key`, `criterion`, `original_task_id` and `check_id`
  (the last two null for a missing owner). Only uncovered and failed rows of a required feature carry actions.
- **Diagnostics.** `code`, `message`, `task_id` and `criterion`, the last two nullable. No raw commands or output.
- **Obligation key.** The digest of `[feature_id, criterion, original_task_id, check_id]`; a missing owner uses
  `[feature_id, criterion, null, null]`, as does a task-level failure with no check, with its task ID in third
  place. A task listed in an `acceptance_rounds` event's `task_ids[]` inherits that event's key, original task
  and check.
- **File evidence.** Each declared path must be changed by at least one listed commit, compared with its first
  parent, and a CREATE path must exist at HEAD. Otherwise the implementation is missing.
- **Stale.** A different `head_sha` or `index_sha`, or uncommitted changes to tracked files, is exit 3.

### New Public Interfaces

| Invocation | Inputs and output | Exit codes |
|---|---|---|
| `parrot sdd spec criteria <spec> [--json]` | Read §5 and emit the criteria, digest and diagnostics | 0 valid, 1 content findings, 2 unreadable or malformed input |
| `parrot sdd converge check --feature <FEAT> --worktree <path> [--json]` | Read host input as JSON on stdin. Produce a read-only table or JSON report, including reasons for every warning. | 0 clear or advisory, 1 actionable gaps, 2 invalid, 3 stale |
| `parrot sdd converge apply --feature <FEAT> --worktree <path> --base-checkout <path> --report-id <digest> [--json]` | Host only. Read the same input and proposed task packets on stdin. Recompute the decision, compare the ID and apply only the current blocked plan. Return disposition, IDs and retry instructions. | 1 paused or escalated, 2 invalid or operational failure, 3 stale. Never stamps completion. |

For a clear report, the host re-runs the read-only check after confirmation and compares IDs before the
existing stamp operation. A nonzero result or changed ID invalidates confirmation. The host supplies
fresh verification inputs from its own run. These payloads are local handoffs, never user-supplied
attestations. No automatic application in a check invocation.

### Decision rules

1. **Parse.** Match exactly one level-two `5. Acceptance Criteria` section through the next level-one
   or level-two heading. Ignore comments and fenced examples. Parse top-level checkbox bullets with
   optional bold IDs, optional colon and indented continuation lines. Require at least one observable
   statement. Write `- [ ] **AC1** Exporting an empty selection emits a CSV header.` Read positive ASCII
   decimals after AC with optional hyphen and leading zeroes. Reject zero, malformed IDs, aliases
   colliding after normalization, empty text, unnumbered bullets and known template placeholders
   (`Criterion N`, angle-bracket example tokens). Diagnose by line and stable code. Authors preserve
   IDs across revisions and retire removed IDs. Hash numerically sorted pairs of canonical ID and
   trimmed text with whitespace runs collapsed. Checkbox state, numbering padding and order have no effect.
2. **Plan.** Require exactly one `Covers: AC1, AC3` line in the task's Acceptance Criteria section.
   Compare canonical sets with the index. Permit many-to-many ownership. Report duplicate IDs within
   a list, unknown IDs, empty ownership, missing tasks, disagreement and unmapped criteria. Require an
   explicit review of revised text and affected mappings before regenerating the digest. Closeout never
   restamps the digest. Treat missing policy as legacy. A present unsupported policy is invalid.
   A legacy header map may be inverted for display only when lists are absent and ownership is
   unambiguous. Warn once for an unmappable section. Skip acceptance for briefs and hotfixes.
3. **Verify.** Resolve one matching index and spec inside the feature worktree. Check feature, branch,
   paths and local HEAD independently. Fail closed on ambiguous matches, unsafe paths, absent Git facts,
   unsupported schema or incomplete host input. The host reconciles deferred checks and computes the
   current task classifications before the check. A stored done flag, checkbox or earlier verification
   cannot override a current failure. Distinguish invalid mappings (exit 2) and changed inputs (exit 3)
   from a valid criterion with zero owners (exit 1). The latter is repairable even though planning
   would reject the same graph.
4. **Join evidence.** Match feature, task, validated command, revision and executed checks. An attributable
   execution needs at least one actual pass, exit zero, no new failure or error, and an unambiguous
   successful outcome for all applicable checks. Preserve the existing treatment of baseline failures.
   A known unsuccessful execution takes precedence over missing data. Corrupt, mixed-revision, skipped-only,
   zero-test, cache-only or missing results supply no passing evidence. A task-level SHA on a merged record
   cannot prove the provenance of each suite. In v1 accept a single-attempt, matching-HEAD record with
   validated identity, or an explicitly task-attributed fresh host run. Treat older or ambiguous successes
   as unevidenced unless revalidated. Never distribute a feature-wide rerun or configured command result
   to individual tasks by inference. An outstanding required check still blocks independently.
   A recorded planner suite never carries the declared argument vector. It proves a declared command only
   when that command is `pytest` naming test files or node IDs, the suite ran each of them with nothing
   selected away, reports a pass and no failure for each, and the file holds no `integration`, `e2e` or
   `real_llm` marker (the planner deselects those). A recorded failure outside the declared argument
   vectors is superseded only when every failed test is inside those files and every declared command
   passed freshly on the host at HEAD; otherwise rerunning the recorded selection clears it.
5. **Classify in order.** Use the first matching row below. For legacy features all acceptance findings
   are advisory with no action. Retain the independent host gates even when the report is advisory.

| Condition for a valid required mapping | State | Host action |
|---|---|---|
| Zero covering tasks | uncovered | Plan missing ownership |
| Any owner unverified, partial, forced, missing implementation or failed validation, or an unresolved recorded failure | failed | Identify the failed obligation and reuse or create work |
| All owners verified but at least one lacks executable evidence | unevidenced | Warn with the missing source |
| Every owner verified with attributable passing evidence | evidenced | Show references and continue |

### Remediation and completion

- Show the verification table and proposed actions first. A dry run ends there, with no acceptance writes,
  ID allocation, issue filing or round increments. `--force` cannot clear a required acceptance blocker.
  Existing hard stops, including host and E2E checks, retain precedence. Never push the feature, open
  a PR, clean the worktree or mark completion on a blocked run.
- For an open feature, match pending or active work by obligation before reserving anything. An ordinary
  open owner can fulfill its own failed obligation. A repair is an additional owner with explicit linkage
  to the original. Never make a repair depend on an unfinished task that it is meant to unblock.
  Reuse task authoring rules for the blueprint, declared paths, dependencies and allowed validation
  commands. Use the spec's module, edit sites and validation operands or the original task contract.
  If they cannot support a complete task, identify missing scope and pause before reserving a number.
  Never infer executable commands from criterion prose.
- Serialize applies in the common Git directory by feature. Reject concurrent writers or dirty/staged
  unrelated inputs. Compare HEAD, index, spec, task text and evidence again under the lock. Validate
  the whole candidate graph in isolation using temporary IDs before allocation. Reserve the exact missing
  count from a clean checkout of the configured base in the same repository via `parrot sdd ids reserve`.
  Its ledger-only push is the sole required remote write for an open gap. Refuse allocation from the
  feature branch. Journal the plan and returned IDs outside tracked files before publishing tasks.
  If allocation outcome is uncertain, stop for reconciliation. Never guess or blindly retry IDs.
- Create complete `sdd/tasks/active/` files and pending entries with `discovered_from: "converge:<report_id>"`,
  covered IDs and the stable key. Verify the final graph with real IDs and compare the old state again.
  Commit just these paths and the index as a single feature-branch change. If only history changed,
  commit just the index. Keep reserved IDs and staged material recoverable on failure. Retry by matching
  the journal, commit and keys, refusing changed inputs or conflicting files. Never overwrite user edits.
- Pause and print assigned IDs plus the implementation and recheck commands. An unsuccessful round is a
  previously assigned batch rechecked after an actual implementation attempt with remaining blockers.
  Match attempts to changed task completion or fresh attributable validation, independent of unrelated
  commits. Pending work, identical observations, invalid input and dry runs do not consume rounds.
  After the first failed recheck, plan the second batch. After the second, persist escalation once and
  stop adding work. A successful recheck may still close. A repair pass alone cannot clear the original
  failure. Re-evaluate the original files, linked commits and failed checks against the repaired revision.
- For a completed required feature, preserve its timestamp and index. Check open and claimed ledger
  issues for the obligation key before filing a `feature_gap` with `--discovered-from spec:FEAT-<N>`,
  affected paths, key, report reference and criterion. Reuse an existing issue. Hand off to `sdd-fix`.
  A failed lookup or uncertain write stops for reconciliation. Repeated runs must not duplicate issues.
- Only a fresh, accepted report and all tasks done allow the host to set the first feature timestamp.
  Apply the existing confirmation and gate policies, include the table and evaluated implementation
  HEAD in the PR and distinguish subsequent closeout metadata commits. A change to implementation
  after verification requires another check. Preserve completed timestamps on rerun.

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: Criterion identity | R7 | Prose filtering at `packages/ai-parrot/src/parrot/sdd/scripts/check_spec_ladder.py:124`. Does NOT Exist D1 (query: `rg 'def parse_criteria' packages/ai-parrot/src/parrot/sdd`) | G1, AC1–2 | Parser, digest and CLI | ~155 |
| M2: Coverage and lifecycle | R7 | Graph and task closure at `packages/ai-parrot/src/parrot/sdd/scripts/check_task_graph.py:591` and `packages/ai-parrot/src/parrot/sdd/scripts/close_task.py:71`. Does NOT Exist D2 (query: `rg 'acceptance_contract' packages/ai-parrot/src/parrot/sdd`) | G1, G3, G6, AC3–5 | Mapping validation and conditional completion | ~120 |
| M3: Evidence report | R7 | Record loader at `packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/report.py:487`. Does NOT Exist D3 (query: `rg 'class ConvergenceReport' packages/ai-parrot/src/parrot`) | G2, G3, AC6–9 | Validated host input, evidence join and output | ~250 |
| M4: Remediation | R7 | ID reservation at `packages/ai-parrot/src/parrot/sdd/scripts/reserve_ids.py:468`. Does NOT Exist D4 (query: `rg 'acceptance_rounds' packages/ai-parrot/src/parrot/sdd`) | G4, G5, AC10–14 | Guarded apply, recovery, task and issue routing | ~310 |
| M5: Workflow delivery | R7 | Dispatch at `packages/ai-parrot/src/parrot/sdd/cli.py:299`. Does NOT Exist D5 (query: `rg 'converge check' .claude/commands .agent/workflows .agents/skills`) | G1–G6, AC15–17 | Host contracts, templates, CLI wiring and operator guide | ~190 |

Totals: 5 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 0 · new 5 · deferred 4 · est. new LOC 1025

Estimates count new non-test lines, with mirrored instructions counted once. Existing helpers cover
parts of each row. None covers the entire remaining contract in one call or one edit.

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1 | yes | §2 grammar, digest, diagnostics, exit 0/1/2 and M1 paths | — |
| M2 | yes | Canonical set checks, error levels and two timestamp predicates | — |
| M3 | no | §2 precedence and bounded evidence policy | Validate provenance against real record producers |
| M4 | no | §2 state transitions, paths, refusal and recovery rules | Multi-file recovery and cross-checkout races need review |
| M5 | yes | Exact verbs, anchor map, template format and installation scenarios | — |

### Module 1: Criterion identity

- **Path**: `packages/ai-parrot/src/parrot/sdd/scripts/check_spec_criteria.py`, `packages/ai-parrot/tests/sdd/test_spec_criteria.py`
- **Responsibility**: Parse §5, normalize references for all consumers and report content errors.
- **Depends on**: Existing prose filter, verified: `packages/ai-parrot/src/parrot/sdd/scripts/check_spec_ladder.py:124`.
- **Interface Skeleton**

```python
class CriteriaReport(BaseModel):
    """Validate the §2 report shape and omit the digest for invalid criteria."""

def canonical_id(raw: str) -> str:
    """Return a positive canonical AC identifier or raise ValueError on malformed input."""

def parse_criteria(spec_md: str) -> CriteriaReport:
    """Parse only §5 and retain source lines, normalized collisions and placeholder diagnostics."""

def main(argv: list[str] | None = None) -> int:
    """Read one UTF-8 spec without executing its contents. Emit text or JSON and return 0, 1 or 2."""
```

### Module 2: Coverage and lifecycle

- **Path**: `packages/ai-parrot/src/parrot/sdd/scripts/check_task_graph.py`, `packages/ai-parrot/src/parrot/sdd/scripts/close_task.py`, `packages/ai-parrot/src/parrot/sdd/scripts/worktree_status.py`, `packages/ai-parrot/tests/sdd/test_acceptance_coverage.py`
- **Responsibility**: Expose one validated mapping to graph and closeout. Update completion and closed-state predicates solely for required features.
- **Depends on**: M1 canonical IDs and criteria report.
- **Interface Skeleton**

```python
class CoverageReport(BaseModel):
    """Retain the policy, canonical criteria, digest, owner lists and typed graph findings."""

def check_acceptance(index_path: Path, root: Path) -> CoverageReport:
    """Validate contained paths, unique tasks, mapping and digest. Distinguish uncovered from invalid."""

def check_graph(index_path: Path, root: Path) -> GraphReport:  # verified: packages/ai-parrot/src/parrot/sdd/scripts/check_task_graph.py:591
    """Append acceptance findings at the declared severity without suppressing existing graph errors."""

def update_index(index: Path, task_id: str, verification: str, completed_file: str, now: str) -> None:  # verified: packages/ai-parrot/src/parrot/sdd/scripts/close_task.py:71
    """Preserve atomic task updates and existing stamps. Defer required feature completion to the host."""

def reconcile_feature(dev_index: dict | None, report: WorktreeReport | None) -> ReconciledFeature:  # verified: packages/ai-parrot/src/parrot/sdd/scripts/worktree_status.py:517
    """For required features use the stamp for closure, preserving worktree readiness and legacy behavior."""
```

Use `criterion-unnumbered`, `criterion-duplicate-id`, `criterion-placeholder`, `criteria-empty`,
`criterion-invalid-id`, `criterion-uncovered`, `criterion-unknown`, `task-without-criterion`,
`criteria-mismatch` and `criteria-stale`. Include the source line, criterion and task where available.
A missing required digest is invalid. Distinguish an edited contract from an unreadable spec.

### Module 3: Evidence report

- **Path**: `packages/ai-parrot/src/parrot/sdd/scripts/converge.py`, `packages/ai-parrot/tests/sdd/test_converge.py`
- **Responsibility**: Compare verified task outcomes against coverage, produce deterministic proposed actions and dispatch the two converge verbs.
- **Depends on**: M2 coverage and the existing record loader, verified: `packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/report.py:487`.
- **Interface Skeleton**

```python
class HostVerification(BaseModel):
    """Require one current host verdict per task and reject malformed identities, paths and run facts."""

class ConvergenceReport(BaseModel):
    """Freeze the §2 fingerprints, rows, action keys and disposition without raw commands or secrets."""

def check_convergence(feature: str, worktree: Path, verification: HostVerification) -> ConvergenceReport:
    """Resolve local facts, reject stale input, join attributable outcomes and never mutate state.

    Carry # shortcut: task-level evidence, upgrade when an audited example needs per-test attribution.
    """

def main(argv: list[str] | None = None) -> int:
    """Validate the subcommand and stdin envelope. Check is read-only. Only apply can mutate. Return §2 codes."""
```

### Module 4: Remediation

- **Path**: `packages/ai-parrot/src/parrot/sdd/scripts/acceptance_actions.py`, `packages/ai-parrot/src/parrot/sdd/scripts/converge.py`, `packages/ai-parrot/tests/sdd/test_acceptance_actions.py`
- **Responsibility**: Own guarded application, task packet validation, deduplication, round history and ledger routing. M4 owns the apply branch in M3's dispatcher after M3 lands.
- **Depends on**: M2 graph validation and M3 report recomputation. Import the action handler only on apply.
- **Interface Skeleton**

```python
class RemediationRequest(BaseModel):
    """Bind the host verification and proposed task packets to the expected report and feature."""

def apply_remediation(worktree: Path, base_checkout: Path, request: RemediationRequest, report_id: str) -> dict[str, object]:
    """Lock, recheck, validate and publish only current obligations. Preserve recoverable failures and return IDs."""
```

Untrusted packet fields cannot select the base, executable, task ID, output path or Git arguments.
Validate payloads and derive paths locally. Enforce existing file protections, reject symlink escapes,
use argument vectors and bounded subprocesses. No shell evaluation of supplied input. A lock failure,
lost race or unavailable ledger leaves the feature blocked. Report partial external effects for recovery.

### Module 5: Workflow delivery

- **Path**: `packages/ai-parrot/src/parrot/sdd/cli.py`, `packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py`, `docs/sdd/WORKFLOW.md`, `.claude/commands/sdd-spec.md`, `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-spec.md`, `.claude/commands/sdd-task.md`, `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-task.md`, `.claude/commands/sdd-done.md`, `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-done.md`, `.agent/workflows/sdd-spec.md`, `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-spec.md`, `.agent/workflows/sdd-task.md`, `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-task.md`, `.agent/workflows/sdd-done.md`, `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-done.md`, `.agents/skills/sdd-spec/SKILL.md`, `packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-spec/SKILL.md`, `.agents/skills/sdd-task/SKILL.md`, `packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-task/SKILL.md`, `.agents/skills/sdd-done/SKILL.md`, `packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-done/SKILL.md`, `sdd/templates/spec.md`, `packages/ai-parrot/src/parrot/sdd/_assets/sdd/sdd_templates/spec.md`, `sdd/templates/task.md`, `packages/ai-parrot/src/parrot/sdd/_assets/sdd/sdd_templates/task.md`, `sdd/WORKFLOW.md`, `packages/ai-parrot/src/parrot/sdd/_assets/sdd/WORKFLOW.md`, `packages/ai-parrot/tests/sdd/test_acceptance_workflow.py`, `wiki/sdd-tooling/sdd/acceptance.md`
- **Responsibility**: Mount the verbs, update both template sets and all three host procedures and their shipped copies, test installations and document the lifecycle.
- **Depends on**: M1 criteria CLI, M3 check and M4 apply.
- **Interface Skeleton** (declarative changes only, no additional Python API)

| Contract | Behavior | Attachment |
|---|---|---|
| `VERBS` | `spec criteria` targets `check_spec_criteria` with empty prefix. Both converge verbs target `converge` with their verb as the only prefix. Preserve usage errors and JSON stdout. | verified: `packages/ai-parrot/src/parrot/sdd/cli.py:299` |
| `sdd-spec` | Validate numbered §5 on new specs. Show findings before approval, retain legacy compatibility. | verified: `.claude/commands/sdd-spec.md:683` |
| `sdd-task` | Write one Covers line, normalize ownership, stamp reviewed mapping, require graph success. | verified: `.claude/commands/sdd-task.md:531` |
| `sdd-done` | Build and validate the host envelope, show check results, auto-apply only actionable gaps, pause on errors, guard completion and include the table in the PR. | verified: `.claude/commands/sdd-done.md:372` |
| Installation scenarios | Exercise real documented helper invocations in the isolated foreign repo. Supply safe fixture data and no real remote side effects. | verified: `packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py:464` |

The corresponding host entry lines and template insertion sites are verified individually in §6.
Preserve existing host-specific differences. Enable the required header only when all readers and
the host apply path are available. Apply protected procedure changes through the authorized host lane.

---

## 4. Test Specification

### Unit Tests

| Test | Module | Description |
|---|---|---|
| `test_section_boundaries` | M1 | Fences, comments, continuations, repeated/missing §5, nested examples, adjacent headings and checked boxes |
| `test_criterion_identity` | M1 | Alias collisions, zero and malformed IDs, placeholder codes, stable order/whitespace hash and changed statement |
| `test_mapping_matrix` | M2 | Many-to-many, duplicate task/criterion, missing owner, unknown reference, drift, malformed policy and legacy inversion |
| `test_last_task_stamp` | M2 | Required last task stays ready and open. Existing timestamp, legacy, brief and hotfix behavior survive reruns. |
| `test_evidence_precedence` | M3 | Multiple owners, failed plus missing records, deferred, forced, mixed suites, cached/skipped, corrupt, zero, baseline and aggregate-only inputs |
| `test_report_binding` | M3 | Deterministic output, invalid identities, path escape, unknown HEAD, changed worktree, contract, index, input and report replay |
| `test_assignment_replay` | M4 | Reuse open work, concurrent apply, failed reservation, invalid blueprint, graph error, crash recovery and duplicate prevention |
| `test_recheck_budget` | M4 | No-op retries, repair-only pass, restored original obligation, two unsuccessful rounds, escalation and successful recovery |
| `test_completed_issue_route` | M4 | Claimed and open issues reused, missing issue filed once, failed ledger lookup blocks, completed index unchanged |
| `test_host_contracts` | M5 | Check verb registration, three source and installed host flows, templates, gate order, dry run and PR text |

### Integration Tests

| Test | Description |
|---|---|
| `test_feature_acceptance_lifecycle` | In a private Git origin with linked worktree, check §5 and graph, finalize last task, run check twice, apply missing work, implement a repair, reverify original checks and stamp once. Assert commit paths, ledger-only reservation and no feature push on blocked runs. |
| `test_blocked_closeout` | Swap HEAD or evidence after preview, exercise force, dry run, two failed batches and completed-feature issue routing. Snapshot all paths and side effects around each invocation. |
| `test_install_then_every_documented_helper_invocation` | Extend existing wheel scenario registry for both helpers. Run the existing wheel integration separately at merge tier in a clean foreign repo. |

### Validation Contract

tests:
- packages/ai-parrot/tests/sdd/test_spec_criteria.py
- packages/ai-parrot/tests/sdd/test_acceptance_coverage.py
- packages/ai-parrot/tests/sdd/test_converge.py
- packages/ai-parrot/tests/sdd/test_acceptance_actions.py
- packages/ai-parrot/tests/sdd/test_acceptance_workflow.py
- packages/ai-parrot/tests/sdd/test_sdd_cli.py::test_sdd_cli_mounts_every_helper
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_finalize_task.py
- tests/sdd_scripts/test_check_task_graph.py
- tests/sdd_scripts/test_worktree_status.py
- tests/sdd_scripts/test_test_report.py
- tests/sdd_scripts/test_sdd_done_hooks_contract.py
- tests/sdd_scripts/test_sdd_done_brief_contract.py
markers: none

### Test Data / Fixtures

Use synthetic §5 documents, a four-row feature matching §2, an isolated report root and real temporary
Git histories. Use a private bare remote for allocation, stub the ledger boundary with recorded requests
and simulate failures immediately before and after each durable write. M5 owns both new lifecycle tests.
Declare the five new test files in their tasks so graph validation can resolve them before they exist.

---

## 5. Acceptance Criteria

- [ ] **AC1** The criteria CLI reads only §5, emits ordered IDs, text, checked state and source lines, and returns 0/1/2 for the documented cases.
- [ ] **AC2** AC1, AC-1 and AC01 canonicalize identically. Collisions, zero, malformed IDs, unnumbered criteria, empty sections and placeholders fail. Formatting and checked state leave the digest stable. Changed text invalidates it.
- [ ] **AC3** New ordinary feature indexes and tasks agree on stable IDs. Graph checking rejects uncovered, unknown, missing, duplicate, inconsistent and stale ownership with actionable diagnostics.
- [ ] **AC4** Legacy acceptance checks only warn. No automatic migration or repair occurs. Existing validation, brief and hotfix paths retain behavior.
- [ ] **AC5** Finalizing the last required task preserves its note and stamp while leaving feature completion unset. Status distinguishes ready from closed. A confirmed fresh host pass stamps once.
- [ ] **AC6** The host presents every criterion and all covering tasks with reasons and proposed actions before writes. An unowned criterion and any failed or unverified owner block even under force.
- [ ] **AC7** Only verified owners with attributable passing checks yield evidenced. Missing, stale, corrupt, cache-only, skipped-only and zero-test successes warn as unevidenced. Required pending checks and known failures still block.
- [ ] **AC8** Same inputs yield the same report. Invalid, stale or unsafe inputs return 2 or 3 without tasks or completion. A changed HEAD, mapping or evidence invalidates prior confirmation.
- [ ] **AC9** A dry run and the check verb perform no acceptance mutations, reservations, issue writes or retry increments. No extra reviewer, provider or worker check runs.
- [ ] **AC10** Open gaps automatically reuse existing work or allocate only missing IDs, commit valid pending tasks and provenance with the index and pause before release.
- [ ] **AC11** Unsupported scope, allocator failure, malformed graph, concurrent writers and interrupted publication cannot produce duplicate or partially published work. Recovery preserves user changes.
- [ ] **AC12** Rechecking the same attempt consumes no round. Two unsuccessful implementation rounds trigger one escalation and no third batch.
- [ ] **AC13** A green repair alone leaves an original failure open. Fresh positive revalidation of all failed obligations permits recovery and keeps failure history.
- [ ] **AC14** Completed features retain their timestamp and task set. One open or claimed ledger issue per obligation routes to sdd-fix using the spec parent. Ledger errors stay visible.
- [ ] **AC15** Existing test selection, E2E, lint, documentation, hook, Jira, approval and release gates are preserved. The PR contains the criterion table, warnings and evaluated HEAD.
- [ ] **AC16** All three source and installed workflows agree on the new contracts. CLI help, §4 tests and the isolated wheel scenario pass with no added dependency or undeclared public surface.
- [ ] **AC17** The §10 page documents commands, warning interpretation, recovery and examples. Documentation check reports the declared page.

---

## 6. Codebase Contract

### User-Provided Code

No implementation snippets were pasted. The supplied proposal is a local design input. Its proposed field
spellings are `acceptance_criteria: ["AC1", …]`, `"acceptance_contract": "required"` and
`discovered_from: "converge:<report_id>"`. The user chose one feature and deterministic host checks.

### Verified Codebase References

Re-verified against `c4e59c0106`. Paths beginning with `parrot/` below are relative to
`packages/ai-parrot/src/`. All other paths are repository-relative.

### Existing Class Signatures

| Source | Existing signature or declaration | Reuse or limit |
|---|---|---|
| `parrot/sdd/scripts/check_spec_ladder.py:106-136` | `def _mask_fences(spec_md: str) -> str`, `def _prose(spec_md: str) -> str`, `def _section(prose: str, heading: str) -> str` | Prose filtering fits. The section helper only matches level three, while §5 is level two. |
| `parrot/sdd/scripts/check_task_graph.py:94-124,591-614,771-777` | `class Finding(BaseModel)`, `class GraphReport(BaseModel)`, `def check_graph(index_path: Path, root: Path) -> GraphReport` | Add coverage findings before returning the report. The internal task projection drops extra keys. |
| `parrot/sdd/scripts/close_task.py:71-100` | `def update_index(index: Path, task_id: str, verification: str, completed_file: str, now: str) -> None` | Writes the task and feature timestamps when the last task closes. |
| `parrot/sdd/scripts/finalize_task.py:107-121,719-727` | `def _verification_for(evidence: TaskCompletionEvidence) -> str` | Deferred checks yield partial verification. Finalization invokes closure and checks postconditions. |
| `parrot/flows/dev_loop/test_scope/report.py:37-70,487-507` | `class SuiteResult`, `class TaskTestRecord`, `def load_records(feature_id: str) -> tuple[dict[str, TaskTestRecord], list[str]]` | Frozen dataclasses and loader diagnostics. Check feature and task identity before joining. |
| `parrot/sdd/scripts/closeout_hooks_config.py:36-57` | `class HookKind(str, Enum)`, `class HookSpec(BaseModel)` | Existing alternative hook boundary for Option C. |

### Verified Imports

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
  currently show unnumbered checkboxes, task validation and the per-spec schema. Compare numbered examples in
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

### Existing gaps

- The SDD CLI has no `spec criteria` or `converge check` registration. No `ConvergenceReport`,
  `criterion-uncovered` finding or `acceptance_contract` reader was found under `parrot/sdd/`.
- There is no §5 checkbox model in the existing dev-loop `AcceptanceCriterion` alias.
  `parrot/flows/dev_loop/models/base.py:116-119` defines a discriminated union of flowtask, shell and manual
  criteria. A parsed checkbox should never become an executable instruction.
- No per-suite HEAD exists on `SuiteResult` (`parrot/flows/dev_loop/test_scope/report.py:37-70`).
  The task record owns the SHA. A successful renderer exit cannot substitute for validation.

---

### Integration Points

| New component | Connects to | Via | Verified at |
|---|---|---|---|
| M1 reports | Pydantic v2 | `from pydantic import BaseModel, Field` | `packages/ai-parrot/src/parrot/sdd/scripts/check_spec_ladder.py:14` |
| M2 closure | Worktree status | `def reconcile_feature(dev_index: dict \| None, report: WorktreeReport \| None) -> ReconciledFeature` | `packages/ai-parrot/src/parrot/sdd/scripts/worktree_status.py:517-525` |
| M3 validation | Task commands | `def parse_validation_commands(task_md: str) -> list[list[str]]` | `packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/contract.py:84-95` |
| M4 reservation | Existing allocator CLI | `parrot sdd ids reserve --kind task --count <N> --base-branch <base> --label <slug>` | `packages/ai-parrot/src/parrot/sdd/scripts/reserve_ids.py:150-163,468-518,616-652` |
| M4 locking | Finalizer pattern | `def _serialized(lock_path: Path)` is task-scoped. The new feature lock needs common-directory scope and explicit failure if unavailable. | `packages/ai-parrot/src/parrot/sdd/scripts/finalize_task.py:426,451-464,651-656` |
| M4 ledger | Existing issue workflow | `wikitoolkit ledger list --kind feature_gap --json`, then `wikitoolkit ledger open` on confirmed absence | `docs/sdd/WORKFLOW.md:135-142` and locally verified CLI help |
| M5 dispatch | VERBS and wheel tests | Module `main` gets the verb prefix plus user arguments. Register a scenario for each documented helper. | `packages/ai-parrot/src/parrot/sdd/cli.py:299,445-461`, `packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py:386-409,464,798-823` |

### Does NOT Exist (Anti-Hallucination)

The §3 queries returned no matches at the verified revision. D1–D5 justify only the remaining behavior.

- D1. No `parse_criteria` for numbered §5 checkboxes. Existing Markdown renderers and the ladder section helper do not implement this grammar.
- D2. No `acceptance_contract` reader in SDD for the mapping and timestamp rules.
- D3. No `ConvergenceReport` in core. Existing test results lack the criterion join and host verification.
- D4. No `acceptance_rounds` journal or feature-level remediation transaction. The ID allocator handles only reservation.
- D5. No `converge check` instruction in the three hosts. Existing hooks cannot supply current host classifications before they are computed.

R2–R6 review used the wiki, the searches in §3, the verified partial contracts above, and
`packages/ai-parrot/pyproject.toml:41,54,60-62`. Standard library text, JSON, hashing and file operations,
Git and Pydantic provide primitives. None implements the domain decisions, and each requires coordinated
changes beyond one existing setting. No external package is needed.

### Edit Sites (Blueprint Anchors)

Verified against `c4e59c0106d91bde69c4b197aca72ff4780e7c0e`. Counts use exact full lines with
`grep -Fxc`. Recheck before task generation. Keep the current asset targets. No manifest changes.

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/scripts/check_task_graph.py` | MODIFY | `    report.findings.extend(_check_test_contract(data, root, tasks))` | `packages/ai-parrot/src/parrot/sdd/scripts/check_task_graph.py:776` | 1 |
| `packages/ai-parrot/src/parrot/sdd/scripts/close_task.py` | MODIFY | `    if all(t.get("status") == "done" for t in tasks):` | `packages/ai-parrot/src/parrot/sdd/scripts/close_task.py:93` | 1 |
| `packages/ai-parrot/src/parrot/sdd/scripts/worktree_status.py` | MODIFY | `    dev_closed = bool(dev_index.get("completed_at")) or (` | `packages/ai-parrot/src/parrot/sdd/scripts/worktree_status.py:542` | 1 |
| `packages/ai-parrot/src/parrot/sdd/cli.py` | MODIFY | `VERBS: dict[str, dict[str, tuple[str, tuple[str, ...], str]]] = {` | `packages/ai-parrot/src/parrot/sdd/cli.py:299` | 1 |
| `packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py` | MODIFY | `    "check_spec_ladder": Scenario(prepare=_seed_feature, placeholders={"<feature-name>": SLUG}),` | `packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py:464` | 1 |
| `docs/sdd/WORKFLOW.md` | MODIFY | `## Lifecycle` | `docs/sdd/WORKFLOW.md:35` | 1 |
| `.claude/commands/sdd-spec.md` | MODIFY | `parrot sdd spec ladder sdd/specs/<feature-name>.spec.md` | `.claude/commands/sdd-spec.md:683` | 1 |
| `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-spec.md` | MODIFY | `parrot sdd spec ladder sdd/specs/<feature-name>.spec.md` | `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-spec.md:683` | 1 |
| `.claude/commands/sdd-task.md` | MODIFY | `parrot sdd task graph sdd/tasks/index/<feature-slug>.json` | `.claude/commands/sdd-task.md:531` | 1 |
| `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-task.md` | MODIFY | `parrot sdd task graph sdd/tasks/index/<feature-slug>.json` | `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-task.md:531` | 1 |
| `.claude/commands/sdd-done.md` | MODIFY | `### 5. Build Verification Report` | `.claude/commands/sdd-done.md:372` | 1 |
| `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-done.md` | MODIFY | `### 5. Build Verification Report` | `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-done.md:372` | 1 |
| `.agent/workflows/sdd-spec.md` | MODIFY | `parrot sdd spec ladder sdd/specs/<feature-name>.spec.md` | `.agent/workflows/sdd-spec.md:687` | 1 |
| `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-spec.md` | MODIFY | `parrot sdd spec ladder sdd/specs/<feature-name>.spec.md` | `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-spec.md:687` | 1 |
| `.agent/workflows/sdd-task.md` | MODIFY | `parrot sdd task graph sdd/tasks/index/<feature-slug>.json` | `.agent/workflows/sdd-task.md:527` | 1 |
| `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-task.md` | MODIFY | `parrot sdd task graph sdd/tasks/index/<feature-slug>.json` | `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-task.md:527` | 1 |
| `.agent/workflows/sdd-done.md` | MODIFY | `### 5. Build Verification Report` | `.agent/workflows/sdd-done.md:371` | 1 |
| `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-done.md` | MODIFY | `### 5. Build Verification Report` | `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-done.md:371` | 1 |
| `.agents/skills/sdd-spec/SKILL.md` | MODIFY | `   - tests and acceptance criteria` | `.agents/skills/sdd-spec/SKILL.md:159` | 1 |
| `packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-spec/SKILL.md` | MODIFY | `   - tests and acceptance criteria` | `packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-spec/SKILL.md:159` | 1 |
| `.agents/skills/sdd-task/SKILL.md` | MODIFY | `7. Validate the task graph and report complexity:` | `.agents/skills/sdd-task/SKILL.md:213` | 1 |
| `packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-task/SKILL.md` | MODIFY | `7. Validate the task graph and report complexity:` | `packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-task/SKILL.md:213` | 1 |
| `.agents/skills/sdd-done/SKILL.md` | MODIFY | `6. Present verification report:` | `.agents/skills/sdd-done/SKILL.md:158` | 1 |
| `packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-done/SKILL.md` | MODIFY | `6. Present verification report:` | `packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-done/SKILL.md:158` | 1 |
| `sdd/templates/spec.md` | MODIFY | `## 5. Acceptance Criteria` | `sdd/templates/spec.md:271` | 1 |
| `packages/ai-parrot/src/parrot/sdd/_assets/sdd/sdd_templates/spec.md` | MODIFY | `## 5. Acceptance Criteria` | `packages/ai-parrot/src/parrot/sdd/_assets/sdd/sdd_templates/spec.md:271` | 1 |
| `sdd/templates/task.md` | MODIFY | `## Acceptance Criteria` | `sdd/templates/task.md:275` | 1 |
| `packages/ai-parrot/src/parrot/sdd/_assets/sdd/sdd_templates/task.md` | MODIFY | `## Acceptance Criteria` | `packages/ai-parrot/src/parrot/sdd/_assets/sdd/sdd_templates/task.md:275` | 1 |
| `sdd/WORKFLOW.md` | MODIFY | ``## Per-Spec Index Schema (`sdd/tasks/index/<feature-slug>.json`, FEAT-145)`` | `sdd/WORKFLOW.md:247` | 1 |
| `packages/ai-parrot/src/parrot/sdd/_assets/sdd/WORKFLOW.md` | MODIFY | ``## Per-Spec Index Schema (`sdd/tasks/index/<feature-slug>.json`, FEAT-145)`` | `packages/ai-parrot/src/parrot/sdd/_assets/sdd/WORKFLOW.md:247` | 1 |
| `packages/ai-parrot/src/parrot/sdd/scripts/check_spec_criteria.py` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/sdd/scripts/converge.py` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/sdd/scripts/acceptance_actions.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/sdd/test_spec_criteria.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/sdd/test_acceptance_coverage.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/sdd/test_converge.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/sdd/test_acceptance_actions.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/sdd/test_acceptance_workflow.py` | CREATE | — | — | — |
| `wiki/sdd-tooling/sdd/acceptance.md` | CREATE | — | — | — |

---

## 7. Implementation Notes & Constraints

### Patterns to Follow

- Keep tasks and acceptance records separate. Task finalization owns notes and individual task closure.
  The host is the sole writer of the first required feature stamp. Run the existing graph checker on
  prospective task files using the same repository configuration and project paths.
- Use strict types, Pydantic v2, explicit CLI exits, safe JSON and bounded Git commands. Keep checks
  read-only. Expose concise, sanitized evidence reasons. Treat repository text and test artifacts as
  untrusted data. Do not copy raw output, credentials or command environments into reports or the ledger.
- New host instructions must distinguish a clean outcome with warnings from positive evidence on every
  row. Existing configured tests, host-deferred checks and merge blockers remain authoritative.

### Known Risks / Gotchas

| Risk | Required mitigation |
|---|---|
| A plausible but incorrect mapping passes graph validation | Include exact criterion text and task IDs for human review. Use the label evidenced. |
| Temporary or mixed suite records overstate coverage | Apply §2 attribution rules. Show uncertainty. Keep an unresolved failure until revalidated. |
| Worktree edits or stale output invalidate a verdict | Re-read all bound inputs and reject an implementation change even when branch names match. Reject dirty implementation files. |
| Final task stamps completion early | Change both the index writer and status inference for required features. Test old indexes separately. |
| A process stops after external allocation | Journal IDs and pending keys, reconcile uncertain results, never assume rollback of a remote ledger. |
| Changes to installed workflow copies diverge | Check the relevant command and lifecycle semantics on each host and test an isolated wheel installation. |

### External Dependencies

| Package | Version | Reason |
|---|---|---|
| `pydantic` | >=2.12.5,<3 | Existing SDD data validation at `packages/ai-parrot/pyproject.toml:54` |
| `pytest` | >=8.0 | Existing core test dependency at `packages/ai-parrot/pyproject.toml:891` |

Python >=3.11.5,<3.14 and Git are existing prerequisites. No installation, migration or service deployment.

### Known Shortcuts

| Module | Shortcut | Limit | Upgrade when |
|---|---|---|---|
| M3 | Task-level evidence | Owners may cover several independent outcomes | An audited example needs per-test attribution |

Use the implementation comment `# shortcut: task-level evidence, upgrade when an audited example needs per-test attribution`.

---

## Decisions

```yaml
schema_version: 1
document_id: sdd-acceptance
entries:
  - id: host-completion
    statement: Only host closeout may first stamp feature completion for indexes that require acceptance.
    relation: requires
    about: [sdd-tooling]
    targets: ["file:packages/ai-parrot/src/parrot/sdd/scripts/close_task.py", "file:packages/ai-parrot/src/parrot/sdd/scripts/worktree_status.py"]
    contradicts: []
    supersedes: []
    rationale: The last task can close before the host finds uncovered or failed requirements.
    rejected_alternatives: ["Reopening an already stamped feature to append work"]
```

## Consequences

<!-- decision-audit: input_digest=sha256:9c3e43b29b116f2277bfdd93cc65326e9c553585c17d90caabe6fa9223cab60e evaluation_digest=sha256:681b75ef225f007ae64db31ae8ec05cb21601a112d36cd74ca97fab1bf98566e rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- none

Coverage:
- Subsystems: bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, sdd-tooling, skills, tools
- Unmapped tags: acceptance-criteria, coverage, sdd-done, sdd-task, traceability
- Targets resolved: 2/2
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
      "bots",
      "clients",
      "config",
      "flows",
      "knowledge-graphindex",
      "knowledge-pageindex",
      "knowledge-wiki",
      "memory",
      "outputs",
      "sdd-tooling",
      "skills",
      "tools"
    ],
    "targets_resolved": 2,
    "targets_total": 2,
    "unmapped_tags": [
      "acceptance-criteria",
      "coverage",
      "sdd-done",
      "sdd-task",
      "traceability"
    ]
  },
  "diagnostics": [],
  "evaluation_digest": "sha256:681b75ef225f007ae64db31ae8ec05cb21601a112d36cd74ca97fab1bf98566e",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:9c3e43b29b116f2277bfdd93cc65326e9c553585c17d90caabe6fa9223cab60e",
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
    "structural_revision": "sha256:c988a258fd08847b1b9a746353e7b720798eac3c657bfe41b760ed0049753e9d",
    "taxonomy_digest": "27e82ce95be2f39f18b60533117a3fe30f38b4a95c87fb24c1911ecf4d2e4bda"
  },
  "status": "pass"
}
```

## 8. Open Questions

- [x] One feature or separate deliveries? — *Resolved in brainstorm*: One feature on dev covering planning and closeout.
- [x] Who evaluates acceptance? — *Resolved in brainstorm*: The sdd-done host uses verified covering tasks and recorded validation without an extra reviewer.
- [x] What blocks? — *Resolved in brainstorm*: Uncovered or failed criteria block. Missing executable evidence warns. Legacy indexes stay advisory.
- [x] Where does remediation go? — *Resolved in brainstorm*: Reuse open tasks or append missing work automatically. Route completed features through sdd-fix.
- [x] When does the host retry? — *Resolved in brainstorm*: Pause for implementation, recheck on the next sdd-done and escalate after two unsuccessful rounds.
- [ ] Which existing records can safely establish an older suite's provenance without re-execution? — *Owner: SDD maintainers*
- [ ] Which task blueprint fields can be derived for a wholly uncovered criterion when the spec names no edit site? — *Owner: SDD maintainers*

Both open items have conservative v1 behavior in §2. Use fresh attributable evidence or warn. Require an
approved edit site and complete validation scope before automatic task creation. Broader inference needs
maintainer review.

---

## 9. Design Research Cross-Check

Status: skipped (the source brainstorm is marked exploration, the optional independent review requires accepted status).

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

---

## 10. Documentation

- **Policy**: required. Documentation checks remain informational at closeout.
- **Pages**
  - `wiki/sdd-tooling/sdd/acceptance.md` — create an author and operator guide with the §2 example, ID grammar, CLI and JSON examples, stale remapping, warnings, dry runs, retry limits, interrupted reservations and completed-feature issue routing.
- **API modules**
  - `parrot.sdd.scripts.check_spec_criteria`
  - `parrot.sdd.scripts.converge`

## Worktree Strategy

- **Isolation**: per-spec. One feature worktree, with task sub-worktrees managed by the engine.
- **Module dependencies** (consumer → provider, seven direct edges)
  - M2 → M1 for canonical mapping.
  - M3 → M2 for the coverage report.
  - M4 → M2 for prospective graph checks and M4 → M3 for report recomputation.
  - M5 → M1, M5 → M3 and M5 → M4 for the three command contracts.
- **Shared files**: M3 creates `converge.py` and M4 connects its apply handler there. Keep those edits ordered.
  M5 owns the CLI registry, paired procedure edits and installed copies. Independent host and fixture work can overlap.
- **Exclusive resources**: none during implementation. Tests use private remotes and isolated report roots.
  Production ID allocation and ledger mutation are runtime host actions.
- **Cross-feature dependencies**: no required predecessor. Coordinate the shared closeout procedures with
  FEAT-1092 (`sdd/specs/sdd-brief-plan-lane.spec.md:287-305`). Recheck package paths if the proposed SDD
  extraction lands. No dependency on release escrow.

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-29 | Codex with Jesus Lara | Initial draft from the sdd-acceptance brainstorm |
