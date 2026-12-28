# TASK-6806: Wire `<NNN>` Placeholder Handling into Complexity Collectors & Antigravity Remote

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

Implements Spec §3 Module 3 (`issue:4eb8fe5cb5db`, AC 10–11). Both the complexity pipeline (`complexity.py`, `complexity_collectors.py`) and the remote Antigravity manifest validator (`antigravity_remote.py`) inspect declared task targets directly: `complexity_collectors` probes `worktree / target.path` and runs `ruff check` on `.py` targets, while `antigravity_remote` hashes `writable` paths on disk in `build_baseline` and checks `path not in set(writable)` in `validate_remote_diff`. Literal `<NNN>` paths must never reach the filesystem or `ruff`, and remote diff validation must enforce the same 1-to-1 `<NNN>` matching.

---

## Scope

**Ladder**: R2 · reuses `fidelity.py` helpers (`TASK-6804`), `_normalize_path` (`complexity.py:41`), `build_baseline` (`antigravity_remote.py:110`) · est. 45 LOC

- In `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity.py`:
  - Import `validate_path_placeholder` from `parrot.flows.dev_loop.sdd_coder.fidelity`.
  - In `_normalize_path(path)`: call `validate_path_placeholder(normalized)` and raise `ComplexityContractError(..., "complexity_contract_invalid")` when invalid (e.g. `<NNN>` in a directory component or appearing more than once).
- In `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity_collectors.py`:
  - Import `has_path_placeholder` from `parrot.flows.dev_loop.sdd_coder.fidelity`.
  - In `_collect_all_evidence`: when `has_path_placeholder(target.path)`:
    - For `CREATE`: set `target_hashes[target.path] = None` without checking `worktree / target.path`.
    - For `MODIFY`: raise `ComplexityContractError(f"MODIFY target cannot use <NNN> placeholder: {target.path}", "complexity_contract_invalid", details={"path": target.path, "action": target.action})`.
  - In `_collect_ruff_syntax`: exclude targets with `has_path_placeholder(target.path)` from `python_paths` so literal `<NNN>` is never passed to `ruff`.
  - In `_collect_ruff_cyclomatic`: exclude `has_path_placeholder(t.path)` defensively from `modify_targets`.
- In `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/antigravity_remote.py`:
  - Import `has_path_placeholder`, `match_declared_paths`, `validate_path_placeholder` from `parrot.flows.dev_loop.sdd_coder.fidelity`.
  - In `build_baseline`: validate `validate_path_placeholder(rel)` (raising `RemoteFidelityError("unsafe_path", ...)` if invalid) and skip filesystem traversal/hashing for valid `has_path_placeholder(rel)` writable entries (reject `<NNN>` in `read_only` entries as `unsafe_path`).
  - In `validate_remote_diff`: replace `declared = set(writable)` / `if path not in declared` with `matched = match_declared_paths(writable, [*diff.added, *diff.modified])` so exact wins and each `<NNN>` placeholder matches at most one added/modified file.
- Add tests in `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_complexity_collectors.py` and `packages/ai-parrot/tests/flows/dev_loop/test_antigravity_remote_manifest.py`.

**NOT in scope**: Core matcher (`TASK-6804`), engine/recovery (`TASK-6805`), task-graph/lint/finalize (`TASK-6807`), docs (`TASK-6808`).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity.py` | MODIFY | Reject invalid `<NNN>` placement in `_normalize_path` |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity_collectors.py` | MODIFY | Guard filesystem & ruff calls against `<NNN>` targets; reject MODIFY `<NNN>` |
| `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/antigravity_remote.py` | MODIFY | Skip `<NNN>` in `build_baseline` and use 1-to-1 matching in `validate_remote_diff` |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_complexity_collectors.py` | MODIFY | Add `<NNN>` complexity collector tests |
| `packages/ai-parrot/tests/flows/dev_loop/test_antigravity_remote_manifest.py` | MODIFY | Add `<NNN>` remote baseline & diff validation tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.flows.dev_loop.sdd_coder.fidelity import (  # verified: fidelity.py + TASK-6804
    has_path_placeholder,
    match_declared_paths,
    validate_path_placeholder,
)
from parrot.flows.dev_loop.sdd_coder.complexity import ComplexityContractError, _normalize_path  # verified: complexity.py:23,41
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity.py
def _normalize_path(path: str) -> str: ...  # line 41

# packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity_collectors.py
async def _collect_all_evidence(worktree: Path, task_file: Path, index_path: Path, contract: ComplexityContract, policy: ComplexityPolicy, semaphore: asyncio.Semaphore): ...  # line 240
async def _collect_ruff_cyclomatic(worktree: Path, contract: ComplexityContract, policy: ComplexityPolicy, semaphore: asyncio.Semaphore): ...  # line 352
async def _collect_ruff_syntax(worktree: Path, contract: ComplexityContract, policy: ComplexityPolicy, semaphore: asyncio.Semaphore): ...  # line 572

# packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/antigravity_remote.py
def build_baseline(cwd: str, *, writable: Sequence[str], read_only: Sequence[str]) -> RemoteManifest: ...  # line 110
def validate_remote_diff(diff: RemoteDiff, baseline: RemoteManifest, remote: RemoteManifest, *, writable: Sequence[str], max_files: int, max_bytes: int) -> List[str]: ...  # line 174
```

