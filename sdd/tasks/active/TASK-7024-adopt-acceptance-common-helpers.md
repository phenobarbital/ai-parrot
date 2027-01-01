# TASK-7024: Use the shared acceptance helpers in converge, task graph, close and status

**Feature**: FEAT-1107 — sdd-coder engine and SDD script fixes (ledger group 9)
**Spec**: `sdd/specs/sdd-coder-engine-fixes-9.spec.md`
**Status**: pending
**Priority**: medium
**Estimated effort**: M
**Depends-on**: TASK-7013, TASK-7021, TASK-7022, TASK-7023
**Assigned-to**: unassigned
**Discovered-from**: `issue:f0276f2615af`

## Context

TASK-7023 created `parrot/sdd/scripts/acceptance_common.py`. This task makes the four acceptance scripts
use it, so one rule decides each of the four duplicated things named by the ledger issue (spec Module 14):

1. strict JSON loading — `converge._json`, `check_task_graph._read_graph_index`;
2. path containment — `converge._relative`/`_contained`, `check_task_graph._contained_path`;
3. "required feature" — `check_task_graph.check_acceptance`, `close_task`, `worktree_status.reconcile_feature`
   (today an index with `acceptance_contract` and no `type` is required to the graph but `close_task` stamps it);
4. masking — `check_task_graph._covers_line` redoes `check_spec_criteria._mask`.

## Scope

**Ladder**: R7 · reuses `_mask` (`check_spec_criteria.py:94`) and `acceptance_common` (TASK-7023) · est. 30 LOC changed

- Replace the bodies of the local helpers with calls to the shared ones; keep the local **names, signatures
  and error types** so their callers and tests do not move.
- Behaviour changes, all on the fail-closed side: `check_task_graph` now also refuses a padded path, a path
  with `:` and a path with an empty or `.` part; `close_task` defers the header stamp for an index that
  carries `acceptance_contract: required` without `type`, and rejects an unsupported `acceptance_contract`
  on such an index; `worktree_status` no longer reports that index closed before it is stamped.

**NOT in scope**: `acceptance_common.py` itself; `acceptance_actions.py`; `check_spec_criteria.py`;
`finalize_task.py`; any message text shown to the user.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/scripts/converge.py` | MODIFY | `_json`, `_relative`, `_contained` delegate |
| `packages/ai-parrot/src/parrot/sdd/scripts/check_task_graph.py` | MODIFY | `_contained_path`, `_read_graph_index`, `check_acceptance`, `_covers_line` delegate |
| `packages/ai-parrot/src/parrot/sdd/scripts/close_task.py` | MODIFY | `acceptance_policy` in `load_index` / `update_index` |
| `packages/ai-parrot/src/parrot/sdd/scripts/worktree_status.py` | MODIFY | `acceptance_policy` in `reconcile_feature` |
| `packages/ai-parrot/tests/sdd/test_acceptance_coverage.py` | MODIFY | adoption tests |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
# created by TASK-7023:
from parrot.sdd.scripts.acceptance_common import (
    StrictJsonError, acceptance_policy, contained_path, is_portable_relative, strict_json_loads,
)
# check_task_graph.py:82 today — add `_mask` to this import:
from parrot.sdd.scripts.check_spec_criteria import CriteriaReport, canonical_id, parse_criteria
# check_task_graph.py:83 today (may become unused):
from parrot.sdd.scripts.check_spec_ladder import _mask_fences
# test_acceptance_coverage.py:14-15 today:
from parrot.sdd.scripts.close_task import update_index
from parrot.sdd.scripts.worktree_status import reconcile_feature
```

### Existing Signatures to Use

