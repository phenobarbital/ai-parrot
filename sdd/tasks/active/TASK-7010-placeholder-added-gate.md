# TASK-7010: Require git status A for `<NNN>` matches at the merge gate

**Feature**: FEAT-1107 — sdd-coder engine and SDD script fixes (ledger group 9)
**Spec**: `sdd/specs/sdd-coder-engine-fixes-9.spec.md`
**Status**: pending
**Priority**: high
**Estimated effort**: S
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:9b209f70f750`

## Context

A `<NNN>` declaration is documented as CREATE only, but `check_fidelity` compares names only:
`check_fidelity(["migrations/<NNN>_init.sql"], ["migrations/001_init.sql"]).ok` is `True` even when
`001_init.sql` already existed and the delivery modified or deleted it. This task implements spec
Module 1: the fidelity function learns which changed paths git reports as **added**, and the merge
gate (`SddCoderEngine._consolidate`) passes that set. TASK-7011 (finalize), TASK-7012 (remote bridge)
and TASK-7013 (task graph) close the other three entry points of the same ledger issue.

## Scope

**Ladder**: R7 · reuses `match_declared_paths` (`fidelity.py:129`) · est. 30 LOC

- `check_fidelity` gains the keyword `added: Optional[Collection[str]] = None`.
- `FidelityReport` gains `placeholder_not_added: List[str]`.
- `_consolidate` computes the added paths with one extra `git diff` and passes them.
- New private helper `_placeholder_note` in `engine.py` for the diagnostic.

**NOT in scope**: `finalize_task.py`, the Antigravity bridge, `check_task_graph.py`; the other callers
of `check_fidelity` (`engine.py` recovery review, `inspection.py`) — they keep calling it without `added`;
rename handling; any change to `match_declared_paths`.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/fidelity.py` | MODIFY | `added` keyword and `placeholder_not_added` field |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` | MODIFY | `_placeholder_note`; pass `added` in `_consolidate` |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_fidelity.py` | MODIFY | unit test of the new keyword |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py` | MODIFY | merge-gate regression test |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
# fidelity.py already has (line 9) — extend this line with Collection:
from typing import Dict, List, Optional, Sequence, Tuple
# engine.py already imports (line 99, multi-line): check_fidelity, is_declared_path, is_protected_sdd_path,
# match_declared_paths, parse_task_files, partition_declared_paths, validate_path_placeholder
# test_fidelity.py already imports check_fidelity (line 6, multi-line)
# test_engine_plan_merge.py already imports SddCoderEngine, RosterConfig, RosterSeat, Path
```

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/fidelity.py:129` — `def match_declared_paths(expected: Sequence[str], candidates: Sequence[str]) -> Dict[str, str]:` returns `{candidate: declaration}`.
- `fidelity.py` — `def has_path_placeholder(path: str) -> bool` (module-level, defined above `matches_declared_path`).
- `fidelity.py:196` — `class FidelityReport(BaseModel)` with fields `ok, expected, changed, unexpected, sdd_touched, host_protected`.
- `fidelity.py:234` — `def check_fidelity(expected: List[str], changed: List[str]) -> FidelityReport:`.
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:355` — `async def _git(*args: str, cwd: str) -> Tuple[int, str, str]:` returns `(rc, stdout, stderr)`.
- `engine.py:404` — `def _protected_note(paths: List[str]) -> str:`.
- `engine.py:5371` (inside `SddCoderEngine._consolidate`) — `report = check_fidelity(expected, changed + moved_away)`; the local names `diff_base`, `branch`, `changed`, `moved_away`, `ctx` exist at that point.
- Test helpers in `test_engine_plan_merge.py`: `_git(*args, cwd)` (line 18), `_write_and_commit(worktree, filename, content, message)` (line 26), `_declare_for_task_0002(worktree, *rows)` (line 1080); fixtures `git_sandbox_feature`, `noop_probe`.

### Does NOT Exist

