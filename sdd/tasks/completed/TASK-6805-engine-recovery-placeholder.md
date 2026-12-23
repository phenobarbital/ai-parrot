# TASK-6805: Wire `<NNN>` Placeholder Resolution into Engine & Recovery

**Feature**: FEAT-1085 — Fidelity Gate `<NNN>` Migration Placeholder Support
**Spec**: `sdd/specs/fixgroup-7f66aefbd89a.spec.md`
**Discovered-from**: `issue:4eb8fe5cb5db`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6804
**Assigned-to**: unassigned

---

## Context

Implements Spec §3 Module 2 (`issue:4eb8fe5cb5db`, AC 7–9). `SddCoderEngine` and `RecoveryStore` consume `parse_task_files` to validate contracts, query git-ignored declared files (`git ls-files -- *declared`), stage dirty declared files (`p in declared`), and classify recovery snapshot paths (`path in declared`). Without updating these call sites, a coder's `migrations/201_name.sql` fails staging as `undeclared_files_left_uncommitted` and literal `<NNN>` reaches `git ls-files`.

---

## Scope

**Ladder**: R2 · reuses `fidelity.py` helpers (`TASK-6804`), `_contract_problems` (`engine.py:236`), `_delivered_paths` (`engine.py:3964`), `_commit_declared_changes` (`engine.py:4047`), `_inventory` (`recovery.py:179`) · est. 55 LOC

- In `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py`:
  - Import `is_declared_path`, `match_declared_paths`, `partition_declared_paths`, `validate_path_placeholder` from `parrot.flows.dev_loop.sdd_coder.fidelity`.
  - In `_contract_problems(task_md)`: call `validate_path_placeholder(path)` for every declared path and append any error to `problems`.
  - Add a small helper (or shared logic) for ignored-file lookup that passes ONLY exact paths literally to `git ls-files --others --ignored --exclude-standard -z -- *exact`, queries only unique concrete parent directories (or `.` when at repo root) for placeholder declarations, and filters concrete returned paths through `match_declared_paths`.
  - Update `_delivered_paths` and `_commit_declared_changes` so literal `<NNN>` never reaches `git ls-files` or `git add`, and dirty/ignored concrete paths are matched via `match_declared_paths` (enforcing 1-to-1 matching so a second matching dirty file remains an uncommitted leftover and triggers `fidelity_violation`).
  - Update `_recovery_target`'s `classify(path)` to use `is_declared_path(path, declared)` instead of `path in declared`.
- In `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py`:
  - Import `match_declared_paths`, `partition_declared_paths` from `parrot.flows.dev_loop.sdd_coder.fidelity`.
  - Update `_inventory` and `RecoveryStore._capture_locked` to partition `declared` with `partition_declared_paths`, never pass literal `<NNN>` to `git ls-files`, query unique parent directories for placeholders, and filter ignored files with `match_declared_paths`.
- Add integration tests in `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py` verifying:
  - `_contract_problems` rejects directory-component `<NNN>` and multiple `<NNN>` tokens.
  - Engine staging, delivery, and merge accept `migrations/201_init.sql` for `migrations/<NNN>_init.sql` and reject two migrations for one placeholder.
  - Neither engine nor `RecoveryStore._inventory` / `capture` passes literal `<NNN>` to `git`.

