---
type: feature
base_branch: dev
projects: [ai-parrot]
tags: [sdd-coder, complexity, blast-radius, model-routing, cost]
docs:
  policy: required
  pages: [wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md]
---

# Feature Specification: Complexity routing measures what a task edits

**Feature ID**: FEAT-1040
**Date**: 2026-12-17
**Author**: Jesus Lara
**Status**: approved
**Target version**: next minor

---

## 1. Motivation & Business Requirements

### Problem Statement

The `sdd-coder` engine sends a task to a strong (expensive) seat when `evaluate_complexity` returns `complex` or
`unknown`. Of the 115 tasks assessed from 2026-12-13 to 2026-12-17, 95 (83%) went to a strong seat. Seat filtering is
not the cause: since FEAT-987 no recorded standard attempt ran on a configured strong model. The classifier is.

| Trigger (115 tasks; rows overlap) | Tasks |
|---|---|
| `blast_symbols` ≥ 30 | 60 |
| `downstream_tasks` ≥ 5 | 29 |
| `cyclomatic_max` ≥ 21 | 27 |

1. **`blast_symbols` measures what a task mentions.** The contract must list every symbol the Codebase Contract
   references, and the collector takes the union of all their impacted symbols (depth 2, tests included). In 26 of the
   60 blast-triggered tasks, the only symbols that reach 30 alone are in files the task does not modify. TASK-6525
   edits one wiki page and scores 300.
2. **`downstream_tasks` measures the position in the plan.** It is a hard trigger at 5 transitive descendants. It fired
   for 3 of 38 tasks in features of 1–4 tasks and for 23 of 53 in features of 9 or more. It also penalises splitting work.
3. **The blast signal was hidden until 2026-12-12.** A stdout banner broke the collector's JSON parsing, so blast was
   `unknown` for 242 of 286 tasks between 2026-11-15 and 2026-12-08. Commit `9b19349518` fixed it. FEAT-1017 (cyclomatic
   scope) was designed without that data; today cyclomatic is the only trigger for 6 tasks.

### Goals
- **G1** — `blast_symbols` counts only the symbols declared in files the task modifies.
- **G2** — `downstream_tasks` stays in the evidence but no longer affects the classification.
- **G3** — `/sdd-task` isolates edits to high-impact symbols, and reports the strong share and its causes before any
  coder runs.
- **G4** — A policy change can be replayed against recorded assessments before it is merged.
- **G5** — When one plain seat fails a `standard` task, the next attempt runs on a strong seat, with a visible warning.
  A second plain seat is never tried.

### Non-Goals (explicitly out of scope)
- Changing the cyclomatic metric, any threshold, or `score_threshold`. Revisit with post-change data.
- Changing first-attempt eligibility, `strong_models` or any roster. A `standard` task still starts on a plain seat;
  only FEAT-987's retry rule (its AC7, and AC8 for an escalated attempt) is superseded by G5.
- Removing the same-seat repair (FEAT-709). It is the same seat fixing its own red tests, and runs before escalation.
- Deferred: engine escalation when a *native* plain seat (`haiku`) fails. The engine has no retry ladder for native
  attempts, so the orchestrator takes the task over as today — justified if native plain failures become common.
- Routing `unknown` tasks to standard seats. Failing closed stays.
- Deferred: an explicit `edited_symbols` contract field — justified if symbols that are only referenced, but live in a
  modified file, still cause unnecessary strong routing after this change.
- Deferred: a strong-share field in `CoderPlan` — justified if the `/sdd-task` report proves too early to be accurate.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:0f88d9006a455ab16c2740a2726d0a894487301087d751b62f92d1ac9803cc45 evaluation_digest=sha256:da5983df4b534753388c8f6e10d695cfaedd8498f03da769c181c5f8fed67ed3 rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

**Edited symbols (G1).** A `contract_symbols` entry is *edited* when the path part of `sym:<path>#<qualname>` equals the
path of a `MODIFY` target. This is the same path rule the cyclomatic collector applies through `_declared_qualnames`.
The blast collector queries only edited symbols. The contract schema and existing task files do not change.

| Contract | `blast_symbols` |
|---|---|
| `contract_symbols` is `None` | `unknown` (unchanged) |
| `contract_symbols` is `[]` | `not_applicable` (unchanged) |
| Symbols declared, none edited (docs, new files, new tests) | `not_applicable`, no subprocess, no plane lookup |
| At least one edited symbol | union over the edited symbols; failures stay `unknown` |

