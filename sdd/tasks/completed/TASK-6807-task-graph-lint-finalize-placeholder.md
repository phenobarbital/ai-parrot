# TASK-6807: Wire `<NNN>` Placeholder Checks into Task Graph, Lint Scope & Finalize Tests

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

Implements Spec §3 Module 4 (`issue:4eb8fe5cb5db`, AC 12–14). `check_task_graph.py` validates declared files, validation operands, and inter-task file overlaps; `lint_scope.py` accepts explicit `--path` operands before calling `run_lint_pass`; and `finalize_task.py` runs `check_fidelity(parse_task_files(...), changed_files)`. This task wires `<NNN>` validation and parallel same-directory collision detection into `check_task_graph.py`, blocks literal `<NNN>` in `lint_scope.py`, and adds end-to-end tests for `finalize_task`, `check_task_graph`, and `lint_scope`.

---

## Scope

**Ladder**: R2 · reuses `fidelity.py` helpers (`TASK-6804`), `check_graph` (`check_task_graph.py:608`), `lint_scope.main` (`lint_scope.py:97`), `finalize_task` (`finalize_task.py:684`) · est. 55 LOC

- In `packages/ai-parrot/src/parrot/sdd/scripts/check_task_graph.py`:
  - Import `has_path_placeholder`, `is_declared_path`, `validate_path_placeholder` from `parrot.flows.dev_loop.sdd_coder.fidelity`.
  - In `_check_validation_contract` (around line 395): if `has_path_placeholder(operand)`, emit an `error` finding (`validation-path-placeholder`) without touching `root / operand`; otherwise check `not candidate.exists() and not is_declared_path(operand, list(task.files))`.
  - In `_check_test_contract` (around line 515): if `has_path_placeholder(file_part)`, emit an `error` finding (`test-contract-placeholder`) without touching `root / file_part`; otherwise check `not (root / file_part).exists() and not is_declared_path(file_part, list(declared))`.
  - In `check_graph`:
    - For every task, check `validate_path_placeholder(path)` on every path in `task.files`; emit `Finding(level="error", code="invalid-path-placeholder", tasks=[tid], message=...)` on invalid placement (directory component or multiple `<NNN>`).
    - In the pairwise independent-task loop (`for i, a in enumerate(ids): for b in ids[i + 1 :]:`), when `a not in ancestors[b]` and `b not in ancestors[a]` and neither task is exclusive (`not (exclusive_semantics and (not tasks[a].parallel or not tasks[b].parallel))`), detect shared parent directories among valid `<NNN>` placeholders in `tasks[a].files` and `tasks[b].files` (excluding exact identical paths already reported as `file-overlap`) and emit `Finding(level="warning", code="parallel-placeholder-collision", tasks=[a, b], message=...)` advising the author to add `depends_on` or `parallel: false`.
- In `packages/ai-parrot/src/parrot/sdd/scripts/lint_scope.py`:
  - Import `has_path_placeholder` from `parrot.flows.dev_loop.sdd_coder.fidelity` inside `main()`.
  - Reject any explicit `--path` containing `<NNN>` with stderr `error: literal <NNN> placeholder path not allowed: <raw>` and exit code 2 before calling `run_lint_pass`.
- Add tests in:
  - `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_finalize_task.py` (concrete migration passes `finalize_task`; two migrations or wrong name fail).
  - `packages/ai-parrot/tests/sdd/test_lint_scope_contract.py` (`--path migrations/<NNN>_init.py` exits 2 without invoking `run_lint_pass`).
  - `packages/ai-parrot/tests/sdd/test_scripts_task_state.py` (`check_graph` flags `invalid-path-placeholder`, `validation-path-placeholder`, and `parallel-placeholder-collision` when independent parallel tasks share a placeholder directory, and stays quiet when serialized via `depends_on` or `parallel: false`).