- `FidelityReport.placeholder_not_added`, `check_fidelity(..., added=)`, `engine._placeholder_note` — this task creates them.
- `fidelity.added_paths()` / `fidelity.git_added()` — fidelity.py never runs git for this; the caller supplies the set.
- `TaskResult.placeholder_not_added` — the refused paths travel in the existing `unexpected_files` and `diagnostics`.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/fidelity.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_fidelity.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/fidelity.py#check_fidelity",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/fidelity.py#FidelityReport",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/fidelity.py#match_declared_paths",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._consolidate",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#_protected_note"
  ]
}
```

## Implementation Blueprint

### MODIFY `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/fidelity.py`

```python
# 1. line 9 — add Collection to the typing import:
from typing import Collection, Dict, List, Optional, Sequence, Tuple

# 2. class FidelityReport — add one field after `host_protected`:
    placeholder_not_added: List[str] = Field(default_factory=list)

# 3. replace the signature and the first two body lines of check_fidelity.
# anchor: `    matched = match_declared_paths(expected, changed)` (verified: fidelity.py:247)
# occurrences: 1 (verified: grep -c)
def check_fidelity(
    expected: List[str], changed: List[str], *, added: Optional[Collection[str]] = None
) -> FidelityReport:
    """<keep the existing docstring and append:>

    When ``added`` is given it holds the changed paths git reports with status ``A``. A changed path that
    a ``<NNN>`` declaration matched and that is not in ``added`` already existed: it is listed in
    ``placeholder_not_added`` and in ``unexpected``. ``added=None`` keeps the name-only check.
    """
    matched = match_declared_paths(expected, changed)
    placeholder_not_added = (
        []
        if added is None
        else [p for p in changed if p in matched and has_path_placeholder(matched[p]) and p not in added]
    )
    unexpected = [p for p in changed if p not in matched or p in placeholder_not_added]
    # sdd_touched / host_protected lines stay as they are
    # in the returned FidelityReport(...) add: placeholder_not_added=placeholder_not_added,
```

**Why**: putting the refused paths in `unexpected` makes `ok` false and makes every existing caller that
reports `unexpected` show them, with no change to those callers.

### MODIFY `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py`

```python
# 1. AFTER the function `_protected_note` (anchor `def _protected_note(paths: List[str]) -> str:`,
#    verified: engine.py:404, occurrences: 1) insert:
def _placeholder_note(paths: List[str]) -> str:
    """Diagnostic naming changed paths a ``<NNN>`` declaration matched although they already existed; "" when none."""
    if not paths:
        return ""
    return (
        "placeholder_not_added: a <NNN> declaration authorizes only a file the delivery adds; already present: "
        + ", ".join(paths)
        + ".\n"
    )

# 2. In _consolidate replace the anchor line
#    `        report = check_fidelity(expected, changed + moved_away)` (verified: engine.py:5371, occurrences: 1) with:
        rc_added, added_out, _err = await _git(
            "diff", "--name-only", "--no-renames", "--diff-filter=A", f"{diff_base}..{branch}", cwd=ctx.worktree
        )
        # A failed listing yields an empty set: placeholder matches are then refused (fail closed).
        added = {p for p in added_out.splitlines() if p.strip()} if rc_added == 0 else set()
        report = check_fidelity(expected, changed + moved_away, added=added)

# 3. Three lines below, in the `if not report.ok:` TaskResult, change
#        diagnostics=_protected_note(report.host_protected),
#    to
                diagnostics=_protected_note(report.host_protected) + _placeholder_note(report.placeholder_not_added),