### Does NOT Exist
- ~~`ComplexityTarget.is_placeholder`~~ — do not alter Pydantic model schemas; call `has_path_placeholder(target.path)`.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity_collectors.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/antigravity_remote.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_complexity_collectors.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/flows/dev_loop/test_antigravity_remote_manifest.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity.py#_normalize_path",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity_collectors.py#_collect_all_evidence",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity_collectors.py#_collect_ruff_syntax",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity_collectors.py#_collect_ruff_cyclomatic",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/antigravity_remote.py#build_baseline",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/antigravity_remote.py#validate_remote_diff"
  ]
}
```

---

## Implementation Notes

### Pattern to Follow
- In `_collect_all_evidence`, check `has_path_placeholder(target.path)` BEFORE computing `target_path = worktree / target.path` so a literal `<NNN>` never hits `Path.exists()` or `_sha256_file()`.
- In `antigravity_remote.build_baseline`, still verify `_normalize(raw)` and `_is_scratch(rel)` before skipping a valid writable placeholder, so `scratch/<NNN>.sql` is still refused as `unsafe_path`.

### Key Constraints
- Never pass a `<NNN>` target to `ruff check` or `Path.exists()`.
- Preserve existing `RemoteFidelityError` codes (`unsafe_path`, `undeclared_change`, `protected_path`).

---

## Implementation Blueprint

### Steps (in order)
1. Validate `<NNN>` placement in `complexity._normalize_path` — *why*: rejects directory/duplicate placeholders at parse time.
2. Guard `_collect_all_evidence`, `_collect_ruff_syntax`, and `_collect_ruff_cyclomatic` in `complexity_collectors.py` — *why*: prevents literal `<NNN>` from reaching the filesystem or `ruff`, and refuses `MODIFY` `<NNN>`.
3. Update `build_baseline` and `validate_remote_diff` in `antigravity_remote.py` — *why*: remote Antigravity runs must resolve `<NNN>` identically to local merge fidelity.
4. Add unit/integration tests in `test_complexity_collectors.py` and `test_antigravity_remote_manifest.py` — *why*: verifies every AC 10–11 case.

### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'def _normalize_path(path: str) -> str:' packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity.py)
# INSIDE `_normalize_path` (verified: complexity.py:41), before `return normalized`:
    placeholder_err = validate_path_placeholder(normalized)
    if placeholder_err is not None:
        raise ComplexityContractError(f"Invalid path placeholder in {path!r}: {placeholder_err}", "complexity_contract_invalid")
```
**Why**: Enforces the same filename-only single-`<NNN>` rule during complexity contract parsing.

### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity_collectors.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '        target_path = worktree / target.path' packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity_collectors.py)
# BEFORE `        target_path = worktree / target.path` (verified: complexity_collectors.py:263):
        if has_path_placeholder(target.path):
            if target.action != "CREATE":
                raise ComplexityContractError(
                    f"MODIFY target cannot use <NNN> placeholder: {target.path}",
                    "complexity_contract_invalid",
                    details={"path": target.path, "action": target.action},
                )
            target_hashes[target.path] = None
            continue
```
```python
# occurrences: 1 (verified: grep -c '            python_paths = [target.path for target in contract.targets if target.path.endswith((".py", ".pyi"))]' packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity_collectors.py)
# REPLACE line at complexity_collectors.py:578:
            python_paths = [
                target.path
                for target in contract.targets
                if target.path.endswith((".py", ".pyi")) and not has_path_placeholder(target.path)
            ]