The evidence details gain two lists so a decision can be audited: `referenced_symbols` (declared, not queried) and
`undeclared_modify_paths` (Python `MODIFY` files with no declared symbol). An undeclared path does not make the metric
`unknown`: adding an export to an `__init__.py` has no existing symbol to declare, and the cyclomatic collector already
measures such files as a whole. The planning report shows these paths so the author can declare a missed symbol.

**Downstream (G2).** The key leaves the default `bands`, `hard_limits` and `two_point_thresholds`, and the evaluator
iterates over the policy's `bands` instead of a hardcoded list. The collector still runs, so evidence keeps the value.
A missing or `unknown` downstream value no longer makes a task `unknown`. The default policy version becomes `v2`.

**Planning (G3).** `parrot sdd task complexity <index>` runs the same collector and evaluator over the pending tasks of an
index and prints the strong share, the triggers and the high-impact edited symbols. It is advisory. `/sdd-task` runs it
after the graph check and applies a segmentation rule: an edit to a symbol with blast ≥ 30 goes in its own minimal task,
and consumers, tests and docs go in separate tasks. Splitting by size alone is not a goal, because blast belongs to the
symbol: a task split in three that still edits the same symbol three times yields three strong tasks.

**Escalation (G5).** Today a failed `standard` attempt gets one retry, restricted to another plain seat. The retry set
becomes the strong seats. The rule applies when `strong_models` is not empty and attempt 1 ran on a plain seat:

| Plain-seat result | Next step |
|---|---|
| dispatch error, timeout, empty delivery | strong seat |
| red validation | same-seat repair once (unchanged), then strong seat if still red |
| `fidelity_violation` | strong seat (today it ends the task) |
| `merge_conflict`, or any other consolidation result | unchanged: it belongs to the orchestrator |

Admission keeps refusing a `standard` task on a strong seat unless the ladder marks the attempt as escalated, so planning
cannot use this path. The attempt records `escalated_from` (the failed plain seat), the engine logs a warning, and
`sdd-worker` prints `⚠️ ESCALATED <task>: <plain seat> failed (<reason>) → <strong seat>` and lists all escalations with
their count in its final summary. With no strong MCP seat left, the task ends with its original failure, as today.

**Expected effect.** A replay over the same 115 tasks gives:

| Policy | Strong share |
|---|---|
| Current | 83% |
| G1 only | 70% |
| G1 + G2 | 51–57% |

The range exists because artifacts store per-symbol counts, not ids: the low end takes the largest edited symbol, the
high end the sum capped at the recorded union. This does not show that plain seats complete the moved tasks;
G5 limits that risk to one failed plain seat per task.