```

**Why**: `--no-renames` makes a renamed file count as added under its new name, the same view the two
lines above already use for `moved_away`. The listing runs against `ctx.worktree` like its neighbours.

### MODIFY `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_fidelity.py`

Append after `test_check_fidelity_unicode_digits_rejected` (anchor `def test_check_fidelity_unicode_digits_rejected():`, occurrences: 1):

```python
def test_check_fidelity_placeholder_requires_added():
    """FEAT-1107 AC1: with `added`, a `<NNN>` match must be a file the delivery adds."""
    expected = ["migrations/<NNN>_init.sql", "pkg/a.py"]
    changed = ["migrations/001_init.sql", "pkg/a.py"]
    assert check_fidelity(expected, changed).ok
    assert check_fidelity(expected, changed, added={"migrations/001_init.sql"}).ok
    report = check_fidelity(expected, changed, added=set())
    assert not report.ok
    assert report.placeholder_not_added == ["migrations/001_init.sql"]
    assert report.unexpected == ["migrations/001_init.sql"]
```

### MODIFY `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py`

Insert after the function `test_engine_rejects_two_migrations_for_one_placeholder` (anchor `async def test_engine_rejects_two_migrations_for_one_placeholder(git_sandbox_feature, noop_probe):`, occurrences: 1). Copy the engine construction from that test.

```python
async def test_engine_refuses_placeholder_match_on_existing_migration(git_sandbox_feature, noop_probe):
    """FEAT-1107 AC1: `<NNN>` never authorizes changing a migration that already exists."""
    worktree, _feature_branch, base_path, _index_path = git_sandbox_feature
    await _write_and_commit(worktree, "migrations/001_init.sql", "create table t (id int);\n", "existing migration")
    await _declare_for_task_0002(worktree, "| `migrations/<NNN>_init.sql` | CREATE | numbered migration |")
    engine = ...  # FILL IN: same SddCoderEngine(...) call as the test above
    ctx = await engine._resolve_feature("demo", str(worktree))
    manager = engine._manager_for(ctx, "TASK-0002", 1)
    path = Path(await manager.create("TASK-0002.a1"))
    (path / "migrations" / "001_init.sql").write_text("drop table t;\n")

    result = await engine.merge("demo", str(worktree), "TASK-0002")

    assert result.outcome == "fidelity_violation", (result.outcome, result.diagnostics)
    assert "migrations/001_init.sql" in result.unexpected_files
    assert "placeholder_not_added" in result.diagnostics
    assert (worktree / "migrations" / "001_init.sql").read_text() == "create table t (id int);\n"
```

### Steps (in order)

1. Edit `fidelity.py` (import, field, function) — the engine change needs the keyword.
2. Edit `engine.py` (helper, call site, diagnostic).
3. Add both tests; run the Validation Commands.
4. `test_engine_commit_and_merge_placeholder_migration` must still pass unchanged: a newly added migration merges.

### FILL IN checklist

- [ ] Engine construction in the new merge test — bounded by: identical to the neighbouring test.
- [ ] If the merge is refused earlier with `undeclared_files_left_uncommitted` instead of reaching the fidelity gate, keep the outcome assertion and assert the path is in `unexpected_files`; do not weaken the "file unchanged in the feature worktree" assertion — bounded by AC1.

## Acceptance Criteria

Covers: AC1

- [ ] `check_fidelity(expected, changed, added=set())` reports a `<NNN>` match in `placeholder_not_added` and `unexpected`; without `added` the result is unchanged.
- [ ] `coder_merge` answers `fidelity_violation` for a delivery that modifies an existing migration through a `<NNN>` declaration, and the feature worktree keeps the old content.
- [ ] `test_engine_commit_and_merge_placeholder_migration` still passes.
- [ ] `ruff check` is clean on the four files.

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_fidelity.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py -q`

## Test Specification

| Test | File | Asserts |
|---|---|---|
| `test_check_fidelity_placeholder_requires_added` | `test_fidelity.py` | keyword semantics |
| `test_engine_refuses_placeholder_match_on_existing_migration` | `test_engine_plan_merge.py` | merge gate refuses |

## Agent Instructions

Run tests with `PYTHONPATH=packages/ai-parrot/src`. Touch only the four listed files. Commit as
`feat(sdd-coder-engine-fixes-9): TASK-7010 — require git status A for <NNN> matches at the merge gate`.

## Completion Note

*(filled at close)*
