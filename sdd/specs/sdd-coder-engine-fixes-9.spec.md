---
type: feature
base_branch: dev
projects: [ai-parrot, dev-loop]
tags: [sdd-coder, fidelity, routing, acceptance, ledger-fix]
docs:
  policy: none
---

# Feature Specification: sdd-coder engine and SDD script fixes (ledger group 9)

**Feature ID**: FEAT-1107
**Date**: 2027-01-01
**Author**: Jesus Lara
**Status**: approved
**Target version**: next patch release
**Discovered-from**: `issue:9b209f70f750`, `issue:db4f2d2be956`, `issue:38564036f855`, `issue:27f554c8665a`, `issue:3c393ee3dd3d`, `issue:5fdd060776ee`, `issue:60fd9709fa73`, `issue:8f060db85cb5`, `issue:9b4ba35bfcb8`, `issue:a5b5f0a10ce9`, `issue:b43c4f59d5f0`, `issue:c4229e32d2e9`, `issue:dc28521aafa3`, `issue:f0276f2615af`, `issue:ff5470cf6f44`, `issue:5e02e31f588c`, `issue:f6508276f902`

---

## 1. Motivation & Business Requirements

### Problem Statement

Seventeen verified ledger issues against the sdd-coder orchestration kernel
(`parrot/flows/dev_loop/sdd_coder/`), the Antigravity dispatchers, the coder feedback ledger and
three SDD scripts are still present on `dev` (verified on 24c1eed180; no commit on `origin/dev`
cites any of them). They fall into five groups:

1. **`<NNN>` placeholder** (`issue:9b209f70f750`, `issue:ff5470cf6f44`): a `<NNN>` CREATE
   declaration matches by name only, so it also authorizes modifying, deleting or overwriting a
   migration that already exists; the matcher and the ignored-file discovery exist in two copies
   that disagree on invalid placeholders.
2. **Routing and attempts** (`issue:db4f2d2be956`, `issue:38564036f855`, `issue:60fd9709fa73`,
   `issue:8f060db85cb5`): codex seats are planned for tasks that write `.agents/` or `.codex/`,
   which their sandbox keeps read-only; a second native preparation after an empty delivery
   collides with the kept branch; a restart-adopted native hold is captured or released without
   knowing whether the native agent stopped.
3. **Utility seat** (`issue:27f554c8665a`, `issue:3c393ee3dd3d`, `issue:5fdd060776ee`,
   `issue:dc28521aafa3`, `issue:f6508276f902`): a cancelled admission leaks the seat, a ledger read
   failure surfaces as `internal_error`, the candidate duplicate check is process-local, spend
   reservations live only in a ledger worker sandboxes can write, and FEAT-1048 left duplicated
   helpers and an unpruned lock map.
4. **Acceptance scripts** (`issue:9b4ba35bfcb8`, `issue:a5b5f0a10ce9`, `issue:c4229e32d2e9`,
   `issue:f0276f2615af`): `converge` closes an assigned missing-owner obligation too early and
   never counts a record with more than one suite; `close_task` moves the task file before it
   can reject the index; four helpers exist in diverging copies.
5. **Small items** (`issue:5e02e31f588c`, `issue:b43c4f59d5f0`): `agy` tests depend on `PATH`,
   `RemoteEntry.size` accepts negatives, and the seat-weight documentation omits that retries
   apply the zero-weight rule per seat kind.

### Goals
- G1: a `<NNN>` declaration authorizes only a file the delivery **adds** — at the merge gate, in
  `finalize_task`, in the remote Antigravity bridge and in the task graph.
- G2: one placeholder predicate, one partition rule and one ignored-file discovery.
- G3: a task that declares a target under `.agents/` or `.codex/` is never planned or retried on
  a codex seat.
- G4: an empty native attempt does not block the next native preparation in the same execution.
- G5: an uncaptured restart-adopted native hold is captured or released only after the owner
  states that the native agent has stopped.
- G6: utility admission, feedback report, candidate recording and spend reservations fail closed
  and leak nothing.
- G7: `converge`, `close_task`, `check_task_graph` and `worktree_status` agree on strict JSON,
  path containment and which index is a required feature; multi-suite records count.
- G8: the two `agy` test fixtures never resolve `agy` from `PATH`; the seat-weight wording is
  complete.

### Non-Goals (explicitly out of scope)
- `issue:b3dc232a6334` (prefer cheap seats for `cheap_eligible` tasks) is not implemented: it is a
  routing-policy decision that FEAT-1047 made deliberately, and its alternative edits
  `.claude/commands/sdd-task.md`, which no coder seat may change. See §8.
- The stale "candidate-only rollout" sentence of the worker prompt (`issue:f6508276f902`, one of
  its five items) is not edited: every copy lives under `.claude/`, `.agents/` or `.codex/` (and
  their packaged `_assets` twins), which a coder seat cannot write. A host session applies it.
- Granting the codex sandbox write access to `.agents/` or `.codex/`.
- The recovery review callers of `check_fidelity` (`engine.py:5912`, `engine.py:6253`) and
  `inspection.py:301` keep the name-only check: a reviewed handoff is merged through the same
  merge gate, which enforces the new rule.
- Deferred: limit the ignored-file listing of a root-level `<NNN>` declaration to one directory
  level — a measured slow `coder_merge` on a checkout with a large ignored tree.
- Deferred: unload or re-route a task already running on a codex seat — a report that a running
  attempt was dispatched before this fix.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:a5f52414826357ed81c7309ae1f174bbef521b272d421f859a6dea84f88d08c3 evaluation_digest=sha256:00130c3e8ea00e67a2406dbccd6025ba956591aedc96ef074b28f520b9b73f90 rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

Every change is local to the function the issue names. No new dependency, no new MCP tool, one
new stdlib-only module (`parrot/sdd/scripts/acceptance_common.py`) and one new optional tool
argument (`native_stopped` on `coder_recovery_report`).

**Placeholder creation rule.** `check_fidelity` gains a keyword `added`: the set of changed
paths that git reports with status `A`. When it is given, a changed path that is matched by a
`<NNN>` declaration and is not in `added` is reported in the new `placeholder_not_added` list
and in `unexpected`, so every existing caller that reads `unexpected` refuses it. Callers that
do not pass `added` keep today's behaviour. The merge gate (`_consolidate`) and `finalize_task`
pass it; a failed git call yields an empty set, which refuses placeholder matches (fail closed).
The remote bridge refuses an `added` path that only a placeholder authorizes when that path
already exists in the local checkout, before any local write. `check_graph` reports the new
error `modify-path-placeholder` for a MODIFY row that contains `<NNN>`.

**One matcher, one discovery.** `matches_declared_path` delegates to
`_candidate_matches_pattern`; `partition_declared_paths` classifies an invalid placeholder as
exact, as `match_declared_paths` already does; `fidelity.ignored_declared_paths` holds the
discovery once and takes the git runner as a callable. `engine._ignored_declared_paths` and
`recovery._ignored_declared` stay as thin wrappers so their call sites and tests do not move.

