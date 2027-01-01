# TASK-7001: List closed sessions separately in status

**Feature**: FEAT-1108 — SDD worker supervision — ledger fixes (FEAT-1097 follow-up)
**Spec**: `sdd/specs/scripts-supervision-fixes.spec.md`
**Status**: done
**Priority**: low
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-7000
**Assigned-to**: unassigned
**Discovered-from**: `issue:f8231a4a9f4d`

---

## Context

`issue:f8231a4a9f4d`: the watch state keeps closed tmux sessions with presence `vanished`, and
`status` prints them beside live ones, for example
`- sdd-feat-b ($2): vanished, quiet 0 s, last signal output`. The operator read that as a session
still being waited on. Implements spec §2 item 8 and §3 Module 7.

New output: watched workers (presence `live` or `dead`) keep their line. Closed sessions follow
under one heading, with name and session ID only:

```
- sdd-feat-a ($1): live, quiet 12 s, last signal transcript
Closed sessions (no longer watched):
- sdd-feat-b ($2)
```

---

## Scope

**Ladder**: R6 · reuses the MODIFY row `supervision.py:1064` of spec §6 Edit Sites · est. 10 LOC

- Rewrite the body of `_describe_workers` (signature unchanged).
- One new test.

**NOT in scope**:
- `state.json`: the worker entries keep `presence`, `quiet_seconds` and `last_signal` for closed sessions.
- `_WatchHistory.entries`, `_worker_entries`.
- The report (`worker_report`, `_render_section`): a vanished worker keeps its section and its frozen quiet time there.
- `status --json`.
- The wiki page (TASK-7002 owns it).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/scripts/supervision.py` | MODIFY | Body and docstring of `_describe_workers` |
| `packages/ai-parrot/tests/sdd/test_supervision.py` | MODIFY | One new test |

---

## Codebase Contract (Anti-Hallucination)

Line numbers are those of `origin/dev` at `24c1eed180`; earlier tasks of this feature shift them.

### Verified Imports
```python
from parrot.sdd.scripts import supervision, worktree_status  # verified: packages/ai-parrot/tests/sdd/test_supervision.py:10
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/sdd/scripts/supervision.py
def _worker_entries(samples: Sequence[WorkerSample]) -> list[dict[str, object]]:  # line 1049
    # each entry: {"session_id", "name", "path", "presence": "live" | "dead", "quiet_seconds": None, "last_signal": None}
def _describe_workers(state: Mapping[str, object]) -> list[str]:  # line 1064; current body (lines 1065-1074):
    #     """Render one line per worker recorded in the state."""
    #     lines = []
    #     for worker in state["workers"]:
    #         quiet = worker.get("quiet_seconds")
    #         activity = "quiet time unknown" if quiet is None else f"quiet {quiet:.0f} s"
    #         lines.append(
    #             f"- {worker.get('name')} ({worker.get('session_id')}): {worker.get('presence')}, {activity}, "
    #             f"last signal {worker.get('last_signal') or 'none'}"
    #         )
    #     return lines
# callers: _await_watching (the "Supervisor armed … Watching:" list) and _status (text output); both print each line with _say
def _publish(directory: Path, run_id: str, *, wall_clock: Callable[[], float] = time.time, **changes: object) -> bool:  # line 1324
    # applies `changes` to the state of an owned run in a sampling phase; returns True when written
class _WatchHistory:  # line 1532 — entries() sets presence "vanished" for a session missing from the latest poll

# packages/ai-parrot/tests/sdd/test_supervision.py
class Host:  # line 884 — .watching() -> run id, .state() -> dict, .directory, .status(*, as_json=False) -> int
    # after .watching() the state holds one worker: {"session_id": "$1", "name": "sdd-feat-a", "path": "/repo/a",
    #   "presence": "live", "quiet_seconds": None, "last_signal": None}