- `acceptance_common` (TASK-7023): `strict_json_loads(raw: str) -> object` (raises `StrictJsonError`, a `ValueError`, with messages `"Repeated JSON key."` / `"Nonfinite JSON number."`); `is_portable_relative(value: str) -> bool`; `contained_path(root: Path, raw: object) -> Path` (raises `ValueError`); `acceptance_policy(data, index_path: Path | None = None) -> str` returning `"skipped" | "legacy" | "required" | "invalid"`.
- `packages/ai-parrot/src/parrot/sdd/scripts/converge.py`: `class _InvalidInput(ValueError)` (line 40), `_require(condition: bool, message: str) -> None` (line 44, raises `_InvalidInput`), `_relative(value: str) -> bool` (line 55), `_json(raw: str) -> object` (line 265; callers at lines 331, 755, 787), `_contained(root: Path, value: object) -> Path` (line 314; its two `_require` messages are `"Unsafe repository path."` and `"Repository path escapes the worktree."`).
- `packages/ai-parrot/src/parrot/sdd/scripts/check_task_graph.py`: `_contained_path(root: Path, raw: object) -> Path` (line 208, raises `ValueError`; callers at 226, 232, 828, 858, 874); `_read_graph_index(index_path: Path, root: Path) -> dict[str, object]` (line 647: nested `unique_keys` / `finite_number`, then `json.loads(resolved.read_text(encoding="utf-8"), object_pairs_hook=..., parse_float=..., parse_constant=...)`, then the `isinstance(data, dict)` and "inside the worktree" checks); `_covers_line(task_md: str)` (line 704) whose first statement is `prose = _COMMENT.sub(lambda match: "\n" * match[0].count("\n"), _mask_fences(task_md))`; `check_acceptance` (line 771):
  ```python
  if index_path.parent.name == "briefs" or data.get("type") in ("brief", "hotfix"):
      return CoverageReport(policy="skipped")

  required = "acceptance_contract" in data
  if required and data["acceptance_contract"] != "required":
      return CoverageReport(policy="invalid", findings=[...])
  report = CoverageReport(policy="required" if required else "legacy")
  ```
- `packages/ai-parrot/src/parrot/sdd/scripts/check_spec_criteria.py:94` — `def _mask(spec_md: str) -> str:` (normalizes line breaks, blanks fenced examples and HTML comments, keeps physical line numbers).
- `packages/ai-parrot/src/parrot/sdd/scripts/close_task.py` after TASK-7022: `load_index(index: Path) -> dict[str, object]` contains `ordinary = data.get("type") == "feature" and index.parent.name != "briefs"` and the `unsupported acceptance_contract` check; `update_index` contains `ordinary = ...` and `defer_stamp = ordinary and data.get("acceptance_contract") == "required"`.
- `packages/ai-parrot/src/parrot/sdd/scripts/worktree_status.py:542` (in `reconcile_feature(dev_index: dict | None, report: WorktreeReport | None) -> ReconciledFeature`): `required = dev_index.get("type") == "feature" and dev_index.get("acceptance_contract") == "required"`.

### Does NOT Exist

- `acceptance_common.mask` — masking stays in `check_spec_criteria._mask`.
- `acceptance_common.read_index` — reading the file and the "inside the worktree" check stay in `_read_graph_index`.
- `converge.check_acceptance` — converge imports `check_acceptance` from `check_task_graph`; it has no policy code of its own.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/sdd/scripts/converge.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/sdd/scripts/check_task_graph.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/sdd/scripts/close_task.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/sdd/scripts/worktree_status.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/sdd/test_acceptance_coverage.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/converge.py#_json",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/converge.py#_contained",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/check_task_graph.py#_contained_path",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/check_task_graph.py#_read_graph_index",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/check_task_graph.py#check_acceptance",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/check_task_graph.py#_covers_line",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/check_spec_criteria.py#_mask",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/close_task.py#update_index",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/worktree_status.py#reconcile_feature"
  ]
}
```

## Implementation Blueprint

### MODIFY `packages/ai-parrot/src/parrot/sdd/scripts/converge.py`

```python
from parrot.sdd.scripts.acceptance_common import (
    StrictJsonError, contained_path, is_portable_relative, strict_json_loads,
)