**Codex-unwritable targets.** `roster.seats_able_to_write(seats, targets)` drops seats whose
`backend` is `codex` when a target lies under `.agents/` or `.codex/`. `plan()` applies it to
the eligible seats; the retry ladder applies it through one engine helper, `_writable_labels`,
at `_eligible_retry_labels` and at the three strong-rung fallbacks. A task left with no seat is
blocked with the existing routing code and `details.codex_readonly_targets`.

**Native attempts.** `_reserve_native_attempt` asks `_free_attempt` for the attempt number
whenever the call creates a new reservation and is not a repair, so a kept branch or
sub-worktree of an earlier attempt is skipped.

**Adopted holds.** `_recovery_target` refuses an uncaptured restart-adopted hold with
`recovery_review_required` unless the caller passes `native_stopped=True`;
`coder_recovery_report` exposes the flag. `coder_resolve_recovery` never passes it, so it cannot
capture or release such a hold.

**Utility seat.** `_admit_utility_client` releases its reservation on any `BaseException` and
re-raises. `feedback_report` maps `UtilityCallError` and `OSError` to
`evidence_persistence_failed`. `record_candidate` re-reads after appending and reports
`observation_conflict` when another writer's different row won. Spend reservations are also
written to `<utility baseline dir>/<feature_id>.reservations.jsonl`, a folder worker sandboxes
cannot write; the engine accepts a paid attempt only when that file's replay accepts it, so
removing ledger events no longer restores the allowance. Unlocked utility action locks are
dropped when an execution ends.

**Acceptance scripts.** `converge` keeps every non-passed history event open. `SuiteResult`
records the `head_sha` of the run that produced it and `converge` attributes a passing suite by
its own `head_sha`; a suite without one keeps the single-attempt rule. `close_task` validates
the index before moving anything. `acceptance_common` holds the strict JSON loader, the path
rule and the required-feature predicate used by `converge`, `check_task_graph`, `close_task` and
`worktree_status`; `_covers_line` uses `check_spec_criteria._mask`.

### Component Diagram
```
task file (<NNN> CREATE) ──► check_graph ── modify-path-placeholder
        │
        ├─► _consolidate ── git diff --diff-filter=A ──► check_fidelity(added=…)
        ├─► finalize_task ── git show --diff-filter=A ─► check_fidelity(added=…)
        └─► antigravity bridge ── refuse_existing_placeholder_targets ──► _write_remote_files

plan() ── eligible_seats ──► seats_able_to_write(targets) ──► assigner
retry  ── _eligible_retry_labels ──► _writable_labels ──► _select_retry_seat

condense_validation ── _reserve_utility_budget ──► reserve_host_exposure ──► ledger reservation
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `fidelity.check_fidelity` | extends | new keyword `added`, new report field |
| `SddCoderEngine._consolidate` | modifies | passes `added`, adds a diagnostic note |
| `finalize_task.finalize_task` | modifies | passes `added` |
| `antigravity_remote` / `GoogleAntigravityDispatcher._run_remote_sync` | extends | pre-write refusal |
| `check_task_graph.check_graph` | extends | new finding code |
| `roster` / `SddCoderEngine.plan` / retry ladder | extends | codex target filter |
| `SddCoderEngine._reserve_native_attempt` | modifies | free attempt number |
| `SddCoderEngine._recovery_target` / `coder_recovery_report` | extends | `native_stopped` |
| `CoderFeedbackStore.record_candidate` | modifies | re-read after append |
| `utility_baseline` / `_reserve_utility_budget` | extends | host-only reservation file |
| `converge`, `close_task`, `check_task_graph`, `worktree_status` | modifies | shared helpers |
| `test_scope.report.SuiteResult` | extends | per-suite `head_sha` |

### Data Models
```python
class FidelityReport(BaseModel):  # fidelity.py — one new field
    placeholder_not_added: List[str] = Field(default_factory=list)

class RemoteEntry(BaseModel):  # antigravity_remote.py — constraint added
    size: int = Field(ge=0)

@dataclass(frozen=True)
class SuiteResult:  # test_scope/report.py — one new trailing field
    head_sha: str = ""

class CoderRecoveryReportArgs(CoderPrepareNativeArgs):  # models.py — one new field
    native_stopped: bool = False
```

### New Public Interfaces
```python
# fidelity.py
async def ignored_declared_paths(
    declared: Sequence[str], list_ignored: Callable[[List[str]], Awaitable[List[str]]]
) -> List[str]: ...
# roster.py
def seats_able_to_write(seats: List[RosterSeat], targets: Sequence[str]) -> List[RosterSeat]: ...
# antigravity_remote.py
def refuse_existing_placeholder_targets(cwd: str, diff: RemoteDiff, *, writable: Sequence[str]) -> None: ...
# utility_baseline.py
def reserve_host_exposure(
    folder: Path, feature_id: str, execution_id: str, action_id: str, exposure_microusd: int, allowance_microusd: int
) -> bool: ...
# acceptance_common.py
def strict_json_loads(raw: str) -> object: ...
def contained_path(root: Path, raw: object) -> Path: ...
def acceptance_policy(data: Mapping[str, object], index_path: Path) -> str: ...
```

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: placeholder added gate | R7 | `match_declared_paths` — verified: `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/fidelity.py:129`; Does NOT Exist: `FidelityReport.placeholder_not_added`; query: `grep -rn "placeholder_not_added" packages/ai-parrot/src` | G1, AC1 | keyword, report field, gate wiring | ~30 |
| M2: finalize placeholder gate | R7 | `_collect_changed_files` — verified: `packages/ai-parrot/src/parrot/sdd/scripts/finalize_task.py:390`; Does NOT Exist: `_collect_added_files`; query: `grep -rn "_collect_added_files" packages/ai-parrot/src` | G1, AC2 | one helper, one argument | ~15 |
| M3: remote placeholder and agy fixtures | R7 | `match_declared_paths` — verified: `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/antigravity_remote.py:250`; Does NOT Exist: `refuse_existing_placeholder_targets`; query: `grep -rn "refuse_existing_placeholder_targets" packages/ai-parrot/src` | G1, G8, AC3, AC5 | one helper, one call, one constraint | ~25 |
| M4: graph MODIFY placeholder | R6 | `has_path_placeholder` — verified: `packages/ai-parrot/src/parrot/sdd/scripts/check_task_graph.py:80` | G1, AC4 | one finding at the existing loop | ~10 |
| M5: one matcher and discovery | R7 | `is_declared_path` — verified: `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/fidelity.py:191`; Does NOT Exist: `fidelity.ignored_declared_paths`; query: `grep -rn "def ignored_declared_paths" packages/ai-parrot/src` | G2, AC6 | one shared function, two wrappers | ~30 |
| M6: codex-unwritable targets | R7 | `eligible_seats` — verified: `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py:483`; Does NOT Exist: `seats_able_to_write`; query: `grep -rn "seats_able_to_write\|CODEX_READONLY" packages/ai-parrot/src` | G3, AC7 | one filter, one engine helper | ~40 |
| M7: utility admission and report | R6 | `ExecutionPool.release` — verified: `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/pool.py:482` | G6, AC8, AC9 | one except clause, one try block | ~12 |
| M8: candidate arbitration and cleanup | R6 | `_read_candidates` — verified: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/coder_feedback.py:617` | G6, AC10, AC11, AC12 | re-read, helper reuse, lock prune | ~20 |
| M9: native attempt number | R6 | `_free_attempt` — verified: `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:3536` | G4, AC13 | one condition | ~6 |
| M10: adopted hold confirmation | R6 | `_capture_adopted` — verified: `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:5705` | G5, AC14 | one argument through three layers | ~20 |
| M11: open missing-owner obligation | R6 | `open_failures` — verified: `packages/ai-parrot/src/parrot/sdd/scripts/converge.py:653` | G7, AC15 | one condition | ~2 |
| M12: per-suite revision | R6 | `append_suite` — verified: `packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/report.py:390` | G7, AC16 | one field, one rule | ~12 |
| M13: validate index before move | R7 | `update_index` — verified: `packages/ai-parrot/src/parrot/sdd/scripts/close_task.py:71`; Does NOT Exist: `close_task.load_index`; query: `grep -n "def load_index\|def validate_index" packages/ai-parrot/src/parrot/sdd/scripts/close_task.py` | G7, AC17 | one extracted function, one early call | ~15 |
| M14: shared acceptance helpers | R7 | `_mask` — verified: `packages/ai-parrot/src/parrot/sdd/scripts/check_spec_criteria.py:94`; Does NOT Exist: `parrot.sdd.scripts.acceptance_common`; query: `ls packages/ai-parrot/src/parrot/sdd/scripts/acceptance_common.py` | G7, AC18 | one stdlib-only module | ~60 |
| M15: seat weight wording | R6 | `ExecutionPool.select_free_seat` — verified: `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/pool.py:624` | G8, AC19 | two sentences | ~4 |
| M16: host reservation file | R7 | `resolve_utility_baseline_dir` — verified: `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/utility_baseline.py:54`; Does NOT Exist: `reserve_host_exposure`; query: `grep -rn "reserve_host_exposure\|reservations.jsonl" packages/ai-parrot/src` | G6, AC20 | one function, one call | ~45 |