### Component Diagram
```
task.md ─→ parse_complexity_contract ─→ _collect_wiki_blast (edited symbols only) ─┐
                                        other collectors (unchanged) ─────────────┴→ evaluate_complexity (policy v2)
                                                                                        │
                      coder_plan (unchanged) ←──────────────────────────────────────────┤
                      parrot sdd task complexity → /sdd-task §4b report  ←──────────────┤
                      scripts/replay_complexity_policy.py ←─ recorded assessments ──────┘
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `_collect_wiki_blast` | modifies | loop input becomes the edited symbols |
| `SddCoderEngine` attempt ladder | modifies | a `standard` retry goes to a strong seat |
| `sdd-worker` (`.claude`, `.agents`) | modifies | escalation warning and summary; retry wording |
| `ComplexityPolicy` | modifies defaults | `policy_sha256` changes once, so cached assessments are recomputed |
| `evaluate_complexity` | modifies | metric list comes from the policy |
| `parrot sdd` `VERBS` | extends | new `task complexity` verb |
| `/sdd-task`, `task.md` template | modifies | segmentation rule, report step, symbol wording |

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: Edited-only blast | R6 | `_declared_qualnames` — verified: `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity_collectors.py:1238` | G1, AC1–AC4 | partition and filter in one collector | ~30 |
| M2: Downstream out of the score | R6 | `ComplexityPolicy.bands` — verified: `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity_models.py:130` | G2, AC5–AC6 | default keys removed, one line in the evaluator | ~5 |
| M3: Planning report | R7 | `collect_complexity` — verified: `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity_collectors.py:49`; `evaluate_complexity` — verified: `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity.py:304`. No planning-time entry point: Does NOT Exist `parrot sdd task complexity` (query: `grep -rn "complexity" packages/ai-parrot/src/parrot/sdd --include=*.py`) | G3, AC7–AC8 | one script module, one verb | ~120 |
| M4: Policy replay | R7 | `evaluate_complexity` — verified: `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity.py:304`. Nothing re-evaluates recorded assessments: Does NOT Exist `scripts/replay_complexity_policy.py` (query: `grep -rln "evaluate_complexity" scripts packages/ai-parrot/src`) | G4, AC9 | one repository script | ~90 |
| M5: Segmentation rules and docs | R6 | `/sdd-task` §3 and §4b — verified: `.claude/commands/sdd-task.md:118` | G3, AC10–AC11 | prose | 0 |
| M6: One-failure escalation | R7 | `_select_retry_seat` — verified: `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:4619`; `is_strong_seat` — verified: `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py:257`. Nothing escalates a standard task: Does NOT Exist `escalated_from` (query: `grep -rn "escalat" packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder --include=*.py`) | G5, AC13–AC17 | ladder branch, admission flag, one record field | ~50 |

Totals: 6 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 3 · new 3 · deferred 3 · est. new LOC 295

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1 | yes | state table in §2, details keys, signature below | |
| M2 | yes | keys to remove, version string | |
| M3 | yes | CLI contract below | |
| M4 | yes | bounds defined in §2 | |
| M5 | no | | wording must stay coherent across the command variants |
| M6 | no | | the ladder's outcome and suspension bookkeeping needs judgement |

### Module 1: Edited-only blast
- **Path**: `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity_collectors.py`
- **Responsibility**: query the blast radius of edited symbols only, and record what was left out.
- **Depends on**: nothing new
- **Interface Skeleton**:
  ```python
  # modifies packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity_collectors.py:711
  def _partition_contract_symbols(contract: ComplexityContract) -> Tuple[Tuple[str, ...], Tuple[str, ...], Tuple[str, ...]]:
      """Split declared symbols by whether the task edits their file.

      Returns:
          `(edited, referenced, undeclared_modify_paths)`, each in declaration order. `edited` holds the symbols
          whose path equals a MODIFY target; `undeclared_modify_paths` holds the Python MODIFY targets for which no
          symbol is declared. A malformed entry is never edited. Pure: no I/O.
      """

  async def _collect_wiki_blast(worktree, contract, policy, semaphore):  # signature unchanged, verified: complexity_collectors.py:711
      """Union of impacted symbols over the EDITED symbols.

      `not_applicable` without any subprocess when symbols are declared but none is edited. A failed, stale, truncated
      or rootless query of an edited symbol keeps the metric `unknown` with the observed count as a lower bound.
      Details always carry `referenced_symbols` and `undeclared_modify_paths`.
      """
  ```

### Module 2: Downstream out of the score
- **Path**: `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity_models.py`, `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity.py`
- **Responsibility**: make `downstream_tasks` evidence-only under the default policy.
- **Depends on**: nothing new
- **Interface Skeleton**:
  ```python
  # modifies packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity_models.py:103
  class ComplexityPolicy(BaseModel):
      """`bands` is the single list of scored metrics; a collected metric without a band is evidence only."""
      version: str = "v2"
      # bands, hard_limits, two_point_thresholds: defaults without "downstream_tasks"

  # modifies packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity.py:304
  def evaluate_complexity(evidence: ComplexityEvidence, policy: ComplexityPolicy) -> ComplexityAssessment:
      """Score the metrics named in `policy.bands`. Others never add points, trigger, or yield `unknown`."""
  ```

### Module 3: Planning report
- **Path**: `packages/ai-parrot/src/parrot/sdd/scripts/task_complexity.py`, `packages/ai-parrot/src/parrot/sdd/cli.py`, `packages/ai-parrot/src/parrot/sdd/scripts/agy_permissions.py`
- **Responsibility**: show the strong share of a planned feature and what causes it.
- **Depends on**: M1, M2
- **Interface Skeleton**:
  ```python
  # new packages/ai-parrot/src/parrot/sdd/scripts/task_complexity.py
  async def assess_index(root: Path, index_path: Path) -> Dict[str, Any]:
      """Assess every pending task of a per-spec index with the default policy.

      Returns a JSON-ready dict: `tasks` (id, classification or `unmeasured`, points, reason codes, edited symbols with
      an impact at or above the blast hard limit, undeclared modify paths, error text), `strong`, `measured`,
      `strong_pct`. A task whose contract cannot be evaluated yet (for example a MODIFY target that an earlier task
      creates) is `unmeasured` with its reason and is left out of the percentage; it never aborts the run.
      """

  def main(argv: Optional[List[str]] = None) -> int:
      """`parrot sdd task complexity <index> [--root .] [--max-strong 40] [--json]`.

      Prints one line per task and a summary; warns when `strong_pct` exceeds `--max-strong`. Returns 0 for a report
      with or without the warning, 2 when the index is missing or invalid. Rejects an index or task path outside root.
      """
  ```

### Module 4: Policy replay
- **Path**: `scripts/replay_complexity_policy.py`
- **Responsibility**: compare the recorded classification with the current code's, on recorded evidence.
- **Depends on**: M1 (`_partition_contract_symbols`), M2
- **Interface Skeleton**:
  ```python
  # new scripts/replay_complexity_policy.py
  def load_assessments(root: Path, since: Optional[str]) -> Dict[str, Dict[str, Any]]:
      """Latest recorded assessment per task from `<root>/executions/*/artifacts/*.json`; unreadable files are counted
      and reported, never hidden."""

  def replay(assessment: Dict[str, Any], bound: Literal["low", "high"]) -> str:
      """Classification under the current policy with blast rebuilt from `details.blast_details`: `low` takes the
      largest edited symbol, `high` the sum over edited symbols capped at the recorded union."""

  def main(argv: Optional[List[str]] = None) -> int:
      """Print old/new counts and strong share for both bounds, plus the ids of the tasks that changed class."""
  ```

### Module 5: Segmentation rules and docs
- **Path**: `.claude/commands/sdd-task.md`, `.agent/workflows/sdd-task.md`, `.agents/skills/sdd-task/SKILL.md`,
  `sdd/templates/task.md`, the orchestrator wiki page, regenerated `_assets`
- **Responsibility**: the rule "isolate the high-impact edit", the report step, and the meaning of `contract_symbols`.
- **Depends on**: M3
- **Interface Skeleton** (text contract):
  - §3 gains **Segment by high-impact symbol**: one minimal task per edited symbol with blast ≥ 30; consumers, tests and
    docs are separate tasks that list that symbol only if they modify its file; never split a task only to make it smaller.
  - §4b runs `parrot sdd task complexity`. Above 40% strong, the author revises the split or states the reason in §6's output.
  - `contract_symbols` must include every existing symbol the task edits, at the narrowest qualname (the method, not its class).

### Module 6: One-failure escalation
- **Path**: `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py`, `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py`, `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/views.py`, the `.claude` and `.agents` copies of `sdd-worker`
- **Responsibility**: send a `standard` task to a strong seat after one plain-seat failure, and make it visible.
- **Depends on**: nothing new
- **Interface Skeleton**:
  ```python
  # modifies packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py:439
  class AttemptRecord(BaseModel):
      escalated_from: str = ""
      """Label of the plain seat whose failure sent this standard task to a strong seat; empty otherwise."""

  # modifies packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:2314
  async def _eligible_retry_labels(self, ctx, task, *, execution_id=None) -> Optional[Set[str]]:
      """Strong seat labels for every classification when `strong_models` is set; `None` (unrestricted) for a standard
      task when it is empty; `set()` when the assessment is missing (fail closed)."""

  # modifies packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:3850
  async def _run_attempt(self, ctx, task, seat, *, attempt, job_id, execution_id=None, pool=None, repair_from=None,
                         verdict=None, escalated_from: str = ""):
      """A standard task is refused on a strong seat unless `escalated_from` is set. An escalated attempt is stamped on
      the record and resolves effort as a complex task does."""

  # modifies packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:4733
  async def _run_task_attempts(...) -> TaskResult:  # signature unchanged
      """A plain seat's `fidelity_violation` on a standard task joins the ladder: its outcome is emitted, the model is
      not suspended for it, and the original result is returned if no strong seat is available. Logs one warning per
      escalation. Never tries a second plain seat while `strong_models` is set."""
  ```

---

## 4. Test Specification

### Unit Tests
| Test | Module | Description |
|---|---|---|
| `test_blast_queries_only_edited_symbols` | M1 | one edited and one referenced symbol: one subprocess call; value excludes the referenced one |
| `test_blast_not_applicable_when_no_symbol_is_edited` | M1 | docs-only contract: `not_applicable`, zero subprocess calls, works without a wiki plane |
| `test_blast_failure_of_edited_symbol_is_still_unknown` | M1 | failing edited query keeps `unknown` and the lower bound |
| `test_partition_records_undeclared_modify_paths` | M1 | undeclared Python target is listed; malformed entry is not edited |
| `test_downstream_never_changes_classification` | M2 | value 22, `unknown` and missing all leave a low-score task `standard` |
| `test_custom_policy_can_still_score_downstream` | M2 | a policy that declares the band keeps the old behaviour |
| `test_report_share_and_threshold_warning` | M3 | share, warning above the limit, exit 0 |
| `test_report_unmeasured_task_does_not_abort` | M3 | missing MODIFY target is `unmeasured` and excluded from the share |
| `test_report_rejects_path_outside_root` | M3 | exit 2 |
| `test_replay_bounds` | M4 | low and high bounds on a two-symbol fixture |
| `test_standard_failure_escalates_to_strong_seat` | M6 | attempt 2 runs on a strong seat although another plain seat is free; record and warning present |
| `test_fidelity_violation_escalates_standard_task` | M6 | escalates without suspending; without a strong seat the original result is returned |
| `test_red_after_same_seat_repair_escalates` | M6 | repair first, then strong seat |
| `test_complex_fidelity_violation_stays_terminal` | M6 | strong-tier behaviour is unchanged |
| `test_compact_attempt_keeps_escalated_from` | M6 | field survives the compact view |

### Integration Tests
| Test | Description |
|---|---|
| `test_doc_task_routes_to_plain_seat` | `plan()` gives a docs task that references a high-impact symbol a plain seat |

### Validation Contract

tests:
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_complexity.py
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_complexity_collectors.py
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_complexity_routing.py
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_validation_gate.py
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_compact_views.py
- packages/ai-parrot/tests/sdd/test_task_complexity.py
- tests/sdd_scripts/test_replay_complexity_policy.py
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_models.py
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_execution_pool_integration.py
- packages/ai-parrot/tests/flows/dev_loop/test_worker_prompt_orchestrator.py
- packages/ai-parrot/tests/sdd/test_sdd_cli.py
- packages/ai-parrot/tests/sdd/test_sdd_cli_import_light.py
- packages/ai-parrot/tests/sdd/test_agy_permissions.py
- packages/ai-parrot/tests/sdd/test_agy_worker_prompt.py
- packages/ai-parrot/tests/sdd/test_techwiki_check.py
- tests/sdd_scripts/test_check_asset_sync.py
- tests/sdd_scripts/test_command_twin_parity.py
- tests/sdd_scripts/test_necessity_ladder_contract.py
- tests/sdd/test_codex_sdd_sync.py
markers: none

### Test Data / Fixtures
Reuse the collector tests' subprocess stubs. The replay fixture is one small synthetic artifact; recorded telemetry is
git-ignored and is never committed.

---

## 5. Acceptance Criteria

- [ ] **AC1** — A symbol whose file is not a `MODIFY` target never adds to `blast_symbols` and is never queried.
- [ ] **AC2** — A task with declared symbols and none edited gets `not_applicable` with no subprocess call.
- [ ] **AC3** — `contract_symbols: null` and a failed query of an edited symbol still give `unknown`.
- [ ] **AC4** — Details carry `referenced_symbols` and `undeclared_modify_paths`.
- [ ] **AC5** — Under the default policy, no `downstream_tasks` value or state changes the classification.
- [ ] **AC6** — Evidence still records `downstream_tasks`, and the default policy version is `v2`.
- [ ] **AC7** — `parrot sdd task complexity <index>` prints share, triggers and high-impact edited symbols, with `--json`.
- [ ] **AC8** — The report exits 0 when only the threshold is exceeded, and unmeasurable tasks do not abort it.
- [ ] **AC9** — The replay's output over the recorded tasks since 2026-12-13 is in the PR, with both bounds. The share
      falls at both bounds; a high bound above 60% is explained in the PR.
- [ ] **AC10** — The three `/sdd-task` variants and the task template carry the segmentation rule and the edited-symbol
      wording, and `scripts/sdd/check_asset_sync.py --check` passes.
- [ ] **AC11** — The orchestrator wiki page describes the new signals (`parrot sdd techwiki check`).
- [ ] **AC12** — The Validation Contract passes.
- [ ] **AC13** — After one plain-seat failure from the §2 table, a `standard` task's next attempt runs on a strong seat; no
      second plain seat is tried.
- [ ] **AC14** — `plan()`, `prepare_native` and a non-escalated `_run_attempt` still refuse a strong seat for a `standard` task.
- [ ] **AC15** — An escalated attempt carries `escalated_from` in full and compact views, and logs a warning with the
      task, both seats and the reason.
- [ ] **AC16** — With no strong MCP seat available the original failure is returned; with an empty `strong_models`, retries
      behave as before.
- [ ] **AC17** — Both `sdd-worker` copies that drive the engine (`.claude`, `.agents`) print the warning and list escalations in
      the final summary; the orchestrator
      wiki page describes the rule.
- [ ] No public symbol, file or dependency beyond §3 Interface Skeletons and §6 Edit Sites.

---

## 6. Codebase Contract

### Verified Imports
```python
from parrot.flows.dev_loop.sdd_coder.complexity import ComplexityContractError, evaluate_complexity, parse_complexity_contract  # verified: packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity.py:25,304
from parrot.flows.dev_loop.sdd_coder.complexity_collectors import collect_complexity  # verified: packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity_collectors.py:49
from parrot.flows.dev_loop.sdd_coder.complexity_models import ComplexityContract, ComplexityEvidence, ComplexityPolicy, MetricEvidence  # verified: packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity_models.py:16,65,103
```

### Existing Class Signatures
```python
# packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity_collectors.py
async def collect_complexity(worktree: Path, task_file: Path, index_path: Path, policy: ComplexityPolicy) -> ComplexityEvidence  # line 49; worktree must be absolute, the other paths are relative to it
async def _collect_all_evidence(...)  # line 240; raises ComplexityContractError when a MODIFY target is missing or a CREATE target exists
async def _collect_wiki_blast(worktree, contract, policy, semaphore)  # line 711; returns (metrics, target_hashes, wiki_hashes, versions, details)
def _declared_qualnames(contract_symbols: Optional[Tuple[str, ...]], path: str) -> Tuple[str, ...]  # line 1238
# details["blast_details"] entries: {"symbol", "impacted_count", "file_count", "truncated"}

# packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity_models.py
class ComplexityPolicy(BaseModel):  # extra="forbid"
    version: str; strong_models: Tuple[StrongModelIdentity, ...]
    bands: Dict[str, Tuple[int, int]]; hard_limits: Dict[str, int]; two_point_thresholds: Dict[str, int]
    score_threshold: int  # validators require hard_limits and two_point_thresholds keys to exist in bands

# packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py
async def _eligible_retry_labels(self, ctx, task, *, execution_id=None) -> Optional[Set[str]]  # line 2314
async def _run_attempt(self, ctx, task, seat, *, attempt, job_id, execution_id=None, pool=None, repair_from=None, verdict=None)  # line 3850; returns (record, output, error, manager, branch, path)
async def _select_retry_seat(self, pool, failed_label, tried_seats, *, eligible_labels=None) -> Optional[RosterSeat]  # line 4619; MCP seats only, waits on a busy healthy seat
async def _run_task_attempts(self, ctx, task, seat, *, job_id, execution_id=None, pool=None) -> TaskResult  # line 4733

# packages/ai-parrot/src/parrot/sdd/cli.py
VERBS: dict[str, dict[str, tuple[str, tuple[str, ...], str]]]  # line 299; noun -> verb -> (module, argv prefix, help); module.main(argv) -> int
```

### Integration Points
| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| `_partition_contract_symbols` | `_collect_wiki_blast` | call before the plane lookup | `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity_collectors.py:711` |
| `task_complexity.main` | `VERBS["task"]` | `"complexity"` entry | `packages/ai-parrot/src/parrot/sdd/cli.py:331` |
| `task complexity` verb | agy allowlist | `"task"` frozenset | `packages/ai-parrot/src/parrot/sdd/scripts/agy_permissions.py:1151` |

### Does NOT Exist (Anti-Hallucination)
- ~~`ComplexityContract.edited_symbols`~~ — not a field; the model forbids extras. Edited symbols are derived from paths.
- ~~`parrot sdd task complexity`~~ / ~~`parrot.sdd.scripts.task_complexity`~~ — created by M3.
- ~~`scripts/replay_complexity_policy.py`~~ — created by M4. `scripts/analyze_sdd_coder_usage.py` covers token usage only.
- ~~`AttemptRecord.escalated_from`~~ / ~~any standard → strong escalation~~ — created by M6.
- ~~impacted symbol ids in recorded evidence~~ — only `impacted_count` per symbol is stored.

### Edit Sites (Blueprint Anchors)

Verified against: `149aa76700`

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity_collectors.py` | MODIFY | `            for symbol in contract.contract_symbols:` | `complexity_collectors.py:777` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity_collectors.py` | MODIFY | `async def _collect_wiki_blast(` | `complexity_collectors.py:711` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity.py` | MODIFY | `    metric_names = [` | `complexity.py:322` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity_models.py` | MODIFY | `            "downstream_tasks": (0, 1),` | `complexity_models.py:137` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity_models.py` | MODIFY | `            "downstream_tasks": 5,` — after `"blast_symbols": 30,` (hard_limits) and after `"acceptance_criteria": 8,` (two_point_thresholds) | `complexity_models.py:144,154` | 2 |
| `packages/ai-parrot/src/parrot/sdd/scripts/task_complexity.py` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/sdd/cli.py` | MODIFY | `        "graph": ("check_task_graph", (), "Validate a per-spec index task graph."),` | `cli.py:331` | 1 |
| `packages/ai-parrot/src/parrot/sdd/scripts/agy_permissions.py` | MODIFY | `    "task": frozenset({"close", "finalize", "graph", "state", "review", "heal"}),` | `agy_permissions.py:1151` | 1 |
| `packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py` | MODIFY | `SCENARIOS: dict[str, Scenario] = {` | `test_wheel_only_foreign_repo.py:436` | 1 |
| `scripts/replay_complexity_policy.py` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` | MODIFY | `    async def _eligible_retry_labels(` | `engine.py:2314` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` | MODIFY | `                and assessment.classification == "standard"` | `engine.py:3988` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` | MODIFY | `    async def _run_task_attempts(` | `engine.py:4733` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py` | MODIFY | `    validation_status: str = ""` | `models.py:490` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/views.py` | MODIFY | `        "turns": attempt.get("turns"),` | `views.py:129` | 1 |
| `.claude/agents/sdd-worker.md` | MODIFY | `(FEAT-987) → a` | `sdd-worker.md:468` | 1 |
| `.agents/agents/sdd-worker/agent.md` | MODIFY | `   - `fidelity_violation` → treat as` (line prefix) | `agent.md:449` | 1 |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py` | MODIFY | `    async def test_retry_labels_standard_excludes_strong_seats(` | `test_engine_dispatch.py:973` | 1 |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_validation_gate.py` | MODIFY | `async def test_second_red_joins_retry_ladder_without_suspension(` | `test_engine_validation_gate.py:182` | 1 |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_compact_views.py` | MODIFY | `async def test_compact_keeps_native_retry_reservation(` | `test_compact_views.py:215` | 1 |
| `.claude/commands/sdd-task.md` | MODIFY | `### 4b. Validate the Task Graph` | `sdd-task.md:515` | 1 |
| `.claude/commands/sdd-task.md` | MODIFY | `- **\`contract_symbols\`**: A list of exact symbol IDs referenced by the` | `sdd-task.md:492` | 1 |
| `.agent/workflows/sdd-task.md` | MODIFY | same `contract_symbols` line | `sdd-task.md:488` | 1 |
| `.agents/skills/sdd-task/SKILL.md` | MODIFY | same `contract_symbols` line | `SKILL.md:161` | 1 |
| `sdd/templates/task.md` | MODIFY | `> \`contract_symbols\` MUST list every exact` (line prefix) | `task.md:86` | 1 |
| `wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md` | MODIFY | `### Scoring system` | `sdd-coder-orchestrator.md:298` | 1 |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_complexity.py` | MODIFY | `    def test_evaluate_complex_task_hard_limit_downstream(` | `test_complexity.py:437` | 1 |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_complexity_collectors.py` | MODIFY | `async def test_wiki_blast_reads_nested_symbol_id():` | `test_complexity_collectors.py:586` | 1 |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_complexity_routing.py` | MODIFY | `async def test_hard_limit_triggers_complex_classification(` | `test_complexity_routing.py:402` | 1 |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_models.py` | MODIFY | `        assert policy.bands["downstream_tasks"] == (0, 1)` | `test_models.py:164` | 1 |
| `packages/ai-parrot/tests/sdd/test_task_complexity.py` | CREATE | — | — | — |
| `tests/sdd_scripts/test_replay_complexity_policy.py` | CREATE | — | — | — |

`packages/ai-parrot/src/parrot/sdd/_assets/**` is regenerated with `scripts/sdd/check_asset_sync.py --write`, never edited by hand.

---

## 7. Implementation Notes & Constraints

### Patterns to Follow
- Collectors stay bounded and fail closed. `not_applicable` is only for "nothing edited", never for "could not measure".
- `task_complexity.py` imports `parrot.flows` inside `main`, so `parrot sdd --help` stays light. Output via `click.echo`.

### Known Risks / Gotchas
- **Existing blast tests** may declare symbols in files that are not `MODIFY` targets. Fix their contracts; do not relax the rule.
- **Under-declared edits** lower the measured blast. Mitigation: `undeclared_modify_paths` in the evidence and the report.
- **Planning-time accuracy.** Tasks that modify files created by earlier tasks are unmeasured until those files exist.
- **Less conservative routing.** Some moved tasks will fail on plain seats. Escalation bounds the cost to one plain attempt
  (plus its repair). Track the escalation rate: a high one means the classifier is now too lax.
- **Provider outages escalate too.** A plain seat that is down sends its task to a strong seat. The existing suspension
  stops other tasks from using that model in the same execution.
- **Contention.** Escalated tasks wait for a busy strong seat, like complex retries do today.
- **FEAT-987 tests** that assert a plain-only retry set must be updated to the new rule, not deleted.
- **One-time invalidation.** `policy_sha256` changes; plans cached by a running MCP server are recomputed after a restart.
- **New `parrot sdd` verb.** `test_wheel_only_foreign_repo.py` fails for a documented helper without a `SCENARIOS` entry; M3 adds one.

### External Dependencies
None.

---

## Consequences

<!-- decision-audit: input_digest=sha256:0f88d9006a455ab16c2740a2726d0a894487301087d751b62f92d1ac9803cc45 evaluation_digest=sha256:da5983df4b534753388c8f6e10d695cfaedd8498f03da769c181c5f8fed67ed3 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- `SPEC_BLOCK_MISSING`; path: /home/jesuslara/proyectos/ai-parrot/sdd/specs/sdd-complexity-blast-scope.spec.md; message: no fenced yaml block under '## Decisions'

Coverage:
- Subsystems: bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, skills, tools
- Unmapped tags: blast-radius, complexity, cost, model-routing, sdd-coder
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
      "bots",
      "clients",
      "config",
      "flows",
      "knowledge-graphindex",
      "knowledge-pageindex",
      "knowledge-wiki",
      "memory",
      "outputs",
      "skills",
      "tools"
    ],
    "targets_resolved": 0,
    "targets_total": 0,
    "unmapped_tags": [
      "blast-radius",
      "complexity",
      "cost",
      "model-routing",
      "sdd-coder"
    ]
  },
  "diagnostics": [
    {
      "code": "SPEC_BLOCK_MISSING",
      "decision_id": null,
      "message": "no fenced yaml block under '## Decisions'",
      "path": "/home/jesuslara/proyectos/ai-parrot/sdd/specs/sdd-complexity-blast-scope.spec.md"
    }
  ],
  "evaluation_digest": "sha256:da5983df4b534753388c8f6e10d695cfaedd8498f03da769c181c5f8fed67ed3",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:0f88d9006a455ab16c2740a2726d0a894487301087d751b62f92d1ac9803cc45",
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

- [x] May a `standard` task escalate to a strong seat? — *Resolved by the user*: yes, after ONE plain seat fails, without
      trying others, and with a clear warning (G5, AC13–AC17).
- [x] Should `/sdd-task` warn above 40% strong? — *Resolved by the user*: yes.
- [x] Remove `kimi-k3` to cut cost? — *Resolved by the user*: no; keep it strong-only and reduce unnecessary strong routing.
- [x] Can smaller tasks alone lower the blast? — *Resolved with data*: no; at most 19 of the 60 blast-triggered tasks could
      benefit, so the metric is fixed first and segmentation targets high-impact symbols.

---

## 9. Design Research Cross-Check

Status: skipped (no accepted exploration document)

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

---

## Worktree Strategy
- **Isolation**: one feature worktree; the engine gives each task its own sub-worktree.
- **Module graph**: M3 → M1, M2 (its report reflects both). M4 → M1, M2 (imports `_partition_contract_symbols`). M5 → M3
  (documents its command). M1, M2 and M6 are independent in source.
- **Shared files**: none across modules in source; a routing test that covers M1 and M2 belongs to the M2 task, which then depends on the M1 task.
- **Exclusive resources**: M5 and M6 both regenerate `_assets` and edit the orchestrator wiki page: serialize them.
- **Cross-feature dependencies**: none.

---

## 10. Documentation

- **Policy**: `required`
- **Pages**:
  - `wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md` — update: scoring table, hard triggers, blast scope, report command,
    escalation rule (replaces "a strong seat never receives a standard task")

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-17 | Jesus Lara | Initial draft |
| 0.2 | 2026-12-17 | Jesus Lara | Escalate a standard task to a strong seat after one plain failure (M6); 40% warning confirmed |
| 0.3 | 2026-12-17 | Jesus Lara | Decomposition: Validation Contract lists every task test except the wheel build; `test_models.py` added to Edit Sites |
