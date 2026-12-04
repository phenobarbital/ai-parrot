# TASK-6041: `resolve-issues` works on a per-brief index

**Feature**: FEAT-965 — /sdd-brief and /sdd-fix build through sdd-worker + sdd-coder seats
**Spec**: `sdd/specs/sdd-brief-worker-coder.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 5 (`closeout-brief-index`), Goal G4, AC8. `/sdd-done` (TASK-6045) runs the two-key check over
every issue a fix-group brief's tasks cite, with `parrot sdd closeout resolve-issues --dry-run`. Today the
script only finds task files under `sdd/tasks/{completed,active}/` and only counts tasks stamped
`verification: verified`. Brief task files live under `sdd/briefs/<slug>/tasks/` (the index entry's `file`)
and briefs close in place with `status: done` and no verification stamp.

---

## Scope

**Ladder**: R6 · reuses `close_resolved_issues` (`close_resolved_issues.py:150`), `_task_file` (`:92`), `collect_links` (`:101`) · est. ~20 LOC

- `_task_file` gains an optional `index_file` and prefers it when that file exists.
- `collect_links` passes each index entry's `file`.
- The verified set accepts a `done` task of an index whose header `type == "brief"`.
- Tests, including the integration test `test_resolve_issues_dry_run_on_brief_worktree`.

**NOT in scope**: the `/sdd-done` prompt (TASK-6045); any change to the CLI flags (`--actor`, `--dry-run` already exist).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py` | MODIFY | brief-aware task lookup and verified rule |
| `tests/sdd_scripts/test_close_resolved_issues.py` | MODIFY | unit + integration tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.sdd.scripts.close_resolved_issues import close_resolved_issues, collect_links   # verify the test module's existing import block first
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py
def _task_file(worktree: Path, task_id: str) -> Path | None:                     # line 92
def collect_links(worktree: Path, index: dict) -> dict[str, set[str]]:           # line 101
    task_ids = [t["id"] for t in index.get("tasks", []) if t.get("id")]          # line 111
        path = _task_file(worktree, task_id)                                     # line 114
def close_resolved_issues(*, worktree: Path, index_path: Path, base: str, feature_id: str | None = None,
        actor: str = "agent:sdd-done", dry_run: bool = False, changed_files: set[str] | None = None,
        ledger: LedgerRunner = _default_runner) -> CloseReport:                  # line 150
    verified = {                                                                  # lines 185-187
        t["id"] for t in index.get("tasks", []) if t.get("status") == "done" and t.get("verification") == "verified"
    }
# CLI: --worktree, --index, --base, --feature-id, --actor (default agent:sdd-done), --dry-run   # lines 249-254

# tests/sdd_scripts/test_close_resolved_issues.py
class FakeLedger: ...                                  # line 49 — records calls; `show` answers from a dict
def _issue(status: str, *paths: str) -> dict:          # line 72
@pytest.fixture
def worktree(tmp_path: Path) -> Path:                  # line 26 — feature layout (sdd/tasks/completed/...)
```

### Does NOT Exist
- ~~a `verification` key on brief index tasks~~ — briefs close in place with `status: done`
- ~~a separate brief closeout script~~ — this module is extended, not forked
- ~~`--brief` flag on `resolve-issues`~~ — the index header's `type` decides

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py", "action": "MODIFY"},
    {"path": "tests/sdd_scripts/test_close_resolved_issues.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py#_task_file",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py#collect_links",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py#close_resolved_issues"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Feature indexes behave exactly as before (the existing tests must pass untouched).
- An index `file` path is repo-relative to `worktree`; ignore it when the file does not exist (fall back to the folder scan).
- Do not loosen key 2 (a file of the issue must be in the diff).

---

## Implementation Blueprint

### Steps (in order)
1. Extend `_task_file` — *why*: brief task files are not under `sdd/tasks/`.
2. Pass `file` from `collect_links` — *why*: the index already records each task's path.
3. Widen the verified rule for briefs — *why*: key 1 must be satisfiable by a closed brief task.
4. Tests.

### `packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'def _task_file(worktree: Path, task_id: str) -> Path | None:' close_resolved_issues.py)
# REPLACE the def line (92) and docstring with:
def _task_file(worktree: Path, task_id: str, index_file: str | None = None) -> Path | None:
    """Locate a task's markdown: the index entry's ``file`` (relative to ``worktree``) when it exists,
    else ``completed/`` (preferred) then ``active/`` as before."""
    # FILL IN: early-return worktree / index_file when it is a file; keep the existing loop — bounded by test_task_file_from_brief_index_entry