Totals: 16 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 8 · new 8 · deferred 2 · est. new LOC 346

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1–M16 | no | — | Each change attaches inside a long existing function; the task blueprints fix the anchors, but no packet carries whole-file content |

### Module 1: placeholder added gate
- **Path**: `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/fidelity.py`, `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py`
- **Responsibility**: `check_fidelity(added=...)`, `FidelityReport.placeholder_not_added`, the merge gate passes the paths git reports as added and names the refused paths in the diagnostic.
- **Depends on**: nothing.
- **Interface Skeleton**:
  ```python
  def check_fidelity(  # verified: fidelity.py:234
      expected: List[str], changed: List[str], *, added: Optional[Collection[str]] = None
  ) -> FidelityReport:
      """... When ``added`` is given, a changed path matched by a ``<NNN>`` declaration must be in it."""

  def _placeholder_note(paths: List[str]) -> str:  # engine.py, next to _protected_note (verified: engine.py:404)
      """Diagnostic naming changed paths a ``<NNN>`` declaration matched although they already existed; "" when none."""
  ```

### Module 2: finalize placeholder gate
- **Path**: `packages/ai-parrot/src/parrot/sdd/scripts/finalize_task.py`
- **Responsibility**: collect the paths added by `implementation_sha` and the fix commits and pass them as `added`.
- **Depends on**: Module 1 (`check_fidelity(added=...)`).
- **Interface Skeleton**:
  ```python
  def _collect_added_files(repo_root: Path, implementation_sha: str, fix_commits: Iterable[str]) -> set[str]:
      """Paths that `implementation_sha` or a fix commit adds (status ``A``, merges against the first parent)."""
  ```

### Module 3: remote placeholder and agy fixtures
- **Path**: `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/antigravity_remote.py`, `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/google_antigravity.py`
- **Responsibility**: refuse a remote addition that only a placeholder authorizes when the file exists locally; `RemoteEntry.size >= 0`; both `agy` fixtures use a fake binary under `tmp_path`.
- **Depends on**: nothing.
- **Interface Skeleton**:
  ```python
  def refuse_existing_placeholder_targets(cwd: str, diff: RemoteDiff, *, writable: Sequence[str]) -> None:
      """Raise ``RemoteFidelityError("undeclared_change", ...)`` for such a path. Reads the filesystem; call off the loop."""
  ```

### Module 4: graph MODIFY placeholder
- **Path**: `packages/ai-parrot/src/parrot/sdd/scripts/check_task_graph.py`
- **Responsibility**: error finding `modify-path-placeholder` for a non-CREATE row whose path contains `<NNN>`.
- **Depends on**: nothing.
- **Interface Skeleton**: no new symbol; the finding is added in the loop at `check_task_graph.py:1115`.

### Module 5: one matcher and discovery
- **Path**: `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/fidelity.py`, `engine.py`, `recovery.py`
- **Responsibility**: single predicate, single partition rule, single discovery function.
- **Depends on**: Module 1 (same files).
- **Interface Skeleton**:
  ```python
  async def ignored_declared_paths(
      declared: Sequence[str], list_ignored: Callable[[List[str]], Awaitable[List[str]]]
  ) -> List[str]:
      """Ignored, untracked files matching ``declared``; ``list_ignored(pathspecs)`` runs the caller's git."""
  ```

### Module 6: codex-unwritable targets
- **Path**: `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py`, `engine.py`
- **Responsibility**: never plan or retry a codex seat for a task with a target under `.agents/` or `.codex/`.
- **Depends on**: Module 5 (same file `engine.py`).
- **Interface Skeleton**:
  ```python
  CODEX_READONLY_PREFIXES: tuple[str, ...] = (".agents/", ".codex/")

  def seats_able_to_write(seats: List[RosterSeat], targets: Sequence[str]) -> List[RosterSeat]:
      """``seats`` without codex seats when a target lies under a ``CODEX_READONLY_PREFIXES`` prefix."""

  class SddCoderEngine:
      def _writable_labels(
          self, labels: Optional[Set[str]], task_id: str, execution_id: Optional[str]
      ) -> Optional[Set[str]]:
          """``labels`` without seats that cannot write the task's bound targets; unchanged when none is removed."""
  ```

### Module 7: utility admission and report
- **Path**: `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py`
- **Responsibility**: release the reservation on cancellation; map ledger failures of `feedback_report`.
- **Depends on**: Module 6 (same file).
- **Interface Skeleton**: no new symbol (`_admit_utility_client` verified: `engine.py:4280`; `feedback_report` verified: `engine.py:4779`).

