# TASK-7022: Validate the index before `close_task` moves the task file

**Feature**: FEAT-1107 — sdd-coder engine and SDD script fixes (ledger group 9)
**Spec**: `sdd/specs/sdd-coder-engine-fixes-9.spec.md`
**Status**: pending
**Priority**: medium
**Estimated effort**: S
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:c4229e32d2e9`

## Context

`close_task.main` runs `git mv sdd/tasks/active/… sdd/tasks/completed/…`, rewrites the task header and only
then calls `update_index`, which raises `ValueError` for invalid JSON, a missing task list or an unsupported
`acceptance_contract`. The command then exits 5 with the file already moved and the index unchanged — a
half-closed task. Spec Module 13.

## Scope

**Ladder**: R7 · reuses `update_index` (`close_task.py:71`) · est. 15 LOC

- Extract the read-and-validate part of `update_index` into `load_index(index) -> dict`.
- `main` calls `load_index` before it creates `completed/` or moves anything, and exits 5 on `ValueError`.

**NOT in scope**: `_close_brief_task` (brief indexes), the exit codes, the messages, the ledger emission,
the decision which index is a required feature (TASK-7024 replaces that expression later).

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/scripts/close_task.py` | MODIFY | `load_index`; early validation in `main` |
| `packages/ai-parrot/tests/sdd/test_scripts_shell_port.py` | MODIFY | assert nothing moved on exit 5 |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

No new import. `close_task.py` is **stdlib-only** (`json`, `os`, `re`, `shutil`, `subprocess`, `sys`,
`tempfile`, `Sequence`, `datetime`, `Path`) and must stay so.

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/sdd/scripts/close_task.py:71` — `def update_index(index: Path, task_id: str, verification: str, completed_file: str, now: str) -> None:`; its first statements are the validation to extract:
  ```python
  try:
      data = json.loads(index.read_text(encoding="utf-8"))
  except (ValueError, OSError) as exc:
      raise ValueError(f"invalid index JSON: {exc}") from exc
  tasks = data.get("tasks") if isinstance(data, dict) else None
  if not isinstance(tasks, list) or not all(isinstance(t, dict) for t in tasks):
      raise ValueError("index has no iterable task list")
  ordinary = data.get("type") == "feature" and index.parent.name != "briefs"
  if ordinary and "acceptance_contract" in data and data["acceptance_contract"] != "required":
      raise ValueError("unsupported acceptance_contract")
  defer_stamp = ordinary and data.get("acceptance_contract") == "required"
  ```
- `close_task.py:211` — `def main(argv: Sequence[str] | None = None) -> int:`. Relevant order today: resolve `repo_root`; compute `index = repo_root / index_rel`; brief fallback `if not index.is_file() and (repo_root / brief_index_rel).is_file(): return _close_brief_task(...)`; `completed_dir.mkdir(parents=True, exist_ok=True)` (line 236); move loop; later
  ```python
  if index.is_file() and basename_md:
      try:
          update_index(index, task_id, verification, f"{COMPLETED_DIR}/{basename_md}", now)
      except ValueError as exc:
          _err(f"jq: error: {exc}")
          return 5
  ```
- `_err(message: str) -> None` / `_out(message: str) -> None` — the module's stderr/stdout writers.
- Tests: `packages/ai-parrot/tests/sdd/test_scripts_shell_port.py` — fixture `repo: Path` (a git repo with `sdd/tasks/index/demo.json` and `sdd/tasks/active/TASK-9001-demo.md`), runner `_module("close_task", repo, "TASK-9001", "demo")` → `CompletedProcess`; existing `test_close_invalid_index_exits_5` (line 100).

### Does NOT Exist

- `close_task.load_index` / `close_task.validate_index` — this task creates `load_index`.
- A rollback of the move — the fix validates first; it never moves files back.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/sdd/scripts/close_task.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/sdd/test_scripts_shell_port.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/close_task.py#update_index",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/close_task.py#main"
  ]
}
```

## Implementation Blueprint

### MODIFY `packages/ai-parrot/src/parrot/sdd/scripts/close_task.py`

