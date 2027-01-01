# TASK-6997: Generate the report outside the control lock

**Feature**: FEAT-1108 — SDD worker supervision — ledger fixes (FEAT-1097 follow-up)
**Spec**: `sdd/specs/scripts-supervision-fixes.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6996
**Assigned-to**: unassigned
**Discovered-from**: `issue:1658d923370e`

---

## Context

`issue:1658d923370e`: `_report_grace` calls `write_report` inside `with _locked(claim.directory)`.
`write_report` runs Git discovery for every worktree (through `worktree_status`, whose Git calls
have no timeout) and tmux captures. While it runs, `parrot sdd supervision cancel` and `status`
wait on `flock` with no output, so the operator cannot disarm. Implements spec §2 item 4 and §3
Module 3.

New order: write the report with no lock held; then take the lock, re-read the state and publish
`grace` only if this run still owns a sampling phase; otherwise delete the report just written.

---

## Scope

**Ladder**: R6 · reuses the MODIFY row `supervision.py:1575` of spec §6 Edit Sites · est. 8 LOC

- Rewrite the body of `_report_grace` (signature unchanged).
- Add two tests.

**NOT in scope**:
- `write_report`, `worker_report`, `worktree_status.py` (no timeout is added there).
- `_watch_claimed`: its `except _RUN_ERRORS: _finish(...); raise` around `_report_grace` stays.
- `_locked`, `_publish`, `_begin_dispatch`.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/scripts/supervision.py` | MODIFY | Body and docstring of `_report_grace` |
| `packages/ai-parrot/tests/sdd/test_supervision.py` | MODIFY | Two new tests |

---

## Codebase Contract (Anti-Hallucination)

Line numbers are those of `origin/dev` at `24c1eed180`; earlier tasks of this feature shift them slightly.

### Verified Imports
```python
import threading  # verified: packages/ai-parrot/tests/sdd/test_supervision.py:8
from parrot.sdd.scripts import supervision, worktree_status  # verified: packages/ai-parrot/tests/sdd/test_supervision.py:10
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/sdd/scripts/supervision.py
_SAMPLING_PHASES = ("watching", "observation-failed", "grace")  # line 86
def write_report(history: Mapping[str, WorkerSample], current_ids: set[str], quiet_seconds: Mapping[str, float | None],
                 *, wall_now: float, run: Runner, directory: Path) -> Path:  # line 715 — returns the published report path
def _locked(directory: Path) -> Iterator[None]:  # line 857 — context manager, flock on control.lock
def _load_state(directory: Path) -> dict[str, object] | None:  # line 875
def _save_state(directory: Path, state: dict[str, object], wall_clock: Callable[[], float]) -> None:  # line 904
class _Claim:  # line 1257 — frozen dataclass: directory: Path, run_id: str, samples: tuple[WorkerSample, ...]
class _WatchHistory:  # line 1532 — .samples (dict), .current (dict), .quiet (dict), .entries(*, incomplete=False)
def _report_grace(claim: _Claim, history: _WatchHistory, *, run: Runner, wall_clock: Callable[[], float]) -> Path | None:  # line 1575
    # current body (lines 1578-1593):
    #     """Write and publish a report only while this run still owns the sampling phase."""
    #     with _locked(claim.directory):
    #         state = _load_state(claim.directory)
    #         if state is None or state["run_id"] != claim.run_id or state["phase"] not in _SAMPLING_PHASES:
    #             return None
    #         path = write_report(
    #             history.samples,
    #             set(history.current),
    #             history.quiet,
    #             wall_now=wall_clock(),
    #             run=run,
    #             directory=claim.directory,
    #         )
    #         state.update(phase="grace", report_path=str(path), workers=history.entries(), error=None)
    #         _save_state(claim.directory, state, wall_clock)
    #         return path

# packages/ai-parrot/tests/sdd/test_supervision.py
class Host:  # line 884 — .status(*, as_json=False) -> int, .cancel() -> int, .state(), .directory, .calls
def watch_host(host, monkeypatch) -> Host:  # line 1420 (fixture)
def run_watch(host, monkeypatch, *, grace: float = 15.0, dry_run: bool = False, cli: bool = False) -> int:  # line 1426
def test_watch_dispatch_releases_lock_before_waiting(...)  # line 1632 — the thread-and-join pattern to copy
def test_watch_failed_identity_probe_aborts_grace(watch_host: Host, monkeypatch: pytest.MonkeyPatch) -> None:  # line 1702 (no decorator)
```
`_watch_claimed` calls `_report_grace` and returns 0 when it gets `None`.

### Does NOT Exist
- ~~`supervision._owns_sampling` / a pre-check helper~~ — do not add one; the single check is the one under the lock after the report is written
- ~~a `timeout=` parameter of `write_report`~~
- ~~`_locked(directory, blocking=False)`~~ — `_locked` takes only the directory
- ~~`Host.report()`~~ — the tests wrap `supervision.write_report` with `monkeypatch.setattr`

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/sdd/scripts/supervision.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/sdd/test_supervision.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/supervision.py#_report_grace",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/supervision.py#write_report",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/supervision.py#_locked"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- The publish decision (run id and phase) is taken **under the lock, after** the report exists. Never publish from a check made before the report was written.
- A report that is not published is deleted with `path.unlink(missing_ok=True)`.
- Errors still propagate: a failed `write_report` or `_save_state` raises, and `_watch_claimed` then removes its state and never suspends (`test_report_failure_prevents_suspend` must stay green).
- `flock` is per open file description: a second `_locked` in the same process blocks while the first is held. The tests therefore call `status` / `cancel` from a thread and `join(timeout=2)`; never call them inline from the wrapper.