def _relative(value: str) -> bool:
    """Recognize a literal, portable repository-relative path."""
    return is_portable_relative(value)

def _json(raw: str) -> object:
    """Read JSON without duplicate keys or nonfinite numbers."""
    try:
        return strict_json_loads(raw)
    except StrictJsonError as error:
        raise _InvalidInput(str(error)) from None

def _contained(root: Path, value: object) -> Path:
    """Resolve a declared path and reject traversal and symlink escapes."""
    _require(isinstance(value, str) and _relative(value), "Unsafe repository path.")
    try:
        return contained_path(root, value)
    except ValueError:
        raise _InvalidInput("Repository path escapes the worktree.") from None
```

**Why**: `_InvalidInput` is what the callers catch to build a safe diagnostic, so the local wrappers keep
that type and those two messages.

### MODIFY `packages/ai-parrot/src/parrot/sdd/scripts/check_task_graph.py`

```python
from parrot.sdd.scripts.acceptance_common import acceptance_policy, contained_path, strict_json_loads
from parrot.sdd.scripts.check_spec_criteria import CriteriaReport, _mask, canonical_id, parse_criteria

def _contained_path(root: Path, raw: object) -> Path:
    """Resolve a repository-relative path without accepting traversal or escaping symlinks."""
    return contained_path(root, raw)

# _read_graph_index: delete the two nested functions and replace the json.loads(...) call with
    data = strict_json_loads(resolved.read_text(encoding="utf-8"))
# (keep the docstring, the `resolved`/is_file check and the two checks after the load)

# _covers_line: first statement becomes
    prose = _mask(task_md)

# check_acceptance: replace the quoted block with
    policy = acceptance_policy(data, index_path)
    if policy == "skipped":
        return CoverageReport(policy="skipped")
    required = policy != "legacy"
    if policy == "invalid":
        return CoverageReport(policy="invalid", findings=[...])   # the existing Finding, unchanged
    report = CoverageReport(policy="required" if required else "legacy")
```

After the edit run `ruff check` on the file and delete only what it reports unused (likely the module
constant `_COMMENT`, and the `_mask_fences` import if nothing else uses it — `grep -n` first).

### MODIFY `packages/ai-parrot/src/parrot/sdd/scripts/close_task.py`

```python
from parrot.sdd.scripts.acceptance_common import acceptance_policy   # stdlib-only module

# load_index: replace the `ordinary = ...` line and the `if ordinary and "acceptance_contract" in data ...` check with
    if acceptance_policy(data, index) == "invalid":
        raise ValueError("unsupported acceptance_contract")
# update_index: replace the `ordinary = ...` and `defer_stamp = ...` lines with
    defer_stamp = acceptance_policy(data, index) == "required"
```

### MODIFY `packages/ai-parrot/src/parrot/sdd/scripts/worktree_status.py`

```python
from parrot.sdd.scripts.acceptance_common import acceptance_policy
# anchor: `    required = dev_index.get("type") == "feature" and dev_index.get("acceptance_contract") == "required"`
# (verified: worktree_status.py:542, occurrences: 1) becomes
    required = acceptance_policy(dev_index) == "required"
```

### MODIFY `packages/ai-parrot/tests/sdd/test_acceptance_coverage.py`

```python
def test_scripts_share_the_acceptance_helpers() -> None:
    """FEAT-1107 AC18: each rule has one implementation."""
    from parrot.sdd.scripts import acceptance_common, check_task_graph, close_task, converge, worktree_status

    assert check_task_graph.acceptance_policy is acceptance_common.acceptance_policy
    assert close_task.acceptance_policy is acceptance_common.acceptance_policy
    assert worktree_status.acceptance_policy is acceptance_common.acceptance_policy
    assert check_task_graph.strict_json_loads is acceptance_common.strict_json_loads
    assert converge.strict_json_loads is acceptance_common.strict_json_loads
    assert check_task_graph.contained_path is acceptance_common.contained_path
    assert converge.contained_path is acceptance_common.contained_path
    assert check_task_graph._mask is __import__("parrot.sdd.scripts.check_spec_criteria", fromlist=["_mask"])._mask