```python
# 1. BEFORE `def update_index(` (verified: close_task.py:71, occurrences: 1) insert:
def load_index(index: Path) -> dict[str, object]:
    """Read and validate a per-spec index before anything is moved or rewritten.

    Raises:
        ValueError: when the index is invalid or an ordinary feature has an unsupported acceptance policy.
    """
    try:
        data = json.loads(index.read_text(encoding="utf-8"))
    except (ValueError, OSError) as exc:
        raise ValueError(f"invalid index JSON: {exc}") from exc
    tasks = data.get("tasks") if isinstance(data, dict) else None
    if not isinstance(tasks, list) or not all(isinstance(t, dict) for t in tasks):
        raise ValueError("index has no iterable task list")
    ordinary = data.get("type") == "feature" and index.parent.name != "briefs"
    if ordinary and "acceptance_contract" in data and data["acceptance_contract"] != "required":
        raise ValueError("unsupported acceptance_contract")
    return data

# 2. update_index: replace the extracted statements with
    data = load_index(index)
    tasks = data["tasks"]
    ordinary = data.get("type") == "feature" and index.parent.name != "briefs"
    defer_stamp = ordinary and data.get("acceptance_contract") == "required"
#    (the rest of the function is unchanged; keep its docstring)

# 3. main: BEFORE the anchor `    completed_dir.mkdir(parents=True, exist_ok=True)`
#    (verified: close_task.py:236, occurrences: 1 — the brief function has its own; use the one in `main`,
#    the line after the `return _close_brief_task(...)` statement) insert:
    if index.is_file():
        try:
            load_index(index)
        except ValueError as exc:
            _err(f"jq: error: {exc}")
            return 5
```

**Why**: the same message and exit code as today, produced before any side effect. The later `try/except`
around `update_index` stays as a second line of defence (the file could change in between).

### MODIFY `packages/ai-parrot/tests/sdd/test_scripts_shell_port.py`

```python
# Replace test_close_invalid_index_exits_5 with a parametrized version:
@pytest.mark.parametrize(
    "content",
    ['{"tasks": null}', "{not json", '{"type": "feature", "acceptance_contract": "optional", "tasks": []}'],
)
def test_close_invalid_index_exits_5(repo: Path, content: str) -> None:
    """FEAT-1107 AC17: an index that cannot be updated is rejected before the task file moves."""
    (repo / "sdd/tasks/index/demo.json").write_text(content, encoding="utf-8")

    result = _module("close_task", repo, "TASK-9001", "demo")

    assert result.returncode == 5
    assert (repo / "sdd/tasks/active/TASK-9001-demo.md").is_file()
    assert not (repo / "sdd/tasks/completed/TASK-9001-demo.md").exists()
    staged = subprocess.run(
        ["git", "diff", "--cached", "--name-only"], cwd=repo, capture_output=True, text=True, check=True
    ).stdout
    assert staged.strip() == ""
```

### Steps (in order)

1. Update the test; run it — the new assertions fail before the fix.
2. Apply the three source edits; run the Validation Commands.

### FILL IN checklist

- [ ] `subprocess` import in the test file: add `import subprocess` only if the module does not import it
  already; if the file has its own git helper, use that instead — bounded by AC17 ("nothing staged").
- [ ] If the `repo` fixture leaves something staged on purpose, compare the staged list before and after the
  command instead of asserting it is empty.

## Acceptance Criteria

Covers: AC17

- [ ] `parrot sdd task close` exits 5 on an invalid index with the task file still in `active/`, no twin in `completed/`, nothing newly staged.
- [ ] A valid index closes exactly as before (every other test of the file passes).
- [ ] `close_task.py` still imports the standard library only.

## Validation Commands

- `pytest packages/ai-parrot/tests/sdd/test_scripts_shell_port.py -q`

## Test Specification

| Test | File | Asserts |
|---|---|---|
| `test_close_invalid_index_exits_5` (3 cases) | `test_scripts_shell_port.py` | exit 5 and no side effect |

## Agent Instructions

Run tests with `PYTHONPATH=packages/ai-parrot/src`. Touch only the two listed files.

## Completion Note

*(filled at close)*