### Module 8: candidate arbitration and cleanup
- **Path**: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/coder_feedback.py`, `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py`, `engine.py`
- **Responsibility**: re-read after appending a candidate; reuse `_canonical_uuid_text` / `_utility_action_digest`; one `_action_uuid` validator; drop unlocked utility action locks at `end_execution`; remove the ASYNC110 polling loop.
- **Depends on**: Module 7 (same files).
- **Interface Skeleton**: no new public symbol; `models.py` gains the private base `_ActionScopedArgs(CoderPlanArgs)` holding `action_id` and its validator.

### Module 9: native attempt number
- **Path**: `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py`
- **Responsibility**: pick a free attempt number for every new, non-repair native reservation.
- **Depends on**: Module 8 (same file).
- **Interface Skeleton**: no new symbol (`_reserve_native_attempt` verified: `engine.py:3802`).

### Module 10: adopted hold confirmation
- **Path**: `engine.py`, `models.py`, `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/toolkit.py`
- **Responsibility**: `native_stopped` gate before capture or release of an uncaptured adopted hold.
- **Depends on**: Module 9 (same file).
- **Interface Skeleton**:
  ```python
  async def recovery_report(  # verified: engine.py:5809
      self, feature: str, worktree: str, task_id: str, execution_id: str, attempt_uid: str,
      cursor: Optional[str] = None, native_stopped: bool = False,
  ) -> Dict[str, Any]: ...
  ```

### Module 11: open missing-owner obligation
- **Path**: `packages/ai-parrot/src/parrot/sdd/scripts/converge.py`
- **Responsibility**: every history event whose outcome is not `passed` stays in `open_failures`.
- **Depends on**: nothing.
- **Interface Skeleton**: no new symbol.

### Module 12: per-suite revision
- **Path**: `packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/report.py`, `converge.py`
- **Responsibility**: record `head_sha` per suite and attribute passes per suite.
- **Depends on**: Module 11 (same file `converge.py`).
- **Interface Skeleton**: `SuiteResult.head_sha: str = ""` (verified class: `report.py:38`).

### Module 13: validate index before move
- **Path**: `packages/ai-parrot/src/parrot/sdd/scripts/close_task.py`
- **Responsibility**: reject an invalid index with exit 5 before any file is moved.
- **Depends on**: nothing.
- **Interface Skeleton**:
  ```python
  def load_index(index: Path) -> dict[str, object]:
      """Read and validate a per-spec index. Raises ``ValueError`` as ``update_index`` does today."""
  ```

### Module 14: shared acceptance helpers
- **Path**: `packages/ai-parrot/src/parrot/sdd/scripts/acceptance_common.py` (new), `converge.py`, `check_task_graph.py`, `close_task.py`, `worktree_status.py`
- **Responsibility**: one strict JSON loader, one path rule, one required-feature predicate, one mask.
- **Depends on**: Modules 4, 12 and 13 (same files).
- **Interface Skeleton**:
  ```python
  def strict_json_loads(raw: str) -> object:
      """JSON without repeated keys or nonfinite numbers. Raises ``StrictJsonError`` (a ``ValueError``) for those."""

  def is_portable_relative(value: str) -> bool:
      """Literal, printable, repository-relative POSIX path without empty, ``.`` or ``..`` parts, ``\\`` or ``:``."""

  def contained_path(root: Path, raw: object) -> Path:
      """Resolve ``raw`` under the resolved ``root``. Raises ``ValueError`` for unsafe or escaping paths."""

  def acceptance_policy(data: Mapping[str, object], index_path: Path) -> str:
      """``"skipped"`` (brief/hotfix), ``"legacy"`` (no contract key), ``"required"`` or ``"invalid"``."""
  ```

### Module 15: seat weight wording
- **Path**: `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py`, `examples/sdd-coder-mcp.yaml`
- **Responsibility**: say that a retry applies the zero-weight rule per seat kind.
- **Depends on**: Module 10 (same file `models.py`).
- **Interface Skeleton**: docstring and comment only.

### Module 16: host reservation file
- **Path**: `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/utility_baseline.py`, `engine.py`
- **Responsibility**: keep accepted spend in a file worker sandboxes cannot write and refuse a paid attempt the file does not accept.
- **Depends on**: Module 10 (same file `engine.py`).
- **Interface Skeleton**:
  ```python
  def reserve_host_exposure(
      folder: Path, feature_id: str, execution_id: str, action_id: str,
      exposure_microusd: int, allowance_microusd: int,
  ) -> bool:
      """Append one row to ``<folder>/<feature_id>.reservations.jsonl``, replay the file, return whether the
      action's first row is accepted. Blocking; call through ``asyncio.to_thread``. Raises ``OSError``/``ValueError``."""
  ```

---

## 4. Test Specification

### Unit Tests
| Test | Module | Description |
|---|---|---|
| `test_check_fidelity_placeholder_requires_added` | M1 | modified or deleted placeholder match is unexpected when `added` is given |
| `test_engine_refuses_placeholder_match_on_existing_migration` | M1 | merge gate: `fidelity_violation` for a modified existing migration |
| `test_finalize_refuses_placeholder_match_not_added` | M2 | `finalize_task` rejects a commit that modifies an existing migration |
| `test_refuse_existing_placeholder_target` | M3 | remote addition over an existing local file raises `undeclared_change` |
| `test_remote_entry_rejects_negative_size` | M3 | `RemoteEntry(size=-1)` fails validation |
| `test_graph_flags_modify_placeholder` | M4 | MODIFY row with `<NNN>` → `modify-path-placeholder` |
| `test_partition_treats_invalid_placeholder_as_exact` | M5 | `m/<NNN>/x.sql` lands in the exact list |
| `test_ignored_declared_paths_uses_runner` | M5 | shared discovery calls the runner with exact paths and placeholder parents |
| `test_seats_able_to_write_drops_codex` | M6 | codex seats removed only for `.agents/` / `.codex/` targets |
| `test_plan_never_assigns_codex_to_agents_target` | M6 | planner routes to the other seat or blocks |
| `test_cancelled_utility_admission_releases_seat` | M7 | seat is free after a cancelled client creation |
| `test_feedback_report_maps_ledger_failure` | M7 | `OSError` → `evidence_persistence_failed` |
| `test_candidate_conflict_across_processes` | M8 | a different first row in the ledger → `observation_conflict` |
| `test_end_execution_drops_idle_utility_locks` | M8 | no unlocked entry left in `_utility_action_locks` |
| `test_prepare_native_after_empty_delivery` | M9 | second preparation uses another attempt number |
| `test_recovery_report_requires_native_stopped` | M10 | refusal without the flag, capture with it |
| `test_assigned_missing_owner_stays_open` | M11 | obligation stays until its tasks are evidenced |
| `test_append_suite_records_head_sha` | M12 | every appended suite carries the run's `head_sha` |
| `test_multi_suite_record_counts` | M12 | two suites at HEAD with `attempts == 2` are evidence |
| `test_close_invalid_index_exits_5` (extended) | M13 | task file still in `active/` after exit 5 |
| `test_acceptance_policy` / `test_contained_path` / `test_strict_json_loads` | M14 | shared helper rules |
| `test_close_defers_stamp_without_type` | M14 | contract index without `type` is not stamped |
| `test_roster_seat_docstring_states_per_kind_rule` | M15 | wording is present |
| `test_reserve_host_exposure_arbitrates` | M16 | second reservation over the allowance is refused |
| `test_removed_ledger_reservations_do_not_restore_allowance` | M16 | engine falls back with `budget_unverified` |

### Integration Tests
| Test | Description |
|---|---|
| `test_engine_commit_and_merge_placeholder_migration` (existing) | a newly added migration still merges |
| `test_cancellation_records_terminal_fallback_and_releases` (existing) | unchanged behaviour after the ASYNC110 fix |

### Validation Contract

tests:
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_fidelity.py
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_finalize_task.py
- packages/ai-parrot/tests/flows/dev_loop/test_antigravity_remote_manifest.py
- packages/ai-parrot/tests/flows/dev_loop/test_antigravity_review_guards.py
- packages/ai-parrot/tests/flows/dev_loop/test_google_coding_dispatcher.py
- packages/ai-parrot/tests/flows/dev_loop/test_google_antigravity_dispatcher.py
- packages/ai-parrot/tests/sdd/test_scripts_task_state.py
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_roster.py
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_complexity_routing.py
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_toolkit.py
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_feedback.py
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_models.py
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_retry_native.py
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_utility_baseline.py
- packages/ai-parrot/tests/sdd/test_converge.py
- packages/ai-parrot/tests/flows/dev_loop/test_scope/test_report.py
- packages/ai-parrot/tests/sdd/test_scripts_shell_port.py
- packages/ai-parrot/tests/sdd/test_acceptance_coverage.py
- tests/sdd_scripts/test_check_task_graph.py
- tests/sdd_scripts/test_worktree_status.py
- tests/sdd_scripts/test_test_report.py
markers: none

### Test Data / Fixtures
Reuse `git_sandbox_feature`, `noop_probe` and `condense_env` of the sdd_coder test package, the
`_graph` helper of `test_scripts_task_state.py`, the `repo` fixture of `test_scripts_shell_port.py`
and the `_setup` / `_record` / `_suite` helpers of `test_converge.py`. No new fixture module.

---

## 5. Acceptance Criteria

- [ ] **AC1** `check_fidelity(expected, changed, added=...)` lists in `placeholder_not_added` and `unexpected` every changed path matched by a `<NNN>` declaration that is not in `added`, and `coder_merge` answers `fidelity_violation` for a delivery that modifies or deletes an existing file through such a match, while a delivery that adds the file still merges.
- [ ] **AC2** `finalize_task` raises its fidelity error when a path matched by a `<NNN>` declaration is not added (git status `A`) by `implementation_sha` or a fix commit.
- [ ] **AC3** The remote Antigravity bridge raises `RemoteFidelityError` with code `undeclared_change` before any local write when an added remote path that only a `<NNN>` declaration authorizes already exists in the local checkout.
- [ ] **AC4** `check_graph` reports an error finding with code `modify-path-placeholder` for a task whose non-CREATE row contains `<NNN>`, and none for a CREATE row.
- [ ] **AC5** `RemoteEntry` rejects a negative `size`, and the dispatcher fixtures of `test_antigravity_review_guards.py` and `test_google_coding_dispatcher.py` set `resolved_bin` to a file under `tmp_path`.
- [ ] **AC6** `matches_declared_path` delegates to `_candidate_matches_pattern`, `partition_declared_paths` returns an invalid placeholder in its exact list, and `engine._ignored_declared_paths` and `recovery._ignored_declared` both delegate to `fidelity.ignored_declared_paths`.
- [ ] **AC7** For a task that declares a target under `.agents/` or `.codex/`, `plan()` assigns no seat whose backend is `codex`, the retry ladder offers none, and a task left without a seat is blocked with `details["codex_readonly_targets"]` naming those targets.
- [ ] **AC8** A `CancelledError` raised while the utility client is created leaves the cheap seat not busy and propagates.
- [ ] **AC9** `feedback_report` raises `CoderFailure` with code `evidence_persistence_failed` when the ledger raises `OSError` or `UtilityCallError`.
- [ ] **AC10** After `end_execution`, `_utility_action_locks` holds no unlocked lock.
- [ ] **AC11** `record_candidate` raises `UtilityCandidateError` with code `observation_conflict` when, after its own append, the first row of that subject in the ledger has different content.
- [ ] **AC12** `coder_feedback.py` has one UUID canonicalization and one action digest implementation, `models.py` has one `_action_uuid` validator, and `ruff check --select ASYNC110 packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_toolkit.py` reports nothing.
- [ ] **AC13** `prepare_native` called again in the same execution after an empty native delivery returns a preparation whose branch differs from the first one, with and without an intervening `cleanup`.
- [ ] **AC14** `recovery_report` on an uncaptured restart-adopted hold raises `CoderFailure` with code `recovery_review_required` and neither captures nor releases the hold unless `native_stopped=True` is passed; with it the report behaves as before; `resolve_recovery` on such a hold is refused the same way.
- [ ] **AC15** `check_convergence` keeps an `assigned` history event whose `original_task_id` is null as a proposed action until every task it names is evidenced without failures or a later `passed` recheck exists.
- [ ] **AC16** `append_suite` stores the run's `head_sha` on the suite it appends, and `check_convergence` counts a passing suite whose own `head_sha` equals HEAD as evidence whatever `attempts` is, while a suite without `head_sha` still requires `attempts == 1`.
- [ ] **AC17** `parrot sdd task close` on an index that `update_index` rejects exits 5 with the task file still under `sdd/tasks/active/` and nothing staged.
- [ ] **AC18** `converge`, `check_task_graph`, `close_task` and `worktree_status` take strict JSON loading, path containment and the required-feature decision from `acceptance_common`; `_covers_line` masks with `check_spec_criteria._mask`; `close_task` does not stamp the header `completed_at` of an index that carries `acceptance_contract: required` and no `type`.
- [ ] **AC19** The `RosterSeat` docstring and the `weight` comment of `examples/sdd-coder-mcp.yaml` state that a retry applies the zero-weight rule per seat kind.
- [ ] **AC20** A paid utility attempt is refused with fallback reason `budget_unverified` when the host reservation file does not accept its exposure, also after the matching reservation events were removed from the ledger.

---

## 6. Codebase Contract

### Verified Imports
```python
from parrot.flows.dev_loop.sdd_coder.fidelity import (  # verified: packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:99
    check_fidelity, is_declared_path, is_protected_sdd_path, match_declared_paths, parse_task_files,
    partition_declared_paths, validate_path_placeholder,
)
from parrot.flows.dev_loop.sdd_coder.fidelity import has_path_placeholder  # verified: packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/antigravity_remote.py:25
from parrot.flows.dev_loop.sdd_coder.models import RosterSeat  # verified: packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py:19
from parrot.knowledge.wiki.ledger.coder_feedback import CoderFeedbackStore, UtilityCallError  # verified: packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:54
from parrot.flows.dev_loop.test_scope.report import RERUN_RECORD, load_records  # verified: packages/ai-parrot/src/parrot/sdd/scripts/converge.py:14
from parrot.sdd.scripts.check_task_graph import check_acceptance, parse_declared_files  # verified: packages/ai-parrot/src/parrot/sdd/scripts/converge.py:15
from parrot.sdd.scripts.check_spec_criteria import CriteriaReport, canonical_id, parse_criteria  # verified: packages/ai-parrot/src/parrot/sdd/scripts/check_task_graph.py:82
```

### Existing Class Signatures
```python
# packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/fidelity.py
def matches_declared_path(declared: str, candidate: str) -> bool:  # line 76
def _candidate_matches_pattern(candidate: str, parent: str, pattern: re.Pattern[str]) -> bool:  # line 91
def match_declared_paths(expected: Sequence[str], candidates: Sequence[str]) -> Dict[str, str]:  # line 129
def partition_declared_paths(declared: Sequence[str]) -> Tuple[List[str], List[str]]:  # line 182
def is_declared_path(path: str, declared: Sequence[str]) -> bool:  # line 191
class FidelityReport(BaseModel):  # line 196 — ok, expected, changed, unexpected, sdd_touched, host_protected
def check_fidelity(expected: List[str], changed: List[str]) -> FidelityReport:  # line 234

# packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py
async def _git(*args: str, cwd: str) -> Tuple[int, str, str]:  # line 355
async def _ignored_declared_paths(declared: List[str], *, cwd: str) -> List[str]:  # line 369
def _protected_note(paths: List[str]) -> str:  # line 404
class SddCoderEngine:
    async def end_execution(self, execution_id: str) -> "ExecutionPoolView":  # line 1639
    async def plan(self, feature: str, worktree: str, *, execution_id: Optional[str] = None) -> CoderPlan:  # line 2877
    def _stage_labels(self, seats: List[RosterSeat], stage: str, policy: Optional[ComplexityPolicy] = None) -> Set[str]:  # line 3330
    async def _eligible_retry_labels(self, ctx, task, *, execution_id=None, failed_seat=None) -> Optional[Set[str]]:  # line 3343
    async def _free_attempt(self, ctx: _FeatureCtx, task_id: str, requested: int, execution_id: Optional[str]) -> int:  # line 3536
    async def prepare_native(self, feature, worktree, task_id, execution_id=None) -> NativePrep:  # line 3693
    async def _reserve_native_attempt(self, ctx, task, seat, *, model, assessment_id, execution_id, pool, attempt, repair_from=None) -> NativePrep:  # line 3802
    async def _reserve_utility_budget(self, ctx, execution_id, action_id, backend, model, request) -> None:  # line 4195
    async def _admit_utility_client(self, pool: ExecutionPool, action_id: str) -> Optional[Tuple[RosterSeat, str, Any]]:  # line 4280
    async def condense_validation(self, feature, worktree, execution_id, action_id, bg_handle) -> Dict[str, str]:  # line 4334
    async def feedback_report(self, feature: str, worktree: str) -> CoderReviewReport:  # line 4779
    async def _consolidate(...)  # line 5048; fidelity call at line 5371
    async def _capture_adopted(self, attempt_uid: str) -> bool:  # line 5705
    async def _recovery_target(self, feature, worktree, task_id, execution_id, attempt_uid) -> Tuple[_FeatureCtx, Callable[[str], str], Dict[str, Any]]:  # line 5761
    async def recovery_report(self, feature, worktree, task_id, execution_id, attempt_uid, cursor=None) -> Dict[str, Any]:  # line 5809
    self._contract_bindings: Dict[Tuple[str, str], Tuple[str, Tuple[str, ...]]]  # line 1058 — (execution_id or "", task_id) -> (digest, targets)
    self._utility_action_locks: Dict[Tuple[str, str], asyncio.Lock]  # line 1147
    self._uncaptured_adopted: Set[str]  # line 1217

# packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py
def is_strong_seat(seat: RosterSeat, policy: ComplexityPolicy) -> bool:  # line 348
def eligible_seats(assessment: ComplexityAssessment, seats: List[RosterSeat], policy: ComplexityPolicy) -> List[RosterSeat]:  # line 483

# packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py
class RosterSeat(BaseModel):  # line 176 — label, kind, backend: Optional[DevAgentBackend], model, fallback_model, effort, weight
class CoderRecoveryReportArgs(CoderPrepareNativeArgs):  # line 954 — attempt_uid, cursor

# packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/pool.py
class ExecutionPool:
    async def admit(self, task_id: str, key: ModelKey, *, wait: bool = True) -> str:  # line 436
    async def release(self, attempt_uid: str) -> None:  # line 482

# packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py
async def _git_bytes(args: Sequence[str], cwd: str, *, cap: int = MAX_BLOB_BYTES, env_extra: Optional[Dict[str, str]] = None) -> bytes:  # line 128
async def _ignored_declared(path: str, declared: Sequence[str]) -> List[str]:  # line 181

# packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/utility_baseline.py
def resolve_utility_baseline_dir(worktree_base_path: str) -> Optional[Path]:  # line 54

# packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/antigravity_remote.py
class RemoteFidelityError(DispatchExecutionError):  # line 37 — __init__(self, code: str, message: str)
class RemoteEntry(BaseModel):  # line 49 — path, sha256, size, writable, kind
class RemoteDiff(BaseModel):  # line 64 — added, modified, deleted
def validate_remote_diff(diff, baseline, remote, *, writable, max_files, max_bytes) -> List[str]:  # line 187

# packages/ai-parrot/src/parrot/knowledge/wiki/ledger/coder_feedback.py
def _canonical_uuid_text(value: str) -> str:  # line 159
def _utility_action_digest(category: str, execution_id: str, action_id: str) -> str:  # line 167
class CoderFeedbackStore:
    async def record_candidate(self, candidate: UtilityCandidate) -> CoderFeedbackReceipt:  # line 331
    def _read_candidates(self) -> dict[str, UtilityCandidate]:  # line 617

# packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/report.py
@dataclass(frozen=True)
class SuiteResult:  # line 38
def _record_from_payload(payload: dict[str, object]) -> TaskTestRecord:  # line 342
def append_suite(feature_id, task_id, result, *, head_sha, base_ref, tier, source, note=None) -> Path | None:  # line 390

# packages/ai-parrot/src/parrot/sdd/scripts/converge.py
def _relative(value: str) -> bool:  # line 55
def _json(raw: str) -> object:  # line 265
def _contained(root: Path, value: object) -> Path:  # line 314
def _record_result(record, feature, task_id, head, root, declared, rechecked) -> tuple[set[str], set[str | None]]:  # line 426
def check_convergence(feature: str, worktree: Path, verification: HostVerification) -> ConvergenceReport:  # line 585

# packages/ai-parrot/src/parrot/sdd/scripts/check_task_graph.py
def parse_declared_files(task_md: str) -> dict[str, bool]:  # line 162 — path -> is CREATE
def _contained_path(root: Path, raw: object) -> Path:  # line 208
def _read_graph_index(index_path: Path, root: Path) -> dict[str, object]:  # line 647
def _covers_line(task_md: str) -> tuple[int, list[str]] | None:  # line 704
def check_acceptance(index_path: Path, root: Path) -> CoverageReport:  # line 771
def check_graph(index_path: Path, root: Path) -> GraphReport:  # line 923