**NOT in scope**: Core matcher (`TASK-6804`), complexity/antigravity consumers (`TASK-6806`), task-graph/lint/finalize (`TASK-6807`), docs (`TASK-6808`).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` | MODIFY | Validate `<NNN>` in `_contract_problems`, resolve `<NNN>` in staging/delivery/recovery classify |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py` | MODIFY | Partition `<NNN>` in `_inventory` and `_capture_locked` without passing `<NNN>` to git |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py` | MODIFY | Add engine & recovery `<NNN>` integration tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.flows.dev_loop.sdd_coder.fidelity import (  # verified: fidelity.py:27,43,70 + TASK-6804
    check_fidelity,
    is_declared_path,
    is_protected_sdd_path,
    match_declared_paths,
    parse_task_files,
    partition_declared_paths,
    validate_path_placeholder,
)
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py
def _contract_problems(task_md: str) -> List[str]: ...  # line 236
async def _delivered_paths(self, ctx: _FeatureCtx, task: PlannedTask, *, branch: str, path: str) -> List[str]: ...  # line 3964
async def _commit_declared_changes(self, task: PlannedTask, expected: List[str], *, branch: str, path: str, feature: str) -> Optional[TaskResult]: ...  # line 4047
def classify(path: str) -> str: ...  # line 4922 (inside SddCoderEngine._recovery_target)

# packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py
async def _inventory(path: str, declared: Sequence[str]) -> str: ...  # line 179
async def _capture_locked(self, *, attempt_uid: str, task_id: str, branch: str, path: str, base_ref: str, declared: List[str], execution_id: str) -> RecoverySnapshot: ...  # line 485
```

### Does NOT Exist
- ~~`SddCoderEngine._stage_placeholder_files`~~ — do not add new public methods; use existing `_delivered_paths` and `_commit_declared_changes`.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#_contract_problems",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._delivered_paths",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._commit_declared_changes",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._recovery_target",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py#_inventory",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py#RecoveryStore._capture_locked"
  ]
}
```

---

## Implementation Notes

### Pattern to Follow
- For ignored-file discovery with placeholders:
  ```python
  exact, placeholders = partition_declared_paths(declared)
  # 1. Exact paths: git ls-files --others --ignored --exclude-standard -z -- *exact
  # 2. Placeholder parent dirs: sorted({posixpath.dirname(p) or "." for p in placeholders})
  #    query git ls-files --others --ignored --exclude-standard -z -- *dirs (never literal <NNN>)
  #    filter returned candidates with match_declared_paths(placeholders, candidates)
  ```
- In `_commit_declared_changes`, compute `matched = match_declared_paths(allowed_declared, list(dict.fromkeys(dirty + ignored_candidates)))` so exact matches take priority and at most one dirty/ignored file is staged per placeholder; any second matching file stays dirty and triggers `undeclared_files_left_uncommitted` (`fidelity_violation`).

### Key Constraints
- Never pass a string containing `<NNN>` as an argument to `_git(...)` or `_git_bytes(...)`.
- Preserve `is_protected_sdd_path` and `is_protected_agent_config` exclusions before staging.

---

## Implementation Blueprint

### Steps (in order)
1. Update imports and `_contract_problems`, `_delivered_paths`, `_commit_declared_changes`, and `_recovery_target`'s `classify` in `engine.py` — *why*: prevents literal `<NNN>` from reaching git and enables staging/merge of concrete migration files.
2. Update `_inventory` and `_capture_locked` in `recovery.py` using `partition_declared_paths` and `match_declared_paths` — *why*: ensures recovery snapshots capture concrete ignored files without passing literal `<NNN>` to `git ls-files`.
3. Add integration tests in `test_engine_plan_merge.py` — *why*: proves end-to-end staging, merge, rejection of duplicate files, and zero literal `<NNN>` git invocations.

### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'def _contract_problems(task_md: str) -> List[str]:' packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py)
# INSIDE `_contract_problems` (verified: engine.py:236), after the protected-path check:
        elif (placeholder_err := validate_path_placeholder(path)) is not None:
            problems.append(f"{path!r}: {placeholder_err}")
```
```python
# occurrences: 1 (verified: grep -c 'async def _delivered_paths(self, ctx: _FeatureCtx, task: PlannedTask, *, branch: str, path: str) -> List[str]:' packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py)
# INSIDE `_delivered_paths` (verified: engine.py:3964) and `_commit_declared_changes` (verified: engine.py:4047):
# FILL IN: use `partition_declared_paths` to query git ls-files with exact paths and placeholder parent dirs only;
# match dirty + ignored concrete paths with `match_declared_paths` — bounded by AC 8.
```
```python
# occurrences: 1 (verified: grep -c 'def classify(path: str) -> str:' packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py)
# INSIDE `_recovery_target` -> `classify(path)` (verified: engine.py:4922):
            return "declared" if is_declared_path(path, declared) else "undeclared"
```
**Why**: Every engine path that interprets declared files now shares `fidelity.py`'s exact rules without leaking `<NNN>` to git.

### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'async def _inventory(path: str, declared: Sequence[str]) -> str:' packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py)
# occurrences: 1 (verified: grep -c '        declared_set = set(declared)' packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py)
# INSIDE `_inventory` (verified: recovery.py:179) and `_capture_locked` (verified: recovery.py:557):
# FILL IN: extract a small private async helper `_ignored_declared(path: str, declared: Sequence[str]) -> List[str]`
# that partitions exact vs placeholder paths, runs git ls-files only on exact paths and placeholder parent dirs,
# and filters candidates via `match_declared_paths` — bounded by AC 9.
```
**Why**: Eliminates duplicated git ls-files calls in `recovery.py` while guaranteeing literal `<NNN>` never reaches git or `os.lstat`.

### `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'async def test_engine_merge_names_declared_files_left_unchanged(git_sandbox_feature, noop_probe, deliver_both):' packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py)
# AFTER the end of `test_engine_merge_names_declared_files_left_unchanged` (verified: test_engine_plan_merge.py:1231):
# FILL IN: tests for (1) _contract_problems rejecting directory/multi <NNN>, (2) engine staging/merging concrete
# migration matching migrations/<NNN>_init.sql, (3) engine rejecting two migrations for one placeholder,
# (4) RecoveryStore._inventory never passing literal <NNN> to git — bounded by AC 7–9.
```
**Why**: Exercises the real engine merge and recovery capture paths end to end.

### FILL IN checklist
- [ ] `engine.py::_contract_problems` — validate `<NNN>` placement; bounded by AC 7
- [ ] `engine.py::_delivered_paths` & `_commit_declared_changes` — partition exact vs placeholder for git ls-files and match dirty/ignored via `match_declared_paths`; bounded by AC 8
- [ ] `engine.py::_recovery_target.classify` — use `is_declared_path`; bounded by AC 8
- [ ] `recovery.py::_inventory` & `_capture_locked` — partition exact vs placeholder for git ls-files and filter via `match_declared_paths`; bounded by AC 9
- [ ] `test_engine_plan_merge.py` — integration tests for AC 7–9

---

## Acceptance Criteria

- [ ] AC 7: `_contract_problems` rejects directory-component `<NNN>` and multiple `<NNN>` tokens.
- [ ] AC 8: `_delivered_paths`, `_commit_declared_changes`, `_recovery_target`, and `_consolidate_inner` accept a concrete migration matching `<NNN>`, reject two migrations, and never pass literal `<NNN>` to `git`.
- [ ] AC 9: `RecoveryStore._inventory` and `_capture_locked` never pass literal `<NNN>` to `git ls-files`.
- [ ] Validation command passes with zero ruff errors.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py -q`

---

## Agent Instructions

1. Work in the feature worktree (`feat-FEAT-1085-fixgroup-7f66aefbd89a`).
2. Confirm `TASK-6804` is done before starting.
3. Implement edits in `engine.py`, `recovery.py`, and tests in `test_engine_plan_merge.py`.
4. Run `PYTHONPATH=packages/ai-parrot/src pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py -q` and `ruff check`.
5. Commit only the three listed files.

---

## Completion Note


- Task: TASK-6805
- Feature: fixgroup-7f66aefbd89a
- Implementation SHA: 1722ad620c086f0b0a8d33ec4a60085f07f469b9
- Closed at (UTC): 2026-12-23T16:53:25+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 · Duration: 182.3s · Tokens: 2073414/11749 |
