# TASK-6084: ScopedBotCache — scope-keyed lease bookkeeping

**Feature**: FEAT-969 — AgentTalk scoped agent instances (no cross-user lock)
**Spec**: `sdd/specs/agenttalk-scoped-agent-instances.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 3 and §2 "Lifetime". A new module `parrot/manager/scoped.py` holds synchronous
bookkeeping of scoped instances: lookup, single-flight reservation, leases, per-user cap, idle and
retired reclaim. It never awaits and never calls `cleanup()` — `BotManager` (TASK-6085) builds and
cleans. Pattern: `StudioRuntimeCache` (`manager/studio_cache.py:31`), not reused.

---

## Scope

**Ladder**: M3 R7 · pattern `StudioRuntimeCache` (`studio_cache.py:31`); nothing covers a scope-keyed lease cache · est. ~130 LOC

- Create `packages/ai-parrot-server/src/parrot/manager/scoped.py` with `BotScope`, `ScopedBotEntry`,
  `ScopedBotLimitError`, `ScopedBotCache` exactly as the spec skeleton.
- Create `packages/ai-parrot-server/tests/manager/test_scoped_bot_cache.py`.

**NOT in scope**: any awaiting, building or cleaning; `BotManager` integration (TASK-6085); a process-wide cap (deferred).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/manager/scoped.py` | CREATE | Cache module |
| `packages/ai-parrot-server/tests/manager/test_scoped_bot_cache.py` | CREATE | Unit tests |

---

## Codebase Contract (Anti-Hallucination)

Verified against `2281a5cb2f`.

### Verified Imports
```python
from __future__ import annotations
import asyncio, time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Callable
if TYPE_CHECKING:
    from parrot.bots.abstract import AbstractBot      # verified: bots/abstract.py:281
```

### Existing Signatures to Use
```python
# packages/ai-parrot-server/src/parrot/manager/studio_cache.py — PATTERN ONLY, do not import
@dataclass
class StudioCacheEntry: ...                      # :15 — has a `cleaned` identity guard
class StudioRuntimeCache:                        # :31
    def all_entries(self) -> list[StudioCacheEntry]:   # :54
    def reclaimable(self, *, now, grace, session_ttl, idle_ttl) -> list[StudioCacheEntry]:  # :96
    def mark_cleaned(self, entry) -> None:        # :82
```

### Does NOT Exist
- ~~`parrot.manager.scoped`~~, ~~`BotScope`~~, ~~`ScopedBotEntry`~~, ~~`ScopedBotCache`~~, ~~`ScopedBotLimitError`~~ — this task creates them
- ~~reusing `StudioRuntimeCache`~~ — its entries are Studio-specific (`agent_id`, `version`, `asset_dir`)

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot-server/src/parrot/manager/scoped.py", "action": "CREATE"},
    {"path": "packages/ai-parrot-server/tests/manager/test_scoped_bot_cache.py", "action": "CREATE"}
  ],
  "contract_symbols": []
}
```

---

## Implementation Blueprint

### Steps (in order)
1. Write the module skeleton (dataclasses, exception, class, signatures, docstrings) — *why*: fixed by the spec.
2. Implement the methods — *why*: every reclaim rule is fixed in spec §2 Lifetime; keep each method ≤ 60 lines, CC ≤ 10.
3. Write the tests with a fake clock.

### `packages/ai-parrot-server/src/parrot/manager/scoped.py` (CREATE)
```python
"""Scoped AgentTalk bot instances (FEAT-969): synchronous lease bookkeeping.

The cache decides what exists and what is reclaimable; ``BotManager`` builds and cleans.
Nothing here awaits or calls ``cleanup()``.
"""
from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass
from typing import TYPE_CHECKING, Callable

if TYPE_CHECKING:
    from parrot.bots.abstract import AbstractBot


@dataclass(frozen=True)
class BotScope:
    """Identity of one scoped instance. ``tenant`` None is the global scope; ``user_id`` is never empty."""

    agent: str
    tenant: str | None
    user_id: str
    session_id: str | None


@dataclass
class ScopedBotEntry:
    """One built scoped instance. ``cleaned`` is the identity guard: a cleaned entry is never returned."""

    scope: BotScope
    bot: "AbstractBot"
    leases: int = 0
    last_used: float = 0.0
    retired: bool = False
    cleaned: bool = False


class ScopedBotLimitError(Exception):
    """The user holds ``max_per_user`` scoped instances and all of them are in use."""

    def __init__(self, retry_after: int) -> None:
        super().__init__(f"scoped instance limit reached; retry after {retry_after}s")
        self.retry_after = retry_after