# packages/ai-parrot/src/parrot/sdd/scripts/close_task.py
def update_index(index: Path, task_id: str, verification: str, completed_file: str, now: str) -> None:  # line 71
def main(argv: Sequence[str] | None = None) -> int:  # line 211

# packages/ai-parrot/src/parrot/sdd/scripts/finalize_task.py
def _run_git(args: Sequence[str], *, cwd: Path, env=None, check: bool = True) -> subprocess.CompletedProcess[str]:  # line 130
def _collect_changed_files(repo_root: Path, implementation_sha: str, fix_commits: Iterable[str]) -> list[str]:  # line 390
```

### Integration Points
| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| `check_fidelity(added=...)` | `_consolidate` | keyword argument | `engine.py:5371` |
| `check_fidelity(added=...)` | `finalize_task` | keyword argument | `finalize_task.py:726` |
| `refuse_existing_placeholder_targets` | `_run_remote_sync` | call before `_write_remote_files` | `google_antigravity.py:291` |
| `seats_able_to_write` | `plan()` | filter after `eligible_seats` | `engine.py:3008` |
| `reserve_host_exposure` | `_reserve_utility_budget` | call before the ledger reservation | `engine.py:4232` |
| `acceptance_policy` | `update_index`, `check_acceptance`, `reconcile` | function call | `close_task.py:71`, `check_task_graph.py:771`, `worktree_status.py:542` |

### Does NOT Exist (Anti-Hallucination)
- ~~`FidelityReport.placeholder_not_added`~~, ~~`check_fidelity(..., added=)`~~ — created by Module 1
- ~~`finalize_task._collect_added_files`~~ — created by Module 2
- ~~`antigravity_remote.refuse_existing_placeholder_targets`~~ — created by Module 3
- ~~`fidelity.ignored_declared_paths`~~ — created by Module 5 (the engine's is `_ignored_declared_paths`, recovery's `_ignored_declared`)
- ~~`roster.seats_able_to_write`~~, ~~`roster.CODEX_READONLY_PREFIXES`~~, ~~`SddCoderEngine._writable_labels`~~ — created by Module 6
- ~~`RosterSeat.can_write()`~~ / ~~`RosterSeat.sandbox`~~ — a seat has no capability field; the backend is the only signal
- ~~`close_task.load_index`~~ / ~~`close_task.validate_index`~~ — Module 13 creates `load_index`
- ~~`parrot.sdd.scripts.acceptance_common`~~ — created by Module 14
- ~~`utility_baseline.reserve_host_exposure`~~ — created by Module 16
- ~~`SuiteResult.head_sha`~~ — created by Module 12 (`TaskTestRecord.head_sha` exists)
- ~~`SddCoderEngine.finalize_task`~~ — `finalize_task` is `parrot.sdd.scripts.finalize_task.finalize_task`
- ~~`ExecutionPool.release_reservation`~~ — the method is `release(attempt_uid)`
- ~~a CoderFailure code `native_not_stopped`~~ — Module 10 reuses `recovery_review_required`

### Edit Sites (Blueprint Anchors)

Verified against: 24c1eed180

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/fidelity.py` | MODIFY | `    matched = match_declared_paths(expected, changed)` | `fidelity.py:247` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/fidelity.py` | MODIFY | `        (placeholders if has_path_placeholder(path) else exact).append(path)` | `fidelity.py:187` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` | MODIFY | `        report = check_fidelity(expected, changed + moved_away)` | `engine.py:5371` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` | MODIFY | `async def _ignored_declared_paths(declared: List[str], *, cwd: str) -> List[str]:` | `engine.py:369` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` | MODIFY | `                eligible = eligible_seats(assessment, seats, self._policy(execution_id))` | `engine.py:3008` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` | MODIFY | `                await pool.release(reservation)` | `engine.py:4317` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` | MODIFY | `        return await CoderReviewStore(store.log).report()` | `engine.py:4783` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` | MODIFY | `                attempt = await self._free_attempt(ctx, task.task_id, attempt, execution_id)` | `engine.py:3835` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` | MODIFY | `        if attempt_uid in self._uncaptured_adopted and meta.get("execution_id") == execution_id:` | `engine.py:5775` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` | MODIFY | `            await store.reserve_utility_exposure(reservation)` | `engine.py:4232` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py` | MODIFY | `async def _ignored_declared(path: str, declared: Sequence[str]) -> List[str]:` | `recovery.py:181` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py` | MODIFY | `def available_seats(roster: RosterConfig, results: List[SeatProbeResult]) -> List[RosterSeat]:` | `roster.py:543` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py` | MODIFY | `    def _action_uuid(cls, value: str) -> str:` | `models.py:977` and `:990` | 2 — the first is inside the class that precedes `class CoderCondenseValidationArgs(CoderPlanArgs):` (line 982), the second inside that class |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py` | MODIFY | `    eligible seat of positive weight remains. A busy positive seat does remain:` | `models.py:186` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/toolkit.py` | MODIFY | `            self._engine.recovery_report(feature, worktree, task_id, execution_id, attempt_uid, cursor),` | `toolkit.py:554` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/utility_baseline.py` | MODIFY | `def resolve_utility_baseline_dir(worktree_base_path: str) -> Optional[Path]:` | `utility_baseline.py:54` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/antigravity_remote.py` | MODIFY | `    total = sum(max(entry.size, 0) for entry in remote.entries.values())` | `antigravity_remote.py:219` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/google_antigravity.py` | MODIFY | `            await asyncio.to_thread(self._write_remote_files, cwd, approved, contents)` | `google_antigravity.py:291` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/report.py` | MODIFY | `                suites[result.suite] = result` | `report.py:415` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/coder_feedback.py` | MODIFY | `                await append_durably(self.log, event)` | `coder_feedback.py:377` | 1 |
| `packages/ai-parrot/src/parrot/sdd/scripts/check_task_graph.py` | MODIFY | `            problem = validate_path_placeholder(path)` | `check_task_graph.py:1117` | 1 |
| `packages/ai-parrot/src/parrot/sdd/scripts/finalize_task.py` | MODIFY | `        report = check_fidelity(expected_files, changed_files)` | `finalize_task.py:726` | 1 |
| `packages/ai-parrot/src/parrot/sdd/scripts/converge.py` | MODIFY | `            elif event.outcome == "failed" or event.original_task_id is not None:` | `converge.py:669` | 1 |
| `packages/ai-parrot/src/parrot/sdd/scripts/converge.py` | MODIFY | `        single = type(record["attempts"]) is int and record["attempts"] == 1` | `converge.py:475` | 1 |
| `packages/ai-parrot/src/parrot/sdd/scripts/close_task.py` | MODIFY | `    completed_dir.mkdir(parents=True, exist_ok=True)` | `close_task.py:236` | 1 |
| `packages/ai-parrot/src/parrot/sdd/scripts/worktree_status.py` | MODIFY | `    required = dev_index.get("type") == "feature" and dev_index.get("acceptance_contract") == "required"` | `worktree_status.py:542` | 1 |
| `packages/ai-parrot/src/parrot/sdd/scripts/acceptance_common.py` | CREATE | — | — | — |
| `examples/sdd-coder-mcp.yaml` | MODIFY | `      #   that is merely busy still counts: the retry waits, or the plan defers the task.` | `sdd-coder-mcp.yaml:81` | 1 |