**NOT in scope**: Core matcher (`TASK-6804`), engine/recovery (`TASK-6805`), complexity/antigravity (`TASK-6806`), docs (`TASK-6808`).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/scripts/check_task_graph.py` | MODIFY | Validate `<NNN>` placeholders, guard validation/test-contract operands, detect parallel same-dir `<NNN>` collision |
| `packages/ai-parrot/src/parrot/sdd/scripts/lint_scope.py` | MODIFY | Refuse literal `<NNN>` in explicit `--path` |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_finalize_task.py` | MODIFY | Verify `finalize_task` with `<NNN>` migration declarations |
| `packages/ai-parrot/tests/sdd/test_lint_scope_contract.py` | MODIFY | Verify `lint_scope` refuses literal `<NNN>` `--path` |
| `packages/ai-parrot/tests/sdd/test_scripts_task_state.py` | MODIFY | Verify `check_task_graph` `<NNN>` validation and parallel collision warning |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.flows.dev_loop.sdd_coder.fidelity import (  # verified: fidelity.py + TASK-6804
    has_path_placeholder,
    is_declared_path,
    validate_path_placeholder,
)
from parrot.sdd.scripts.check_task_graph import check_graph  # verified: packages/ai-parrot/src/parrot/sdd/scripts/check_task_graph.py:556
from parrot.sdd.scripts.lint_scope import main as lint_scope_main  # verified: packages/ai-parrot/src/parrot/sdd/scripts/lint_scope.py:30
from parrot.sdd.scripts.finalize_task import finalize_task  # verified: packages/ai-parrot/src/parrot/sdd/scripts/finalize_task.py:637
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/sdd/scripts/check_task_graph.py
def _check_validation_contract(tasks: dict[str, _Task], root: Path, required: bool, test_command: str | None) -> list[Finding]: ...  # line 305 (line 395 operand check)
def _check_test_contract(data: dict, root: Path, tasks: dict[str, _Task]) -> list[Finding]: ...  # line 409 (line 515 operand check)
def check_graph(index_path: Path, root: Path) -> GraphReport: ...  # line 556 (line 608 pairwise loop, line 685 protected check)

# packages/ai-parrot/src/parrot/sdd/scripts/lint_scope.py
def main(argv: list[str] | None = None) -> int: ...  # line 30 (line 97 safe_paths loop)
```

### Does NOT Exist
- ~~`check_task_graph.check_placeholders`~~ — keep placeholder checks inline inside `check_graph`, `_check_validation_contract`, and `_check_test_contract`.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/sdd/scripts/check_task_graph.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/scripts/lint_scope.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_finalize_task.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/sdd/test_lint_scope_contract.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/sdd/test_scripts_task_state.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/check_task_graph.py#_check_validation_contract",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/check_task_graph.py#_check_test_contract",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/check_task_graph.py#check_graph",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/lint_scope.py#main"
  ]
}
```

---

## Implementation Notes

### Pattern to Follow
- In `lint_scope.py`, keep imports lazy inside `main()` (the module docstring notes help/mounting must not load provider SDKs).
- In `check_task_graph.py`, compute placeholder parent directory using `PurePosixPath(path).parent.as_posix()` (e.g. `"migrations"` for `"migrations/<NNN>_a.sql"`). Only emit `parallel-placeholder-collision` when two tasks have no dependency path between them, neither is exclusive (`parallel: false` with `exclusive_semantics`), and they share a placeholder parent directory without already colliding on the exact same path.

### Key Constraints
- Never probe `root / operand` when `has_path_placeholder(operand)` is True.
- Keep `finalize_task.py` unchanged unless a bug is uncovered (it already delegates to `parse_task_files` and `check_fidelity`).

---

## Implementation Blueprint

### Steps (in order)
1. Update `_check_validation_contract`, `_check_test_contract`, and `check_graph` in `check_task_graph.py` — *why*: blocks invalid `<NNN>` placement and literal `<NNN>` test operands, resolves declared paths via `is_declared_path`, and warns on parallel same-directory migration collisions.
2. Reject literal `<NNN>` `--path` in `lint_scope.py` — *why*: ensures literal `<NNN>` can never reach `run_lint_pass` or `git ls-files`.
3. Add tests in `test_finalize_task.py`, `test_lint_scope_contract.py`, and `test_scripts_task_state.py` — *why*: verifies AC 12–14 end to end.

### `packages/ai-parrot/src/parrot/sdd/scripts/check_task_graph.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '                elif not candidate.exists() and operand not in task.files:' packages/ai-parrot/src/parrot/sdd/scripts/check_task_graph.py)
# AT line 395 (`_check_validation_contract`):
                # FILL IN: check `has_path_placeholder(operand)` BEFORE `candidate = root / operand` and emit error `validation-path-placeholder`;
                # otherwise replace `operand not in task.files` with `not is_declared_path(operand, list(task.files))` — bounded by AC 13.