class ScopedBotCache:
    """Decides what exists and what is reclaimable; the manager builds and cleans."""

    def __init__(self, *, idle_ttl: float, max_per_user: int, clock: Callable[[], float] = time.monotonic) -> None:
        """``max_per_user`` counts live entries of one ``(tenant, user_id)`` across agents and sessions."""
        self._idle_ttl = idle_ttl
        self._max_per_user = max_per_user
        self._clock = clock
        self._live: dict[BotScope, ScopedBotEntry] = {}
        self._pending: dict[BotScope, asyncio.Future[ScopedBotEntry]] = {}
        self._retired: list[ScopedBotEntry] = []

    def lease(self, scope: BotScope) -> ScopedBotEntry | None:
        """Return the live entry of ``scope`` with one more lease and a fresh ``last_used``, or None."""
        # FILL IN

    def pending(self, scope: BotScope) -> "asyncio.Future[ScopedBotEntry] | None":
        """The in-flight build of ``scope``, so a concurrent request awaits it instead of building twice."""
        return self._pending.get(scope)

    def reserve(self, scope: BotScope) -> tuple["asyncio.Future[ScopedBotEntry]", list[ScopedBotEntry]]:
        """Register an in-flight build and return the entries evicted to make room.

        Evicts the least-recently-used unleased entries of the same ``(tenant, user_id)`` until the user
        is under ``max_per_user``. Raises ``ScopedBotLimitError`` when the user is at the cap and every
        entry is leased; nothing is reserved in that case.
        """
        # FILL IN: count = live entries of (tenant, user_id) + pending builds of the same pair (a pending build
        #          will become an entry — count it, or one user can race past the cap); evict LRU unleased
        #          (detach from _live, return them); if still at cap → ScopedBotLimitError(retry_after=<int>)
        #          — bounded by AC7. Choose retry_after deterministically (e.g. ceil(idle_ttl) capped) and document it.

    def install(self, scope: BotScope, bot: "AbstractBot") -> ScopedBotEntry:
        """Store the built instance with one lease, resolve the pending future and return the entry."""
        # FILL IN

    def fail(self, scope: BotScope, exc: BaseException) -> None:
        """Drop the reservation of a failed build and propagate ``exc`` to its waiters."""
        # FILL IN: pop the future; set_exception if not done; mark it retrieved (future.exception()) only when
        #          nobody awaits, to avoid "exception was never retrieved" warnings

    def release(self, entry: ScopedBotEntry) -> bool:
        """Drop one lease. Returns True when the entry is retired and now has no lease (clean it now)."""
        # FILL IN: never below 0; refresh last_used; when True also mark cleaned + drop from _retired

    def retire_agent(self, agent: str) -> list[ScopedBotEntry]:
        """Detach every entry of ``agent`` so new requests build anew; return those with no lease."""
        # FILL IN: unleased → cleaned=True and returned; leased → retired=True, kept in _retired

    def reclaimable(self) -> list[ScopedBotEntry]:
        """Detach and return unleased entries idle past ``idle_ttl`` and unleased retired entries."""
        # FILL IN: mark every returned entry cleaned=True

    def all_entries(self) -> list[ScopedBotEntry]:
        """Every entry not yet cleaned (live and retired) — what shutdown must clean."""
        # FILL IN: return them and mark cleaned=True so a late release() never double-cleans
```
**Why this shape**: the spec fixes names, signatures and rules; marking `cleaned` inside the cache whenever an entry is
handed out for cleanup is the identity guard that keeps a release-after-retire or release-after-shutdown from cleaning
twice. Futures must be created with `asyncio.get_running_loop().create_future()` inside `reserve` (called from async code).

### `packages/ai-parrot-server/tests/manager/test_scoped_bot_cache.py` (CREATE)
```python
"""FEAT-969 M3: ScopedBotCache."""
import pytest

from parrot.manager.scoped import BotScope, ScopedBotCache, ScopedBotLimitError


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock():
    return FakeClock()


@pytest.fixture
def scoped_cache(clock):
    return ScopedBotCache(idle_ttl=60, max_per_user=2, clock=clock)


async def test_lease_returns_same_entry_and_counts(scoped_cache): ...       # FILL IN
async def test_scopes_differ_by_tenant_user_session(scoped_cache): ...      # FILL IN
async def test_reserve_evicts_user_lru_unleased(scoped_cache, clock): ...   # FILL IN
async def test_reserve_at_cap_all_leased_raises(scoped_cache): ...          # FILL IN: nothing reserved after raise
async def test_cap_is_per_tenant_user(scoped_cache): ...                    # FILL IN
async def test_reclaimable_idle_only_without_lease(scoped_cache, clock): ...  # FILL IN
async def test_retire_agent_defers_leased_entries(scoped_cache): ...        # FILL IN
async def test_fail_propagates_to_waiters(scoped_cache): ...                # FILL IN
```

### FILL IN checklist
- [ ] every method body (each ≤ 60 lines, CC ≤ 10)
- [ ] `retry_after` choice documented in the docstring
- [ ] all test bodies (bot values can be plain `object()`)

---

## Acceptance Criteria

- [ ] AC6 (cache half): unleased idle past TTL is reclaimable; leased never
- [ ] AC7 (cache half): over cap evicts LRU unleased; all leased → `ScopedBotLimitError` with `retry_after`
- [ ] A cleaned entry is never returned by `lease`
- [ ] Module imports nothing from `parrot.manager.manager` (no cycle)
- [ ] `ruff check` clean on touched files

---

## Validation Commands

- `pytest packages/ai-parrot-server/tests/manager/test_scoped_bot_cache.py -q`

---

## Test Specification

Spec §4 Module 3 rows (see CREATE block).

---

## Agent Instructions

1. Worktree: `parrot sdd worktree ensure --slug agenttalk-scoped-agent-instances --feature-id FEAT-969`.
2. Verify, implement, validate, commit only listed files.
3. `parrot sdd task close TASK-6084 agenttalk-scoped-agent-instances verified`; fill the Completion Note.

---

## Completion Note

Implemented `manager/scoped.py` per skeleton. `retry_after` = idle TTL rounded up, capped at 60 s, min 1 (documented in `reserve`). Pending builds count toward the per-user cap. Entries handed out (evicted / retired / reclaimed / all_entries) are marked `cleaned`. 11 tests pass; ruff clean. No deviations.