# occurrences: 1 (verified: grep -c '    task_ids = \[t\["id"\] for t in index.get("tasks", \[\]) if t.get("id")\]' close_resolved_issues.py)
# AFTER — insert below that line (111):
    files = {t["id"]: t.get("file") for t in index.get("tasks", []) if t.get("id")}
# occurrences: 1 (verified: grep -c '        path = _task_file(worktree, task_id)' close_resolved_issues.py)
# REPLACE line 114 with:
        path = _task_file(worktree, task_id, files.get(task_id))

# occurrences: 1 (verified: grep -c 't.get("status") == "done" and t.get("verification") == "verified"' close_resolved_issues.py)
# REPLACE lines 185-187 with:
    is_brief = index.get("type") == "brief"
    verified = {
        t["id"]
        for t in index.get("tasks", [])
        if t.get("status") == "done" and (t.get("verification") == "verified" or is_brief)
    }
```
**Why**: spec §3 M5 — a brief closes in place and carries no verification stamp; `/sdd-done` already validated the brief before calling the script.

### `tests/sdd_scripts/test_close_resolved_issues.py` (MODIFY)
```python
# APPEND:
def test_task_file_from_brief_index_entry(tmp_path: Path) -> None: ...          # FILL IN
def test_brief_done_task_counts_as_verified(tmp_path: Path) -> None: ...        # FILL IN — type: brief + done passes key 1; a feature index with done-but-unverified still skips
def test_resolve_issues_dry_run_on_brief_worktree(tmp_path: Path) -> None: ...  # FILL IN — brief layout (sdd/briefs/<slug>.index.json, tasks under sdd/briefs/<slug>/tasks/),
                                                                                #   one task citing two issues via two Discovered-from lines; dry_run=True;
                                                                                #   changed_files covers one issue's file → that one "would-close", the other "skipped"
```

### FILL IN checklist
- [ ] `_task_file` early return.
- [ ] Three tests (use `FakeLedger` and pass `changed_files` explicitly; never shell out to git).

---

## Acceptance Criteria

- [ ] `close_resolved_issues(..., dry_run=True)` on a per-brief index reports `would-close` / `skipped` by the two keys (spec AC8).
- [ ] Existing feature-index tests pass unchanged; `ruff check` clean.

---

## Validation Commands

- `pytest tests/sdd_scripts/test_close_resolved_issues.py -q`

---

## Test Specification

See the blueprint test block.

---

## Agent Instructions

1. Work in the feature worktree; never on `dev`. Run pytest with `PYTHONPATH=packages/ai-parrot/src`.
2. Mark `in-progress` in the per-spec index, implement from the blueprint, commit only the listed files, close with `parrot sdd task close TASK-6041 sdd-brief-worker-coder verified`, fill in the Completion Note.

---

## Completion Note

Delivered by seat gpt-5.6-luna (codex), 1 attempt, 153s, engine lint commit 92cb2d0a9b. Review recorded, no corrections. Validation command: 9 passed; `ruff check` clean.

Merge-tier validation was **red** only on the environmental launcher test
`test_legacy_mode_uses_bubblewrap_hook_and_ignores_domains` (`issue:2baf30373588`; 1 failed, 91 passed in that group).
Closed with `close_task.sh` (no green engine receipt for `finalize`).