```
```python
# occurrences: 1 (verified: grep -c '        elif not (root / file_part).exists() and file_part not in declared:' packages/ai-parrot/src/parrot/sdd/scripts/check_task_graph.py)
# AT line 515 (`_check_test_contract`):
        # FILL IN: check `has_path_placeholder(file_part)` BEFORE `(root / file_part).exists()` and emit error `test-contract-placeholder`;
        # otherwise replace `file_part not in declared` with `not is_declared_path(file_part, list(declared))` — bounded by AC 13.
```
```python
# occurrences: 1 (verified: grep -c '    for i, a in enumerate(ids):' packages/ai-parrot/src/parrot/sdd/scripts/check_task_graph.py)
# occurrences: 1 (verified: grep -c '        protected = [path for path in task.files if is_protected_agent_config(path)]' packages/ai-parrot/src/parrot/sdd/scripts/check_task_graph.py)
# INSIDE `check_graph` (verified: check_task_graph.py:608 and :685):
# FILL IN: (1) in pairwise loop, emit warning `parallel-placeholder-collision` for independent non-exclusive tasks sharing a valid <NNN> parent dir;
# (2) per task near line 685, emit error `invalid-path-placeholder` for any path where `validate_path_placeholder(path)` returns an error — bounded by AC 13.
```
**Why**: Catches bad placeholder syntax and parallel migration numbering races at task-graph validation time.

### `packages/ai-parrot/src/parrot/sdd/scripts/lint_scope.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '    for raw in paths:' packages/ai-parrot/src/parrot/sdd/scripts/lint_scope.py)
# INSIDE `for raw in paths:` (verified: lint_scope.py:97):
        if has_path_placeholder(raw):
            click.echo(f"error: literal <NNN> placeholder path not allowed: {raw}", err=True)
            return 2
```
**Why**: Guarantees literal `<NNN>` never reaches `run_lint_pass` or `git ls-files`.

### Test files (MODIFY)
```python
# packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_finalize_task.py:913 (occurrences: 1)
# packages/ai-parrot/tests/sdd/test_lint_scope_contract.py:227 (occurrences: 1)
# packages/ai-parrot/tests/sdd/test_scripts_task_state.py:47 (occurrences: 1)
# FILL IN: add focused tests covering finalize_task with <NNN>, lint_scope rejecting --path with <NNN>,
# and check_graph flagging invalid-path-placeholder, validation-path-placeholder, and parallel-placeholder-collision — bounded by AC 12–14.
```
**Why**: Locks in end-to-end coverage across all three script consumers.

### FILL IN checklist
- [ ] `check_task_graph.py::_check_validation_contract` & `_check_test_contract` — block literal `<NNN>` operands and use `is_declared_path`; bounded by AC 13
- [ ] `check_task_graph.py::check_graph` — emit `invalid-path-placeholder` error and `parallel-placeholder-collision` warning; bounded by AC 13
- [ ] `lint_scope.py::main` — exit 2 on literal `<NNN>` `--path`; bounded by AC 14
- [ ] `test_finalize_task.py`, `test_lint_scope_contract.py`, `test_scripts_task_state.py` — tests for AC 12–14

---

## Acceptance Criteria

- [ ] AC 12: `finalize_task` accepts a concrete migration matching `<NNN>` and refuses two migrations or wrong names.
- [ ] AC 13: `check_task_graph` flags `invalid-path-placeholder`, `validation-path-placeholder`, and `parallel-placeholder-collision`, and resolves declared files via `is_declared_path`.
- [ ] AC 14: `lint_scope.main` exits 2 on explicit `--path` containing `<NNN>`.
- [ ] All three validation commands pass with zero ruff errors.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_finalize_task.py -q`
- `pytest packages/ai-parrot/tests/sdd/test_lint_scope_contract.py -q`
- `pytest packages/ai-parrot/tests/sdd/test_scripts_task_state.py -q`

---

## Agent Instructions

1. Work in the feature worktree (`feat-FEAT-1085-fixgroup-7f66aefbd89a`).
2. Confirm `TASK-6804` is done before starting.
3. Implement edits in `check_task_graph.py`, `lint_scope.py`, and the three test files.
4. Run all three Validation Commands with `PYTHONPATH=packages/ai-parrot/src` and `ruff check`.
5. Commit only the five listed files.

---

## Completion Note


- Task: TASK-6807
- Feature: fixgroup-7f66aefbd89a
- Implementation SHA: 2735982088b46b860355c8cf9a724c79666b064c
- Closed at (UTC): 2026-12-23T16:49:52+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| host_deferred | packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py :: command=pytest packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py -q :: prerequisite=network access to pypi.org or PARROT_WHEEL_PATH |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: 193s · Tokens: 124859 total |