The test files each module modifies are listed in its task; they are existing files.

---

## 7. Implementation Notes & Constraints

### Patterns to Follow
- Every new keyword is optional with a default that keeps the current behaviour, so callers not
  named in this spec are unaffected.
- Filesystem and git calls in async code go through `asyncio.to_thread` or the module's own
  `_git` / `_git_bytes` runners; never block the event loop.
- `acceptance_common.py` imports the standard library only: `close_task.py` is stdlib-only and
  must stay importable in a repository without a navconfig project.
- New failure paths reuse existing codes (`recovery_review_required`, `undeclared_change`,
  `budget_unverified`, `evidence_persistence_failed`); the closed code sets are not extended.

### Known Risks / Gotchas
- `engine.py` is edited by seven modules; their tasks form one dependency chain. A blueprint
  anchor is quoted verbatim, because line numbers move as earlier tasks land.
- A failed `git diff --diff-filter=A` makes the merge gate refuse placeholder deliveries. This
  is the fail-closed side; the diagnostic names the paths.
- `native_stopped` changes `coder_recovery_report` for restart-adopted holds: a worker that does
  not pass it gets `recovery_review_required` with a message naming the argument. The worker
  prompt is not edited here (host-applied configuration); the tool docstring documents it.
- The host reservation file only protects the allowance when the engine process runs outside
  the worker sandbox, which is how the MCP server is launched today (the shell prefix passes
  MCP launch commands through). When the folder cannot be written the paid attempt falls back
  with `budget_unverified` and nothing is spent.
- An index with `acceptance_contract` and no `type` is now deferred by `close_task` and not
  reported closed by `worktree_status` until host acceptance stamps it. No such index exists on
  `dev`; it takes a hand-edited header.

### External Dependencies
None.

### Known Shortcuts
| Shortcut | Limit | Upgrade when |
|---|---|---|
| Root-level `<NNN>` declaration lists every ignored file of the checkout | cost grows with the ignored tree | a slow `coder_merge` is measured |
| Codex capability is decided by `backend == "codex"` and two fixed prefixes | a new read-only directory needs a code change | a second backend has path restrictions |

---

## Consequences

<!-- decision-audit: input_digest=sha256:a5f52414826357ed81c7309ae1f174bbef521b272d421f859a6dea84f88d08c3 evaluation_digest=sha256:00130c3e8ea00e67a2406dbccd6025ba956591aedc96ef074b28f520b9b73f90 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- `SPEC_BLOCK_MISSING`; path: /tmp/claude-1000/s/261130053850/scratchpad/clone-FEAT-1107/sdd/specs/sdd-coder-engine-fixes-9.spec.md; message: no fenced yaml block under '## Decisions'

Coverage:
- Subsystems: bots, clients, config, dev-loop, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, skills, tools
- Unmapped tags: acceptance, fidelity, ledger-fix, routing, sdd-coder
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
      "dev-loop",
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
      "acceptance",
      "fidelity",
      "ledger-fix",
      "routing",
      "sdd-coder"
    ]
  },
  "diagnostics": [
    {
      "code": "SPEC_BLOCK_MISSING",
      "decision_id": null,
      "message": "no fenced yaml block under '## Decisions'",
      "path": "/tmp/claude-1000/s/261130053850/scratchpad/clone-FEAT-1107/sdd/specs/sdd-coder-engine-fixes-9.spec.md"
    }
  ],
  "evaluation_digest": "sha256:00130c3e8ea00e67a2406dbccd6025ba956591aedc96ef074b28f520b9b73f90",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:a5f52414826357ed81c7309ae1f174bbef521b272d421f859a6dea84f88d08c3",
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

- [x] Should `cheap_eligible` tasks prefer cheap seats (`issue:b3dc232a6334`)? — *Resolved by default*: not in this feature. FEAT-1047 prefers cheap seats for zero-point tasks only, by design; changing it moves every one-point code task onto cheap seats. The owner decides; the issue stays open.
- [x] How does the owner prove a restart-adopted native agent stopped (`issue:8f060db85cb5`)? — *Resolved by default*: an explicit `native_stopped=True` argument on `coder_recovery_report`; no capture or release without it.
- [x] Where do host-only spend reservations live (`issue:dc28521aafa3`)? — *Resolved by default*: `<utility baseline dir>/<feature_id>.reservations.jsonl`, the folder commit 222bf160a8 already trusts; an unwritable folder falls back without spending.
- [x] Which rule decides a required feature (`issue:f0276f2615af` item 3)? — *Resolved by default*: the graph's rule (a non-brief, non-hotfix index that carries `acceptance_contract`), the fail-closed side.
- [x] Which path rule is shared (`issue:f0276f2615af` item 2)? — *Resolved by default*: the stricter union of both, so planning refuses what closeout would refuse.
- [x] What does a codex-only roster do with an `.agents/` task (`issue:db4f2d2be956`)? — *Resolved by default*: the task is blocked at planning with `codex_readonly_targets`, so the orchestrator takes it over instead of losing attempts.
- [ ] Who edits the stale worker-prompt sentence (`issue:f6508276f902`)? — *Owner: host session*: all copies are host-applied or codex-read-only paths.

---

## 9. Design Research Cross-Check

Status: skipped (no accepted exploration document — spec authored from ledger issues by /sdd-fix)

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

Summary: **0** confirmed · **0** rejected · **0** escalated.

---

## 10. Documentation

- **Policy**: `none`

---

## Worktree Strategy

- **Isolation**: one feature worktree `feat-FEAT-1107-sdd-coder-engine-fixes-9`.
- **Module dependency graph**: M1 → M2 (M2 calls `check_fidelity(added=...)`); M1 → M5 → M6 → M7 → M8 → M9 → M10 → M16 (all modify `engine.py`); M10 → M15 (both modify `models.py`); M11 → M12 (both modify `converge.py`); M4, M12, M13 → M14 (M14 modifies `check_task_graph.py`, `converge.py`, `close_task.py`). M3, M4, M11 and M13 have no predecessor.
- **Shared files**: `engine.py` (M1, M5, M6, M7, M8, M9, M10, M16), `fidelity.py` (M1, M5), `models.py` (M8, M10, M15), `converge.py` (M11, M12, M14), `close_task.py` (M13, M14), `check_task_graph.py` (M4, M14), `test_toolkit.py` (M7, M8, M16), `test_delivery_recovery.py` (M9, M10), `test_engine_plan_merge.py` (M1, M5).
- **Exclusive resources**: none.
- **Cross-feature dependencies**: none. FEAT-1104 (unmerged) does not touch these files.

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2027-01-01 | Jesus Lara | Initial spec from ledger fix group (17 issues) |
