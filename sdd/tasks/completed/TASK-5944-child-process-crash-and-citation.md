# TASK-5944: Child-process crash test and cross-process citation test

**Feature**: FEAT-947 — Agent memory test gaps — end-to-end ask, child-process crash, real review checks
**Spec**: `sdd/specs/agent-memory-test-lifecycle-tech-debt.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:cfd8fc592cad`

---

## Context

`issue:cfd8fc592cad` gap 2: `test_crash_before_and_after_commit` (`test_storage.py:211`) "crashes"
by calling `backend.close()` in the same process with an open transaction, not by killing an
isolated child process as the FEAT-892 spec asks. It also never checks that the uncommitted
`memory_state` row is gone after reopen. Gap 4 (residual): the restart-retry and cross-instance
citation tests exist (`test_store_reviews.py:358`, `:410`), but none crosses an OS process
boundary. This task implements spec §3 Module 2 (G3, G5).

---

## Scope

**Ladder**: R6 · reuses spawn context + module-level child target (`test_storage.py:98-145`), cross-instance citation flow (`test_store_reviews.py:410`) · est. 110 LOC

- Add a module-level child `_crash_inside_transaction(path, ready)`. It opens
  `SQLiteEpisodeBackend`, runs `BEGIN IMMEDIATE`, inserts the `("uncommitted", 1, "{}", "now")`
  `memory_state` row, sets/puts the readiness signal, then blocks forever.
- Add a module-level child `_apply_without_ack(path, command_data)`. It applies the command,
  commits, and exits with `os._exit(0)` without reporting a receipt: the lost acknowledgement.
- Rewrite `test_crash_before_and_after_commit`. Spawn the crash child, wait for readiness,
  `process.kill()`, `join(30)`, and assert `exitcode == -signal.SIGKILL`. Reopen and assert the
  `uncommitted` row count is `0` and `apply_review(command)` is `applied`. Then run
  `_apply_without_ack` for a second command in a child, replay that command from the parent, and
  assert `duplicate` with `apply_revision == 1`. Its review row exists exactly once.
- Add a module-level child `_cite_in_child(path, memory_ids, exposure_id)`. It cites through its
  own `EpisodicMemoryStore` and exits.
- Add `test_citation_crosses_process_boundary`. Seed `episode-a` and `episode-b`, have the child
  cite `["episode-a"]` under `"exposure-a"`, then the parent reviews `["episode-a"]` with that
  exposure (→ `applied`). Reviewing `["episode-b"]` raises `ValueError` matching "scope or
  delivered exposure is unavailable".

**NOT in scope**: other tests in `test_storage.py`; `test_store_reviews.py`; any production code.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/tests/memory/dynamics/test_storage.py` | MODIFY | killed-child crash test + cross-process citation test |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
# already imported by test_storage.py (lines 5-20); add only `os`, `signal`, `sys`
import asyncio, json, multiprocessing as mp, sqlite3  # verified: test_storage.py:5-8
from parrot.memory.dynamics.models import ReviewCommand, ReviewReceipt  # verified: test_storage.py:17
from parrot.memory.episodic.backends.sqlite import SQLiteEpisodeBackend  # verified: test_storage.py:18
from parrot.memory.episodic.models import EpisodicMemory, MemoryNamespace  # verified: test_storage.py:19
from parrot.memory.episodic.store import EpisodicMemoryStore  # verified: test_storage.py:20
```

