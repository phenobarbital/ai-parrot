# TASK-5810: SchedulerLease — one dream scheduler per agent across processes

**Feature**: FEAT-889 — Agent's Brain
**Spec**: `sdd/specs/agent-brain.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

The FEAT-390 cycle "lock" is a pair of flags in a JSON file; two gunicorn workers each start a
scheduler on the same state file, a case the design declared unsupported (spec §1, defect 4).
This task implements the lease half of spec **Module 4**: `SchedulerLease` takes a non-blocking
exclusive `flock` on `<brain_root>/dream.lock`. The process that holds it runs the loop; the
others stay on standby and retry. The kernel releases the lock when its holder exits, so a standby
takes over with no stale-lock heuristics (spec §2 "One scheduler per agent"). The scheduler that
uses it is TASK-5812.

The spec's M4 is split in two tasks (lease here, scheduler in TASK-5812) because the lease has no
dependency and can be built and tested in parallel with Modules 1–2.

---

## Scope

- Create `parrot/memory/dream/lease.py` with `SchedulerLease` (`try_acquire`, `release`, `held`).
- Write `packages/ai-parrot/tests/memory/dream/test_lease.py`, including the cross-process test.

**NOT in scope**:
- The scheduler loop, standby retries and per-scope state (TASK-5812).
- Exporting `SchedulerLease` from `parrot/memory/dream/__init__.py` (TASK-5813).
- Multi-host coordination — `flock` is single-host and Linux-only by design (spec §7).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/memory/dream/lease.py` | CREATE | `SchedulerLease` over `fcntl.flock` |
| `packages/ai-parrot/tests/memory/dream/test_lease.py` | CREATE | Lease tests incl. cross-process exclusivity |

---

## Codebase Contract (Anti-Hallucination)

> Verified against `dev` at `663e5dbc65` (2026-12-01). This module uses only the standard library.

### Verified Imports
```python
import fcntl   # stdlib (Linux): fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB), fcntl.LOCK_UN
import os      # stdlib: os.open(path, os.O_RDWR | os.O_CREAT, 0o644), os.close(fd), os.getpid()
```

### Existing Signatures to Use
```python
# Semantics relied on (Linux flock(2)):
# - LOCK_EX | LOCK_NB on a held lock raises BlockingIOError (an OSError subclass) immediately.
# - Two descriptors from separate os.open() calls are independent, EVEN IN THE SAME PROCESS:
#   the second LOCK_EX | LOCK_NB fails — so two SchedulerLease objects on one path exclude each other.
# - The lock is released when its descriptor is closed or the holding process exits.

# packages/ai-parrot/src/parrot/memory/dream/scheduler.py:24 — the FEAT-390 "lock" this replaces:
#   DreamState.running / running_since flags in dream_state.json (kept as crash evidence only).
```

### Does NOT Exist
- ~~`parrot.memory.dream.lease`~~ — this task creates it.
- ~~`DreamScheduler` leader election~~ — none exists anywhere; the lease is the whole mechanism.
- ~~a `filelock` / `portalocker` dependency~~ — not installed; do NOT add one (spec §7: no new
  dependencies, `fcntl` is stdlib).
- ~~an async API on the lease~~ — `flock` with `LOCK_NB` returns at once and is safe to call on the
  event loop (spec §7); keep `try_acquire` / `release` synchronous.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/memory/dream/lease.py", "action": "CREATE"},
    {"path": "packages/ai-parrot/tests/memory/dream/test_lease.py", "action": "CREATE"}
  ],
  "contract_symbols": []
}
```

---

## Implementation Notes

### Key Constraints
- **Never block**: always `LOCK_EX | LOCK_NB`.
- **Idempotent for the holder**: `try_acquire()` on a held lease returns `True` without reopening.
- **`release()` is idempotent** and always closes the descriptor (closing is what frees the lock).
- An `OSError` other than "already locked" (e.g. permission denied creating the file) must not
  crash the caller: log a WARNING and return `False` — because the scheduler then simply stays on
  standby, which is the safe outcome.
- `self.logger = logging.getLogger(__name__)`; no `print`.

---

## Implementation Blueprint

### Steps (in order)
1. Create `lease.py` from the block below and complete the FILL IN — *why*: TASK-5812's scheduler
   decides "run or stand by" solely from `try_acquire()`.
2. Write `test_lease.py`; the cross-process test uses a tiny child **script with raw `fcntl`**
   (no `import parrot`) — *why*: the property under test is flock exclusivity across processes,
   and importing `parrot` in a child costs seconds and chdirs (navconfig).
3. Run the Validation Commands.

### `packages/ai-parrot/src/parrot/memory/dream/lease.py` (CREATE)
```python
"""SchedulerLease — exactly one dream scheduler per agent across processes (FEAT-889 M4).

A non-blocking exclusive ``flock`` on ``<brain_root>/dream.lock``. The holder runs dream cycles;
other processes stay on standby and retry. The kernel releases the lock when the holder exits, so
no stale-lock heuristics are needed. Single-host and Linux-only by construction.
"""
from __future__ import annotations

import fcntl
import logging
import os
from pathlib import Path