def test_failed_suspend_survives_status(host: Host, capsys: pytest.CaptureFixture[str]) -> None:  # line 1367 (no decorator)
# existing assertions that must keep passing:
#   test_status_and_cancel_handle_stale_state: "sdd-feat-a ($1): live" in out and "last signal none" in out
#   test_watch_grace_aborts_when_worker_turns_active: f"last signal {signal}" in out
```

### Does NOT Exist
- ~~`supervision._describe_closed()` / a second rendering helper~~ — keep one function
- ~~a presence value `"closed"`~~ — the state value stays `"vanished"`; only the printed heading says "Closed sessions"
- ~~`WorkerSample.presence`~~ — presence is a key of the state's worker dictionaries
- ~~a `--all` / `--closed` option of `status`~~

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
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/supervision.py#_describe_workers",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/supervision.py#_status"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- The line of a `live` or `dead` worker is byte-for-byte what it is today.
- The heading is printed only when at least one worker is `vanished`.
- Closed sessions come after all watched workers, in state order.

---

## Implementation Blueprint

### Steps (in order)
1. Replace the body of `_describe_workers`.
2. Add the test; run the Validation Command and `ruff check`.

### `packages/ai-parrot/src/parrot/sdd/scripts/supervision.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '^def _describe_workers(state: Mapping\[str, object\]) -> list\[str\]:$' <file>)
# REPLACE the whole function with:
def _describe_workers(state: Mapping[str, object]) -> list[str]:
    """Render one line per watched worker, then the closed sessions without quiet time or signal.

    A session that left the tmux listing is no longer watched; its last activity would read as a
    worker still being waited on, so only its name and session ID are shown.
    """
    lines: list[str] = []
    closed: list[str] = []
    for worker in state["workers"]:
        label = f"- {worker.get('name')} ({worker.get('session_id')})"
        if worker.get("presence") == "vanished":
            closed.append(label)
            continue
        quiet = worker.get("quiet_seconds")
        activity = "quiet time unknown" if quiet is None else f"quiet {quiet:.0f} s"
        signal = worker.get("last_signal") or "none"
        lines.append(f"{label}: {worker.get('presence')}, {activity}, last signal {signal}")
    if closed:
        lines.extend(("Closed sessions (no longer watched):", *closed))
    return lines
```

### `packages/ai-parrot/tests/sdd/test_supervision.py` (MODIFY)
```python
# INSERT directly above `def test_failed_suspend_survives_status(` (no decorator)
def test_status_lists_closed_sessions_separately(host: Host, capsys: pytest.CaptureFixture[str]) -> None:
    """A closed session is listed by name only, below the watched workers (issue:f8231a4a9f4d)."""
    run_id = host.watching()
    closed = {
        "session_id": "$2",
        "name": "sdd-feat-b",
        "path": "/repo/b",
        "presence": "vanished",
        "quiet_seconds": 0.0,
        "last_signal": "output",
    }
    assert supervision._publish(host.directory, run_id, workers=[closed, *host.state()["workers"]])
    capsys.readouterr()

    assert host.status() == 0
    out = capsys.readouterr().out

    assert "- sdd-feat-a ($1): live, quiet time unknown, last signal none\n" in out
    assert "Closed sessions (no longer watched):\n- sdd-feat-b ($2)\n" in out
    assert out.index("sdd-feat-a") < out.index("Closed sessions")
    assert "vanished" not in out and "quiet 0 s" not in out and "last signal output" not in out
    assert host.state()["workers"][0] == closed

    assert supervision._describe_workers({"workers": host.state()["workers"][1:]}) == [
        "- sdd-feat-a ($1): live, quiet time unknown, last signal none"
    ]
```
**Why the closed entry is placed first in the state**: it proves the ordering comes from the
renderer, not from the state.

---

## Acceptance Criteria

Covers: AC14, AC17

- [ ] Closed sessions are printed under `Closed sessions (no longer watched):` with name and session ID only
- [ ] Lines of live and dead workers are unchanged; no heading when nothing is closed
- [ ] `state.json` and `status --json` are unchanged
- [ ] Both files of the spec's Validation Contract pass (`test_supervision.py`, `test_worker_notification.py`)
- [ ] `ruff check` is clean on `supervision.py`, `worker_notification.py` and `test_supervision.py`

---

## Validation Commands

- `pytest packages/ai-parrot/tests/sdd/test_supervision.py -q`
- `pytest packages/ai-parrot/tests/sdd/test_worker_notification.py -q`

---

## Test Specification

The blueprint test plus the whole existing file. This is the last code task of the feature, so
its run of both Validation Contract files is the evidence for AC17.

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug scripts-supervision-fixes --feature-id FEAT-1108`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — TASK-7000 must be `done` in the index
4. **Verify the Codebase Contract** — confirm every import, signature and anchor line above before
   writing; earlier tasks of this feature shift line numbers, so locate each edit by its anchor text.
   If anything has changed, update the contract FIRST, then implement
5. **Update status** in `sdd/tasks/index/scripts-supervision-fixes.json` → `"in-progress"`
   (set `started_at`) and commit only that index file
6. **Implement** — apply the Implementation Blueprint blocks; never change a signature, name or path the blueprint fixes
7. **Verify** all acceptance criteria are met — run the Validation Commands
8. **Commit** — stage only the files this task lists (never `git add .` / `-A`)
9. **Close the task** with `parrot sdd task close TASK-7001 scripts-supervision-fixes verified`
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note

- Task: TASK-7001
- Feature: scripts-supervision-fixes
- Implementation SHA: 63c89aea17f79beaa111c3c0270aaa866199f3a4
- Closed at (UTC): 2027-01-01T02:48:38+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-6.2-sol · Backend: codex · Model: gpt-6.2-sol · Attempts: 1 · Duration: 114s · Tokens: n/a |