### Existing Signatures to Use
```python
# packages/ai-parrot/tests/memory/dynamics/test_storage.py
def _episode(episode_id: str, *, expires_at: datetime | None = None) -> EpisodicMemory  # :23 — tenant-a/agent-a/user-a/session-a
def _command(episode_id: str, *, outcome_id: str, outcome_revision: int = 0, expected_revision: int = 0, exposure_id: str = "exposure-a") -> ReviewCommand  # :39
#   ReviewCommand.signal is the runtime ReviewSignal (scope tenant-a/agent-a/user-a/session-a/turn-a)
async def _seed(path: Path, episodes: list[EpisodicMemory]) -> None  # :87
def _apply_in_child(path: str, command_data: dict[str, Any], result_queue: Any) -> None  # :98 — child pattern
def _run_processes(path: Path, commands: list[ReviewCommand]) -> list[ReviewReceipt]  # :117 — mp.get_context("spawn")
async def test_crash_before_and_after_commit(tmp_path: Path) -> None  # :211 — REWRITE
#   EpisodicMemoryStore(backend, default_ttl_days=0)  # :263
#   MemoryNamespace(tenant_id="tenant-a", agent_id="agent-a", user_id="user-a", session_id="session-a")  # :262

# packages/ai-parrot/src/parrot/memory/episodic/backends/sqlite.py
CREATE TABLE IF NOT EXISTS memory_state (ref_key TEXT PRIMARY KEY, apply_revision INTEGER NOT NULL, state TEXT NOT NULL, updated_at TEXT NOT NULL)  # :80
async def configure(self) -> None  # :261
async def close(self) -> None  # :315
async def apply_review(...)  # :382 — returns ReviewReceipt(status=applied|duplicate|conflict|stale_revision, apply_revision=...)
async def get_citation(self, exposure_id: str) -> MemoryCitation | None  # :654
backend._db  # aiosqlite connection, used directly at test_storage.py:219-222

# packages/ai-parrot/src/parrot/memory/episodic/store.py
async def cite(self, memory_ids: list[str], *, namespace: MemoryNamespace, exposure_id: str) -> MemoryCitation  # :575
async def review(self, memory_ids: list[str], signal: ReviewSignal, *, namespace: MemoryNamespace, exposure_id: str) -> list[ReviewReceipt]  # :688
```

### Does NOT Exist
- ~~a fixture that kills a child at an exact SQL statement~~ — synchronize with a spawn-context
  `Event`/`Queue` readiness signal, then `process.kill()`.
- ~~`SQLiteEpisodeBackend.crash()`~~ / ~~`abort()`~~ — the crash is the real `SIGKILL`.
- ~~`EpisodicMemoryStore.release_citation()` being needed here~~ — the child just exits.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/tests/memory/dynamics/test_storage.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/memory/episodic/backends/sqlite.py#SQLiteEpisodeBackend.configure",
    "sym:packages/ai-parrot/src/parrot/memory/episodic/backends/sqlite.py#SQLiteEpisodeBackend.close",
    "sym:packages/ai-parrot/src/parrot/memory/episodic/backends/sqlite.py#SQLiteEpisodeBackend.apply_review",
    "sym:packages/ai-parrot/src/parrot/memory/episodic/store.py#EpisodicMemoryStore.cite",
    "sym:packages/ai-parrot/src/parrot/memory/episodic/store.py#EpisodicMemoryStore.review"
  ]
}
```

---

## Implementation Notes

### Pattern to Follow
- Child targets are module-level (spawn pickles them by reference). Each runs `asyncio.run(...)`
  and closes its backend in `finally`, exactly like `_apply_in_child` (`test_storage.py:98-114`).
- `join()` always has a timeout; assert the exit code after it.

### Key Constraints
- `SIGKILL` is POSIX-only: decorate the crash test with
  `@pytest.mark.skipif(sys.platform == "win32", reason="SIGKILL is POSIX-only")`.
- The killed child holds the SQLite write lock. Reopen only after `join()` returns, because WAL/
  rollback recovery happens on the next connection.

### References in Codebase
- `packages/ai-parrot/tests/memory/dynamics/test_storage.py:98-145` — spawn helpers
- `packages/ai-parrot/tests/memory/dynamics/test_store_reviews.py:410` — citation then review flow

---

## Implementation Blueprint

### Steps (in order)
1. Add `import os`, `import signal`, `import sys` to the stdlib import block — *why*:
   `os._exit`, `signal.SIGKILL` and the platform skip.
2. Insert the three child helpers below `_run_processes` — *why*: spawn needs module-level targets.
3. Replace the body of `test_crash_before_and_after_commit` — *why*: AC4.
4. Add `test_citation_crosses_process_boundary` after it — *why*: AC5.
5. `ruff check` + `black` the file, then run the Validation Commands.

### `packages/ai-parrot/tests/memory/dynamics/test_storage.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'def _run_processes(path: Path, commands: list\[ReviewCommand\]) -> list\[ReviewReceipt\]:' test_storage.py)
# AFTER — insert below the end of `_run_processes` (anchor `def _run_processes(...)`, verified: test_storage.py:117)


