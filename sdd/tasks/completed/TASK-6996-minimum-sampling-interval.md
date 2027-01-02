# TASK-6996: Minimum sampling interval in grace

**Feature**: FEAT-1108 — SDD worker supervision — ledger fixes (FEAT-1097 follow-up)
**Spec**: `sdd/specs/scripts-supervision-fixes.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6995
**Assigned-to**: unassigned
**Discovered-from**: `issue:b93f0985a823`

---

## Context

`issue:b93f0985a823`: in `_watch_claimed` the delay before the next poll in grace is
`min(POLL_SECONDS, remaining) if remaining > 0 else _WAIT_STEP_SECONDS`. With `--grace-seconds 0`,
or when the deadline poll had to rewrite the report, the final poll follows 0.1 s after the
previous one. `observe` then computes the busy threshold as `0.1 * SC_CLK_TCK * 5 / 100`, which is
below one tick, so a single CPU tick counts as activity and resets the 30-minute quiet window.
Implements spec §2 item 3 and §3 Module 2.

The fix only ever delays a suspend: the final poll comes at least 5 seconds after the previous one.

---

## Scope

**Ladder**: R6 · reuses the MODIFY row `supervision.py:1734` of spec §6 Edit Sites · est. 4 LOC

- Add `_MIN_SAMPLE_SECONDS = 5.0`.
- Use it as the floor of the grace delay in `_watch_claimed`.
- Update the two existing tests that pin the 0.1 s delay; add one new test.

**NOT in scope**:
- `observe` and `all_quiet` — unchanged.
- `POLL_SECONDS`, `BUSY_CPU_PERCENT`, `_WAIT_STEP_SECONDS` (still used by `_confirm_exit` and `_await_watching`).
- `_duration_error`: `--grace-seconds 0` stays a valid value.
- The wiki page (TASK-7002 owns it).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/scripts/supervision.py` | MODIFY | New constant; one expression in `_watch_claimed` |
| `packages/ai-parrot/tests/sdd/test_supervision.py` | MODIFY | Two expectations updated, one test added |

---

## Codebase Contract (Anti-Hallucination)

Line numbers are those of `origin/dev` at `24c1eed180`; TASK-6995 shifts the test file by about 25 lines.

### Verified Imports
```python
from parrot.sdd.scripts import supervision, worktree_status  # verified: packages/ai-parrot/tests/sdd/test_supervision.py:10
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/sdd/scripts/supervision.py
POLL_SECONDS = 30.0  # line 36
BUSY_CPU_PERCENT = 5.0  # line 37
_WAIT_STEP_SECONDS = 0.1  # line 90
def _watch_claimed(claim, *, quiet_seconds, grace_seconds, dry_run, run, clock, wall_clock, sleep, proc_root, env) -> int:  # line 1656
    # lines 1732-1735:
    #             if error is None:
    #                 remaining = deadline - clock()
    #                 delay = min(POLL_SECONDS, remaining) if remaining > 0 else _WAIT_STEP_SECONDS
    #                 continue

# packages/ai-parrot/tests/sdd/test_supervision.py
def clock_100(monkeypatch) -> None:  # line 90 — fixture, pins SC_CLK_TCK to 100
def write_proc(root, pid, *, ppid=1, start=1000, utime=0, stime=0, cutime=0, cstime=0, comm="bash") -> None:  # line 102
class Host:  # line 884 — Host.__init__ runs write_proc(self.proc, 100, start=5000); .clock.events is a list of callables
def watch_host(host, monkeypatch) -> Host:  # line 1420 (fixture)
def run_watch(host, monkeypatch, *, grace: float = 15.0, dry_run: bool = False, cli: bool = False) -> int:  # line 1426
    # arms with quiet_minutes=0.5 (a 30-second window); its fake sleep asserts 0 < seconds <= 30
def test_final_poll_is_required(watch_host, monkeypatch, grace: float, change: str) -> None:  # line 1526; line 1532:
    #         assert host.clock.now == 30 + (grace or supervision._WAIT_STEP_SECONDS)
def test_watch_suspends_once_and_disarms(watch_host: Host, monkeypatch: pytest.MonkeyPatch) -> None:  # line 1552 (no decorator)
def test_watch_reports_workers_that_vanish(watch_host, monkeypatch, vanish_on: int) -> None:  # line 1682; line 1693:
    #         assert host.clock.now == 45 + supervision._WAIT_STEP_SECONDS
```
`FakeClock.sleep(seconds)` advances `host.clock.now` and then runs the next queued event.

### Does NOT Exist
- ~~`supervision._MIN_SAMPLE_SECONDS`~~ — this task creates it
- ~~a `min_interval` / `min_elapsed` parameter of `observe`~~ — `observe` is not changed
- ~~`supervision.MIN_POLL_SECONDS`~~ — the only poll constants are `POLL_SECONDS` and the new private one
- ~~a `--min-interval` CLI option~~ — the value is fixed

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
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/supervision.py#_watch_claimed",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/supervision.py#observe"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- `remaining` may be zero or negative; `max(...)` covers both, so the `if remaining > 0` branch disappears.
- The delay never exceeds `POLL_SECONDS`.
- Do not touch the `delay = POLL_SECONDS` assignments at the top of the loop.