### References in Codebase
- `packages/ai-parrot/tests/sdd/test_supervision.py:1632` — `test_watch_dispatch_releases_lock_before_waiting`

---

## Implementation Blueprint

### Steps (in order)
1. Replace the body of `_report_grace` — *why*: the fix.
2. Add the two tests — *why*: the first fails on the old code (the `status` thread never finishes), the second pins the discard path.
3. Run the Validation Command and `ruff check`.

### `packages/ai-parrot/src/parrot/sdd/scripts/supervision.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '^def _report_grace($' <file>)
# REPLACE the whole function `_report_grace` with:
def _report_grace(
    claim: _Claim, history: _WatchHistory, *, run: Runner, wall_clock: Callable[[], float]
) -> Path | None:
    """Write the report with no lock held, then publish it only while this run still owns a sampling phase.

    Report generation runs Git and tmux for every worktree, so the control lock stays free for
    ``cancel`` and ``status`` meanwhile. A run revoked or replaced in that time gets its report
    deleted and ``None``.

    Raises:
        OSError: The report or the state could not be written; the caller must not suspend.
    """
    path = write_report(
        history.samples,
        set(history.current),
        history.quiet,
        wall_now=wall_clock(),
        run=run,
        directory=claim.directory,
    )
    with _locked(claim.directory):
        state = _load_state(claim.directory)
        if state is None or state["run_id"] != claim.run_id or state["phase"] not in _SAMPLING_PHASES:
            path.unlink(missing_ok=True)
            return None
        state.update(phase="grace", report_path=str(path), workers=history.entries(), error=None)
        _save_state(claim.directory, state, wall_clock)
    return path
```

### `packages/ai-parrot/tests/sdd/test_supervision.py` (MODIFY)
```python
# INSERT directly above `def test_watch_failed_identity_probe_aborts_grace(` (no decorator)
def test_report_is_written_without_the_control_lock(watch_host: Host, monkeypatch: pytest.MonkeyPatch) -> None:
    """status completes while a report is being generated (issue:1658d923370e)."""
    host = watch_host
    original = supervision.write_report
    results: list[int] = []

    def slow_report(*args: object, **kwargs: object) -> Path:
        reader = threading.Thread(target=lambda: results.append(host.status()), daemon=True)
        reader.start()
        reader.join(timeout=2)
        return original(*args, **kwargs)

    monkeypatch.setattr(supervision, "write_report", slow_report)
    assert run_watch(host, monkeypatch) == 0
    assert results == [0]
    assert host.calls.count(supervision.SUSPEND_COMMAND) == 1


def test_cancel_during_report_discards_it(watch_host: Host, monkeypatch: pytest.MonkeyPatch) -> None:
    """A run cancelled while its report is generated publishes nothing and deletes that report."""
    host = watch_host
    original = supervision.write_report
    results: list[int] = []

    def interrupted_report(*args: object, **kwargs: object) -> Path:
        path = original(*args, **kwargs)
        canceller = threading.Thread(target=lambda: results.append(host.cancel()), daemon=True)
        canceller.start()
        canceller.join(timeout=2)
        return path

    monkeypatch.setattr(supervision, "write_report", interrupted_report)
    assert run_watch(host, monkeypatch) == 0
    assert results == [0]
    assert host.state() is None
    assert list(host.directory.glob("report-*.md")) == []
    assert supervision.SUSPEND_COMMAND not in host.calls
```
**Why these pass**: with the default grace of 15 seconds the watcher writes exactly one report (at
the first quiet poll), so each wrapper runs once. In the second test `cancel` revokes the run and
removes the state; the re-check under the lock then finds no state, deletes the report and returns
`None`, and `_watch_claimed` returns 0.

---

## Acceptance Criteria

Covers: AC4, AC5

- [ ] `write_report` is called outside any `_locked` block
- [ ] The run id and phase are re-checked under the lock before `grace` is published
- [ ] An unpublished report is deleted
- [ ] Both new tests pass; `test_report_failure_prevents_suspend` (three parameters) still passes
- [ ] `ruff check` is clean on both files

---

## Validation Commands

- `pytest packages/ai-parrot/tests/sdd/test_supervision.py -q`

---

## Test Specification

The two blueprint tests plus the whole existing file.

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug scripts-supervision-fixes --feature-id FEAT-1108`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — TASK-6996 must be `done` in the index
4. **Verify the Codebase Contract** — confirm every import, signature and anchor line above before
   writing; earlier tasks of this feature shift line numbers, so locate each edit by its anchor text.
   If anything has changed, update the contract FIRST, then implement
5. **Update status** in `sdd/tasks/index/scripts-supervision-fixes.json` → `"in-progress"`
   (set `started_at`) and commit only that index file
6. **Implement** — apply the Implementation Blueprint blocks; never change a signature, name or path the blueprint fixes
7. **Verify** all acceptance criteria are met — run the Validation Commands
8. **Commit** — stage only the files this task lists (never `git add .` / `-A`)
9. **Close the task** with `parrot sdd task close TASK-6997 scripts-supervision-fixes verified`
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note

- Task: TASK-6997
- Feature: scripts-supervision-fixes
- Implementation SHA: 1fec782696a8fc06a308caba65b39ff95ffc9798
- Closed at (UTC): 2027-01-01T02:32:21+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-6.2-sol · Backend: codex · Model: gpt-6.2-sol · Attempts: 1 · Duration: 159s · Tokens: n/a |