```
**Why**: Prevents `CREATE` placeholders (including `.py` migrations like `migrations/<NNN>_backfill.py`) from reaching `Path.exists()` or `ruff check`.

### `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/antigravity_remote.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'def build_baseline(cwd: str, *, writable: Sequence[str], read_only: Sequence[str]) -> RemoteManifest:' packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/antigravity_remote.py)
# INSIDE `build_baseline` (verified: antigravity_remote.py:110), right after `if _is_scratch(rel): ...`:
        # FILL IN: call validate_path_placeholder(rel) -> raise RemoteFidelityError("unsafe_path", ...) on error;
        # if has_path_placeholder(rel): reject read_only with unsafe_path, skip writable (continue) — bounded by AC 11.
```
```python
# occurrences: 1 (verified: grep -c '    declared = set(writable)' packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/antigravity_remote.py)
# REPLACE `declared = set(writable)` block (verified: antigravity_remote.py:236):
    changed_writable = [*diff.added, *diff.modified]
    matched = match_declared_paths(writable, changed_writable)
    for path in changed_writable:
        if path not in matched:
            raise RemoteFidelityError("undeclared_change", f"change to an undeclared file: {path}")
```
**Why**: Keeps remote Antigravity baseline and diff fidelity aligned with `check_fidelity` without probing literal `<NNN>` on disk.

### `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_complexity_collectors.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'def test_extract_task_id_without_an_id_still_raises():' packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_complexity_collectors.py)
# AFTER the end of `test_extract_task_id_without_an_id_still_raises` (verified: test_complexity_collectors.py:1445):
# FILL IN: tests for CREATE `<NNN>` .sql/.py targets (no disk probe, no ruff invocation with <NNN>),
# MODIFY `<NNN>` raising ComplexityContractError, and directory `<NNN>` raising ComplexityContractError — bounded by AC 10.
```
**Why**: Verifies complexity collectors never pass literal `<NNN>` to the filesystem or `ruff`.

### `packages/ai-parrot/tests/flows/dev_loop/test_antigravity_remote_manifest.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'def test_validate_diff_accepts_declared_changes(tmp_path: Path) -> None:' packages/ai-parrot/tests/flows/dev_loop/test_antigravity_remote_manifest.py)
# AFTER the end of `test_validate_diff_accepts_declared_changes` (verified: test_antigravity_remote_manifest.py:156):
# FILL IN: tests for build_baseline skipping valid writable <NNN>, rejecting directory/read_only <NNN>,
# and validate_remote_diff accepting 1 concrete migration while rejecting 2 for 1 placeholder — bounded by AC 11.
```
**Why**: Verifies Antigravity remote fidelity matches local `check_fidelity` rules.

### FILL IN checklist
- [ ] `complexity.py::_normalize_path` — reject invalid `<NNN>` placement; bounded by AC 10
- [ ] `complexity_collectors.py::_collect_all_evidence`, `_collect_ruff_syntax`, `_collect_ruff_cyclomatic` — guard against literal `<NNN>`; bounded by AC 10
- [ ] `antigravity_remote.py::build_baseline` & `validate_remote_diff` — placeholder skip and 1-to-1 diff match; bounded by AC 11
- [ ] `test_complexity_collectors.py` & `test_antigravity_remote_manifest.py` — tests for AC 10–11

---

## Acceptance Criteria

- [ ] AC 10: Complexity parser & collectors handle `CREATE` `<NNN>` targets without touching disk or invoking `ruff` on `<NNN>`, and reject `MODIFY` `<NNN>` and directory `<NNN>`.
- [ ] AC 11: `antigravity_remote` omits valid `<NNN>` from `build_baseline` and enforces exact-first 1-to-1 `<NNN>` matching in `validate_remote_diff`.
- [ ] Both validation commands pass with zero ruff errors.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_complexity_collectors.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/test_antigravity_remote_manifest.py -q`

---

## Agent Instructions

1. Work in the feature worktree (`feat-FEAT-1085-fixgroup-7f66aefbd89a`).
2. Confirm `TASK-6804` is done before starting.
3. Implement edits in `complexity.py`, `complexity_collectors.py`, `antigravity_remote.py`, and both test files.
4. Run both Validation Commands with `PYTHONPATH=packages/ai-parrot/src` and `ruff check`.
5. Commit only the five listed files.

---

## Completion Note


- Task: TASK-6806
- Feature: fixgroup-7f66aefbd89a
- Implementation SHA: 5a6ede465e3e15bacacb896f3d3eef6047a6eaa3
- Closed at (UTC): 2026-12-23T16:53:18+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: ergo · Backend: nova · Model: us.amazon.ergo-1.0 · Attempts: 1 · Duration: 466.9s · Tokens: 1836276/21267 |