### References in Codebase
- `packages/ai-parrot/src/parrot/sdd/scripts/supervision.py:411` — `observe`: `busy_ticks = elapsed * clk_tck * BUSY_CPU_PERCENT / 100.0`

---

## Implementation Blueprint

### Steps (in order)
1. Add the constant and change the expression — *why*: the fix.
2. Update the two pinned expectations — *why*: they encode the 0.1 s delay this task removes.
3. Add the new test and run the Validation Command.

### `packages/ai-parrot/src/parrot/sdd/scripts/supervision.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '^_WAIT_STEP_SECONDS = 0.1$' <file>)
# AFTER `_WAIT_STEP_SECONDS = 0.1` (line 90) insert:
# Shortest interval a CPU comparison may cover: over less, one tick exceeds BUSY_CPU_PERCENT.
_MIN_SAMPLE_SECONDS = 5.0

# occurrences: 1 (verified: grep -c 'delay = min(POLL_SECONDS, remaining) if remaining > 0 else _WAIT_STEP_SECONDS' <file>)
# REPLACE line 1734 with:
                delay = max(_MIN_SAMPLE_SECONDS, min(POLL_SECONDS, remaining))
```

### `packages/ai-parrot/tests/sdd/test_supervision.py` (MODIFY)
```python
# occurrences: 1 — REPLACE `        assert host.clock.now == 30 + (grace or supervision._WAIT_STEP_SECONDS)` with:
        assert host.clock.now == 30 + max(grace, supervision._MIN_SAMPLE_SECONDS)

# occurrences: 1 — REPLACE `        assert host.clock.now == 45 + supervision._WAIT_STEP_SECONDS` with:
        assert host.clock.now == 45 + supervision._MIN_SAMPLE_SECONDS

# INSERT directly above `def test_watch_suspends_once_and_disarms(` (no decorator)
def test_final_interval_is_long_enough_for_cpu(
    watch_host: Host, monkeypatch: pytest.MonkeyPatch, clock_100: None
) -> None:
    """With zero grace one CPU tick in the final interval stays below the busy threshold (issue:b93f0985a823)."""
    host = watch_host

    def one_tick() -> None:
        assert host.state()["phase"] == "grace"
        assert host.clock.now == 30 + supervision._MIN_SAMPLE_SECONDS
        write_proc(host.proc, 100, start=5000, utime=1)

    host.clock.events.extend((lambda: None, one_tick))
    assert run_watch(host, monkeypatch, grace=0.0) == 0
    assert host.clock.now == 30 + supervision._MIN_SAMPLE_SECONDS
    assert host.calls.count(supervision.SUSPEND_COMMAND) == 1
    assert host.state() is None
```
**Why the numbers**: the run arms a 30-second window, so the first poll at 30 enters grace with a
deadline of 30. The next poll is at 35. Over 5 seconds at 100 ticks per second the threshold is
25 ticks, so one tick is not activity and the suspend is dispatched at 35.

---

## Acceptance Criteria

Covers: AC3

- [ ] `_MIN_SAMPLE_SECONDS == 5.0` and the grace delay is `max(_MIN_SAMPLE_SECONDS, min(POLL_SECONDS, remaining))`
- [ ] `test_final_interval_is_long_enough_for_cpu` passes
- [ ] `test_final_poll_is_required` (both grace values) and `test_watch_reports_workers_that_vanish` pass with the updated expectation
- [ ] `observe` is unchanged
- [ ] `ruff check` is clean on both files

---

## Validation Commands

- `pytest packages/ai-parrot/tests/sdd/test_supervision.py -q`

---

## Test Specification

The blueprint test plus the whole existing file. Every other timing assertion in the file
(`clock.now == 45`, `== 150`, `recovery[0] + 30 + grace`) must pass unchanged: they use graces of
15 seconds or more, where the delay was already above the floor.

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug scripts-supervision-fixes --feature-id FEAT-1108`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — TASK-6995 must be `done` in the index
4. **Verify the Codebase Contract** — confirm every import, signature and anchor line above before
   writing; earlier tasks of this feature shift line numbers, so locate each edit by its anchor text.
   If anything has changed, update the contract FIRST, then implement
5. **Update status** in `sdd/tasks/index/scripts-supervision-fixes.json` → `"in-progress"`
   (set `started_at`) and commit only that index file
6. **Implement** — apply the Implementation Blueprint blocks; never change a signature, name or path the blueprint fixes
7. **Verify** all acceptance criteria are met — run the Validation Commands
8. **Commit** — stage only the files this task lists (never `git add .` / `-A`)
9. **Close the task** with `parrot sdd task close TASK-6996 scripts-supervision-fixes verified`
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note

- Task: TASK-6996
- Feature: scripts-supervision-fixes
- Implementation SHA: f7ce5c896c0db1eed861d8d3d52f61260d0582f8
- Closed at (UTC): 2027-01-01T02:27:29+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: 96s · Tokens: 86425 |
