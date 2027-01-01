# TASK-7013: Reject `<NNN>` on a MODIFY row in `check_task_graph`

**Feature**: FEAT-1107 — sdd-coder engine and SDD script fixes (ledger group 9)
**Spec**: `sdd/specs/sdd-coder-engine-fixes-9.spec.md`
**Status**: pending
**Priority**: medium
**Estimated effort**: S
**Depends-on**: none
**Assigned-to**: unassigned

## Context

`/sdd-task` documents that `<NNN>` is allowed on a CREATE target only, "never on a MODIFY target". Today
only the complexity collectors reject a MODIFY row with `<NNN>`; `parrot sdd task graph` (`check_graph`)
accepts it, so such a task reaches planning. This is the fourth entry point of the `<NNN>` creation rule
(ledger issue cited by TASK-7010), spec Module 4.

## Scope

**Ladder**: R6 · reuses `has_path_placeholder` (`check_task_graph.py:80` import) · est. 10 LOC

- In the per-task loop of `check_graph`, add an error finding `modify-path-placeholder` for a declared path
  that contains `<NNN>` and whose row is not CREATE.
- Extend the test helper `_graph` so a test can declare a MODIFY row.

**NOT in scope**: `validate_path_placeholder`, the complexity collectors, any other finding.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/scripts/check_task_graph.py` | MODIFY | new finding in `check_graph` |
| `packages/ai-parrot/tests/sdd/test_scripts_task_state.py` | MODIFY | helper option and test |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
# check_task_graph.py:80 — already imported, nothing to add:
from parrot.flows.dev_loop.sdd_coder.fidelity import has_path_placeholder, is_declared_path, validate_path_placeholder
```

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/sdd/scripts/check_task_graph.py:159` — the task model field `files: dict[str, bool]` maps **path → is CREATE** (filled by `parse_declared_files`, line 162: a row is CREATE when the text after the path matches `_CREATE`).
- `check_task_graph.py:1115-1126` — the loop this task extends:
  ```python
  for tid, task in tasks.items():
      for path in task.files:
          problem = validate_path_placeholder(path)
          if problem:
              add(
                  Finding(
                      level="error",
                      code="invalid-path-placeholder",
                      tasks=[tid],
                      message=f"{tid} declares {path}: {problem}",
                  )
              )
  ```
  `add` is the local collector closure and `Finding(level=, code=, tasks=, message=)` the local model.
- `packages/ai-parrot/tests/sdd/test_scripts_task_state.py:56` — `def _graph(tmp_path: Path, tasks: list[dict], header: dict | None = None) -> list:` writes every declared file as `| \`{path}\` | CREATE | x |` and returns `check_graph(index, tmp_path).findings`.

### Does NOT Exist

- A finding code `modify-path-placeholder` — this task creates it.
- `task.actions` / `task.modify_files` — the only per-file datum is the boolean in `task.files`.
- `validate_path_placeholder(path, action=)` — it takes the path only; do not change it.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/sdd/scripts/check_task_graph.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/sdd/test_scripts_task_state.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/check_task_graph.py#check_graph",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/check_task_graph.py#parse_declared_files"
  ]
}
```

## Implementation Blueprint

### MODIFY `packages/ai-parrot/src/parrot/sdd/scripts/check_task_graph.py`

```python
# anchor: `            problem = validate_path_placeholder(path)` (verified: check_task_graph.py:1117)
# occurrences: 1 (verified: grep -c)
# Change the loop header one line above from `for path in task.files:` to iterate with the flag, and add
# the new finding after the existing `if problem:` block (same indentation as `if problem:`):
        for path, is_create in task.files.items():
            problem = validate_path_placeholder(path)
            if problem:
                ...  # existing block, unchanged
            if has_path_placeholder(path) and not is_create:
                add(
                    Finding(
                        level="error",
                        code="modify-path-placeholder",
                        tasks=[tid],
                        message=f"{tid} declares {path} on a row that is not CREATE: <NNN> names a file to create",
                    )
                )
```

**Why**: the line `protected = [path for path in task.files if ...]` right below iterates the dict keys and
keeps working; only the first inner loop needs the flag.

### MODIFY `packages/ai-parrot/tests/sdd/test_scripts_task_state.py`

```python
# 1. In `_graph`, replace the `rows = ...` line with (a task may now pass "action"):
        action = task.get("action", "CREATE")
        rows = "\n".join(f"| `{path}` | {action} | x |" for path in task["files"])

# 2. After `test_graph_flags_invalid_placeholder` add:
@pytest.mark.parametrize(("action", "codes"), [("MODIFY", ["modify-path-placeholder"]), ("CREATE", [])])
def test_graph_flags_modify_placeholder(tmp_path: Path, action: str, codes: list[str]) -> None:
    """FEAT-1107 AC4: `<NNN>` is a CREATE-only token."""
    findings = _graph(tmp_path, [{"id": "TASK-1", "files": ["migrations/<NNN>_init.sql"], "action": action}])

    assert [f.code for f in findings if f.code == "modify-path-placeholder"] == codes
    assert all(f.level == "error" for f in findings if f.code == "modify-path-placeholder")
```

### Steps (in order)

1. Change the loop and add the finding.
2. Extend `_graph`, add the test, run the Validation Commands.

### FILL IN checklist

- [ ] None — the change is mechanical. If `_CREATE` does not match the literal `CREATE` row the helper
  writes, read `check_task_graph.py` near line 150 and use the action text it recognises — bounded by AC4.

## Acceptance Criteria

Covers: AC4

- [ ] `check_graph` reports an error `modify-path-placeholder` for a MODIFY row containing `<NNN>`.
- [ ] A CREATE row with `<NNN>` produces no such finding.
- [ ] `ruff check` is clean on both files.

## Validation Commands

- `pytest packages/ai-parrot/tests/sdd/test_scripts_task_state.py -q`
- `pytest tests/sdd_scripts/test_check_task_graph.py -q`

## Test Specification

| Test | File | Asserts |
|---|---|---|
| `test_graph_flags_modify_placeholder` | `test_scripts_task_state.py` | finding for MODIFY, none for CREATE |

## Agent Instructions

Run tests with `PYTHONPATH=packages/ai-parrot/src`. Touch only the two listed files.

## Completion Note

*(filled at close)*