def _crash_inside_transaction(path: str, ready: Any) -> None:
    """Open a write transaction with one uncommitted memory_state row, signal, then block until killed."""

    async def _run() -> None:
        backend = SQLiteEpisodeBackend(Path(path))
        await backend.configure()
        assert backend._db is not None
        await backend._db.execute("BEGIN IMMEDIATE")
        await backend._db.execute(
            "INSERT INTO memory_state (ref_key, apply_revision, state, updated_at) VALUES (?, ?, ?, ?)",
            ("uncommitted", 1, "{}", "now"),
        )
        ready.set()
        await asyncio.Event().wait()  # never set: the parent kills this process mid-transaction

    asyncio.run(_run())


def _apply_without_ack(path: str, command_data: dict[str, Any]) -> None:
    """Commit one review, then exit before any acknowledgement reaches the parent."""

    async def _run() -> None:
        backend = SQLiteEpisodeBackend(Path(path))
        await backend.configure()
        try:
            await backend.apply_review(ReviewCommand.model_validate(command_data))
        finally:
            await backend.close()

    asyncio.run(_run())
    os._exit(0)


def _cite_in_child(path: str, memory_ids: list[str], exposure_id: str) -> None:
    """Cite delivered episodes through an independent store in its own process."""
    # FILL IN: asyncio.run a coroutine that opens SQLiteEpisodeBackend(Path(path)), builds
    #          EpisodicMemoryStore(backend, default_ttl_days=0), cites memory_ids under the
    #          tenant-a/agent-a/user-a/session-a MemoryNamespace and exposure_id, closes in finally
    raise NotImplementedError
```
**Why**: `ready` is a spawn-context `Event`, which crosses the process boundary; a plain
`asyncio.Event` would not. `os._exit(0)` skips every handler, so the parent never sees a receipt:
that is the lost acknowledgement.

```python
# occurrences: 1 (verified: grep -c 'async def test_crash_before_and_after_commit(tmp_path: Path) -> None:' test_storage.py)
# REPLACE — the whole test starting at that anchor (verified: test_storage.py:211), up to the line before
#           `@pytest.mark.asyncio` of test_archive_replay_after_export_failure
@pytest.mark.asyncio
@pytest.mark.skipif(sys.platform == "win32", reason="SIGKILL is POSIX-only")
async def test_crash_before_and_after_commit(tmp_path: Path) -> None:
    """Verify a killed child rolls back its open transaction and a lost acknowledgement replays as duplicate."""
    path = tmp_path / "crash-replay.sqlite"
    await _seed(path, [_episode("episode-1"), _episode("episode-2")])
    context = mp.get_context("spawn")
    ready = context.Event()
    crashing = context.Process(target=_crash_inside_transaction, args=(str(path), ready))
    crashing.start()
    assert ready.wait(30), "crash child never opened its transaction"
    crashing.kill()
    crashing.join(30)
    assert crashing.exitcode == -signal.SIGKILL
    # FILL IN: reopen; assert COUNT(*) FROM memory_state WHERE ref_key = 'uncommitted' == 0;
    #          assert apply_review(_command("episode-1", outcome_id="crash-before-commit")).status == "applied"
    # FILL IN: lost ack — spawn _apply_without_ack for _command("episode-2", outcome_id="lost-ack"),
    #          join(30), exitcode == 0; reopen, replay the same command -> status "duplicate",
    #          apply_revision == 1; COUNT(*) FROM reviews WHERE outcome_id = 'lost-ack' == 1
    raise NotImplementedError