def test_close_defers_stamp_without_type(tmp_path: Path) -> None:
    """FEAT-1107 AC18: a contract index without `type` is a required feature for close and status too."""
    index = tmp_path / "sdd" / "tasks" / "index" / "demo.json"
    index.parent.mkdir(parents=True)
    data = {
        "feature": "demo",
        "acceptance_contract": "required",
        "completed_at": None,
        "tasks": [{"id": "TASK-1", "status": "in-progress", "completed_at": None, "file": "a.md"}],
    }
    index.write_text(json.dumps(data), encoding="utf-8")

    update_index(index, "TASK-1", "verified", "sdd/tasks/completed/TASK-1-demo.md", "2026-05-01T11:00:00+00:00")

    closed = json.loads(index.read_text(encoding="utf-8"))
    assert closed["tasks"][0]["status"] == "done"
    assert closed["completed_at"] is None
    assert reconcile_feature(closed, None).dev_closed is False
```

### Steps (in order)

1. `converge.py`; run `test_converge.py`. 2. `check_task_graph.py`; run its three test files.
3. `close_task.py`, `worktree_status.py`. 4. The two tests. 5. `ruff check` on the four source files.

### FILL IN checklist

- [ ] An existing test that asserts the old looser graph path rule (a path with `:` or a padded path
  accepted) must be changed to expect the refusal only if it lives in `test_acceptance_coverage.py`; if it
  lives in another file, keep the source change, do not edit that file and record the test name in the
  Completion Note — bounded by AC18 and spec §8 (stricter union).
- [ ] An existing test that matches the old message `expected a repository-relative path without traversal`:
  the shared function raises `expected a repository-relative path` for every unsafe spelling; handle as above.
- [ ] If `worktree_status.py` is also exposed through `scripts/sdd/worktree_status.py`, do not edit that
  wrapper; only the module under `packages/ai-parrot/src` changes.

## Acceptance Criteria

Covers: AC18

- [ ] The four scripts call `acceptance_common` for strict JSON, path containment and the policy; `_covers_line` masks with `check_spec_criteria._mask`.
- [ ] `close_task` leaves the header `completed_at` null for an index with `acceptance_contract: required` and no `type`; `reconcile_feature` does not report it closed.
- [ ] `parrot sdd task graph sdd/tasks/index/sdd-coder-engine-fixes-9.json` still exits 0 on this feature's own index.
- [ ] `ruff check` is clean on the four source files; `close_task.py` imports no third-party package.

## Validation Commands

- `pytest packages/ai-parrot/tests/sdd/test_acceptance_coverage.py -q`
- `pytest packages/ai-parrot/tests/sdd/test_converge.py -q`
- `pytest packages/ai-parrot/tests/sdd/test_scripts_task_state.py -q`
- `pytest packages/ai-parrot/tests/sdd/test_scripts_shell_port.py -q`
- `pytest tests/sdd_scripts/test_check_task_graph.py -q`
- `pytest tests/sdd_scripts/test_worktree_status.py -q`

## Test Specification

| Test | File | Asserts |
|---|---|---|
| `test_scripts_share_the_acceptance_helpers` | `test_acceptance_coverage.py` | one implementation per rule |
| `test_close_defers_stamp_without_type` | `test_acceptance_coverage.py` | close and status agree with the graph |

## Agent Instructions

Run tests with `PYTHONPATH=packages/ai-parrot/src`. Touch only the five listed files. Keep every local
helper name and signature.

## Completion Note

*(filled at close)*