class SchedulerLease:
    """Non-blocking exclusive flock on a lock file. Single-host only."""

    def __init__(self, lock_path: Path) -> None:
        self.logger = logging.getLogger(__name__)
        self.lock_path = Path(lock_path)
        self._fd: int | None = None

    def try_acquire(self) -> bool:
        """Take the lock if free. Idempotent for the holder. Never blocks."""
        if self._fd is not None:
            return True
        # FILL IN: mkdir lock_path.parent (parents=True, exist_ok=True); fd = os.open(lock_path,
        #   os.O_RDWR | os.O_CREAT, 0o644); fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB).
        #   BlockingIOError -> os.close(fd); return False. Any other OSError (from mkdir/open/flock)
        #   -> close fd if opened, WARNING naming lock_path, return False. On success optionally
        #   truncate + write str(os.getpid()) for operators (informational only — never read it to
        #   decide anything), keep the fd in self._fd, INFO log, return True.
        #   — bounded by spec §2 "One scheduler per agent" and §7 (flock, LOCK_NB, no new deps).
        raise NotImplementedError

    def release(self) -> None:
        """Release the lock (idempotent). Closing the descriptor is what frees it."""
        if self._fd is None:
            return
        fd, self._fd = self._fd, None
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        except OSError as exc:
            self.logger.warning("SchedulerLease: unlock of %s failed: %s", self.lock_path, exc)
        finally:
            os.close(fd)

    @property
    def held(self) -> bool:
        """True while this object holds the lock."""
        return self._fd is not None
```
**Why this shape**: the public surface is fixed by spec §3 M4 (`try_acquire`, `release`, `held`).
`lock_path` is a public attribute because the admin toolkit's status view (TASK-5814) may report it.

### `packages/ai-parrot/tests/memory/dream/test_lease.py` (CREATE)
```python
"""FEAT-889 M4 — SchedulerLease."""
import subprocess
import sys
from pathlib import Path

from parrot.memory.dream.lease import SchedulerLease

# Child holds an exclusive flock on argv[1], prints "held", then waits for stdin to close.
_CHILD = (
    "import fcntl, os, sys\n"
    "fd = os.open(sys.argv[1], os.O_RDWR | os.O_CREAT, 0o644)\n"
    "fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)\n"
    "print('held', flush=True)\n"
    "sys.stdin.read()\n"
)


def test_acquire_release_idempotent(tmp_path: Path) -> None:
    """try_acquire twice -> True both times; release twice is harmless; held tracks state."""
    # FILL IN


def test_second_lease_same_process_excluded(tmp_path: Path) -> None:
    """Two SchedulerLease objects on one path exclude each other (independent descriptors)."""
    # FILL IN: a.try_acquire() True, b.try_acquire() False; a.release(); b.try_acquire() True


def test_lease_exclusive_across_processes(tmp_path: Path) -> None:
    """A second process cannot acquire; it acquires after the first exits."""
    # FILL IN: Popen([sys.executable, "-c", _CHILD, str(lock)], stdin=PIPE, stdout=PIPE, text=True);
    #   assert proc.stdout.readline().strip() == "held"; assert not lease.try_acquire();
    #   proc.stdin.close(); proc.wait(timeout=10); assert lease.try_acquire(); lease.release().
    #   Always clean the child up in a finally (kill if still running).


def test_unwritable_lock_dir_returns_false(tmp_path: Path) -> None:
    """An OSError other than 'locked' yields False, not an exception."""
    # FILL IN: point lock_path under a regular FILE (e.g. tmp_path/"f"/"dream.lock" where "f" is a
    #   file) so mkdir/open fails; try_acquire() is False and held is False.
```

### FILL IN checklist
- [ ] `lease.py::SchedulerLease.try_acquire` — open + flock NB, error handling; bounded by spec §2/§7
- [ ] `test_lease.py` — four test bodies (cross-process child always cleaned up)

---

## Acceptance Criteria

- [ ] With two processes on one lock file, exactly one holds the lease; when it exits, the other
      can acquire it (spec §5, lease half — the scheduler half is TASK-5812).
- [ ] `try_acquire()` never blocks and never raises.
- [ ] `release()` is idempotent.
- [ ] No new dependency is added.
- [ ] `ruff check` passes on the changed files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/memory/dream/test_lease.py -q`

---

## Test Specification

See the `test_lease.py` block. The cross-process test spawns `sys.executable -c` with a stdlib-only
child script, so it needs no `PYTHONPATH` and no `import parrot` in the child.

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug agent-brain --feature-id FEAT-889`)
2. **Read the spec** at `sdd/specs/agent-brain.spec.md` (§2 One scheduler per agent, §3 Module 4, §7)
3. **Check dependencies** — none for this task
4. **Verify the Codebase Contract** before coding
5. **Update status** in `sdd/tasks/index/agent-brain.json` → `"in-progress"` (set `started_at`)
6. **Implement** — blueprint first, then every `# FILL IN:` marker
7. **Verify** — run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src`
8. **Commit the code** — stage only the files this task lists
9. **Close the task** with `scripts/sdd/close_task.sh TASK-5810 agent-brain verified` from the worktree
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note

**Completed by**: sdd-worker (orchestrator), execution 6395cce2-436a-43fe-b188-0d1d1158249c
**Date**: 2026-12-01
**Notes**: SchedulerLease added. Review fix 8fee9c2a80: the PID was written without truncating dream.lock (feedback coder-feedback:32ed05ed55c900dc80525584; test_lock_file_holds_only_the_holder_pid passes). Closed with close_task.sh because finalize only checks the HEAD commit.

Seat: glm · Backend: nova · Model: zai.glm-4.7-flash · Attempts: 1 · Duration: 70s · Tokens: 252938/3193

**Deviations from spec**: none