@pytest.mark.asyncio
async def test_citation_crosses_process_boundary(tmp_path: Path) -> None:
    """Verify an exposure cited in a child process admits a review from the parent over one database."""
    # FILL IN: _seed episode-a and episode-b; spawn _cite_in_child(str(path), ["episode-a"], "exposure-a"),
    #          join(30), exitcode == 0; parent store.review(["episode-a"], _command("episode-a",
    #          outcome_id="cross-process").signal, namespace=..., exposure_id="exposure-a") -> ["applied"];
    #          review(["episode-b"], ...) raises ValueError match "scope or delivered exposure is unavailable"
    raise NotImplementedError
```
**Why**: spec §3 M2. The kill must happen while the transaction is open, which is why the child
signals only after its `INSERT`. Remove every `raise NotImplementedError` once its `FILL IN` is done.

### FILL IN checklist
- [ ] `_cite_in_child` body — bounded by `EpisodicMemoryStore.cite` (store.py:575)
- [ ] crash test reopen + lost-ack assertions — bounded by AC4
- [ ] cross-process citation assertions — bounded by AC5

---

## Acceptance Criteria

- [ ] AC4: the pre-commit crash kills a child process with an open transaction. After reopen the
      `uncommitted` `memory_state` row is absent, the review applies once, and a lost-ack replay is
      `duplicate`.
- [ ] AC5: an exposure cited in a child process admits a review from the parent process.
- [ ] Every other test in `test_storage.py` still passes; `ruff check` and `black --check` pass.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/memory/dynamics/test_storage.py -q`

---

## Test Specification

`test_crash_before_and_after_commit` (rewritten) and `test_citation_crosses_process_boundary` (new),
as described above (spec §4).

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug agent-memory-test-lifecycle-tech-debt --feature-id FEAT-947`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — none
4. **Verify the Codebase Contract** before writing any code
5. **Update status** in `sdd/tasks/index/agent-memory-test-lifecycle-tech-debt.json` → `"in-progress"`
6. **Implement** from the blueprint, completing every `# FILL IN:` marker
7. **Verify** — run the Validation Commands with `PYTHONPATH=<worktree>/packages/ai-parrot/src`
8. **Commit the code** — stage only the file this task lists
9. **Close the task** with `scripts/sdd/close_task.sh TASK-5944 agent-memory-test-lifecycle-tech-debt verified`
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note

*(Agent fills this in when done)*

**Completed by**: Claude (`/sdd-fix fixgroup:bdef32bab214`, `agent:sdd-fix:987ded11`)
**Date**: 2026-12-03
**Notes**: `test_crash_before_and_after_commit` now spawns `_crash_inside_transaction`, waits for its
readiness event, SIGKILLs it (exit code `-SIGKILL` asserted) and checks the `uncommitted`
`memory_state` row is absent after reopen before the review applies. The lost-ack half runs
`_apply_without_ack` (commit, then `os._exit(0)`) and asserts the parent replay is `duplicate` with
`apply_revision == 1` and a single review row. New `test_citation_crosses_process_boundary`: a spawned
`_cite_in_child` cites `episode-a`, the parent reviews it (`applied`) and is refused for the uncited
`episode-b`. Commit `ef68a03776`. `pytest packages/ai-parrot/tests/memory/dynamics/test_storage.py -q`:
5 passed; `ruff check` and `black --check -l 120` clean.

**Deviations from spec**: two small module-level helpers beyond the blueprint — `_NAMESPACE` (shared
tenant-a/agent-a/user-a/session-a namespace) and `_count` (scalar count on a fresh backend) — both in
the task's only file.
