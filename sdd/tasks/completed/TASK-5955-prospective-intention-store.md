# TASK-5955: Prospective intention store

**Feature**: FEAT-942 — Evolving user memory — confirmation, prospective intentions, deterministic gate and Schema Ledger
**Spec**: `sdd/specs/memory-overlay.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: L (4-8h)
**Depends-on**: TASK-5952
**Assigned-to**: unassigned

---

## Context

Module 3 of the spec (§3 "Module 3: Intention store", Phase 1). An intention is a time-triggered
commitment ("review the contract on Friday"). Its lifecycle lives in code. The `user_intentions` table
(created by TASK-5952) holds only **open** intentions. `due` is derived (`due_at <= now < expires_at`),
never stored. Complete and cancel delete the row. Expiry demotes the row to an ordinary explicit `fact`
through `UserMemoryStore.upsert`, so forget suppression applies. The context source (TASK-5957) and the
agent tools (TASK-5958) consume this store.

The owner resolved §8 Q4 on 2026-12-03: PM-Bench is not adopted, and an original, deterministic
"Virtual Week" scenario test is added here (AC34).

---

## Scope

**Ladder**: R7 · reuses `UserMemoryStore.upsert` `store.py:417` (demotion), `_require_identity` `store.py:878` · est. ~190 LOC

- Create `memory/user/intentions.py` with `ProspectiveIntention`, `IntentionReceipt` and `IntentionStore`
  (`create`, `open`, `reschedule`, `complete`, `cancel`, `sweep_expired`).
- Write `tests/memory/user/test_intentions.py`, including `test_virtual_week_scenario`.

**NOT in scope**: the context section and the candidate source (TASK-5957), the agent tools
(TASK-5958), configuration keys (TASK-5956), and any scheduler-hosted sweep (spec §7 Known Shortcuts).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/memory/user/intentions.py` | CREATE | Models and `IntentionStore` |
| `packages/ai-parrot/tests/memory/user/test_intentions.py` | CREATE | AC5, AC7–AC9, AC12, AC34 |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.memory.agent_memory.models import MemoryRequestScope               # memory/agent_memory/models.py:89
from parrot.memory.user.models import UserKnowledgeCandidate, UserKnowledgeCommand  # memory/user/models.py:131,186
from parrot.memory.user.store import UserMemoryStore                           # memory/user/store.py:118
from pydantic import BaseModel, ConfigDict, Field                              # pydantic v2
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/memory/user/store.py
class UserMemoryStore:
    async def transaction(self) -> AsyncIterator[aiosqlite.Connection]        # created by TASK-5952 (BEGIN IMMEDIATE, lock held)
    async def upsert(self, command: UserKnowledgeCommand, *, scope: MemoryRequestScope) -> UserMemoryReceipt  # line 417
    def _require_identity(scope: MemoryRequestScope) -> tuple[str, str, str]  # line 878 (static) — raises ValueError("missing_user_identity")
    def _knowledge_id(scope, event_id) -> str                                 # line 919 (static) — length-prefixed sha256 pattern to mirror

# packages/ai-parrot/src/parrot/memory/user/models.py
class UserKnowledgeCandidate(BaseModel):   # line 131 — kind, value, provenance, evidence_refs (non-empty), context, normalized_key=None
MAX_VALUE_CHARS = 2048                      # line 11 — the demotion value {"past_intention", "due_at"} fits
class UserMemoryReceipt: status Literal["applied", "duplicate", "conflict", "ignored", "storage_unavailable"]  # line 220

# DDL created by TASK-5952 (spec §2):
#   user_intentions(intention_id PK, tenant_id, agent_id, user_id, due_at, expires_at, updated_at, payload)
```

### Does NOT Exist
- ~~`ProspectiveIntention`, `IntentionStore`, `memory/user/intentions.py`~~: 0 matches under `memory/`.
- ~~`UserKnowledge.kind == "intention"`~~: the Literal keeps its four values. Demotion uses `kind="fact"` (§8 R1).
- ~~terminal intention rows (`fulfilled`/`canceled`/`expired`)~~: deleted, not kept (§8 R4).
- ~~`MemoryRequestScope.timezone`~~: there is none. `due_at` must be an aware datetime from the caller.
- ~~calling `upsert` inside `store.transaction()`~~: the lock is not re-entrant, so it deadlocks (spec §7).

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/memory/user/intentions.py", "action": "CREATE"},
    {"path": "packages/ai-parrot/tests/memory/user/test_intentions.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/memory/user/store.py#UserMemoryStore.upsert",
    "sym:packages/ai-parrot/src/parrot/memory/user/store.py#UserMemoryStore._require_identity",
    "sym:packages/ai-parrot/src/parrot/memory/user/models.py#UserKnowledgeCandidate",
    "sym:packages/ai-parrot/src/parrot/memory/user/models.py#UserKnowledgeCommand"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Every method calls `UserMemoryStore._require_identity(scope)` before any SQL, and every statement binds the identity triple.
- Store `due_at`/`expires_at` as `astimezone(timezone.utc).isoformat()` so lexical order equals time order.
- `intention_id`: a length-prefixed sha256 over `(tenant_id, agent_id, user_id, event_id)`, like `_knowledge_id` (`store.py:919-926`), prefixed `ui-`.
- `create`: validate first (statement stripped, 1..500 chars; `due_at.utcoffset()` not `None`; `due_at > now`). Then, inside one transaction: an existing `intention_id` returns `duplicate`; `max_open` unexpired rows return `ignored`; otherwise insert with `revision=0` and `expires_at = due_at + grace`.
- `sweep_expired`: read the expired rows in one `transaction()`. For each, call `upsert` **outside** any transaction, with `event_id="intention-demote:<intention_id>"`. The candidate is `kind="fact"`, `provenance="explicit"`, value `{"past_intention": statement, "due_at": iso}` and the intention's `evidence_refs`. Delete the row in a short transaction when the receipt is `applied`, `duplicate` or `ignored`. Keep it on `storage_unavailable` (or an exception). Return the number of rows removed. A repeat sweep is a no-op, and a forgotten demoted fact is not recreated, because suppression makes `upsert` return `ignored` (AC9).
- `open` excludes expired rows (`expires_at > now`) and, with `horizon`, keeps `due_at <= now + horizon`. Order by `due_at, intention_id`.
- `reschedule`/`complete`: compare-and-swap on `revision` (`conflict` when stale, `ignored` when unknown). `reschedule` revalidates `due_at` like `create` and bumps `revision`.
- `self.logger = logging.getLogger(__name__)`; never log statements.

---

## Implementation Blueprint

### Steps (in order)
1. Write both models exactly as spec §2. *Why*: the toolkit and context source read their fields.
2. Write `IntentionStore.__init__` and a private `_intention_id(scope, event_id)` helper. *Why*: a deterministic id gives a `duplicate` on retry.
3. Implement `create`, `open`, `reschedule`, `complete` and `cancel` on `store.transaction()`. *Why*: one lock and one connection with the user plane.
4. Implement `sweep_expired` with `upsert` called outside the transaction. *Why*: the non-re-entrant lock (spec §7).
5. Write the tests, including the Virtual Week scenario. *Why*: AC5, AC7–AC9, AC12, AC34.

### `packages/ai-parrot/src/parrot/memory/user/intentions.py` (CREATE)
```python
"""Open, time-triggered user intentions (FEAT-942 M3); lifecycle lives in code, not in the model."""

from __future__ import annotations

import hashlib
import logging
from datetime import datetime, timedelta, timezone
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from parrot.memory.agent_memory.models import MemoryRequestScope
from parrot.memory.user.models import UserKnowledgeCandidate, UserKnowledgeCommand
from parrot.memory.user.store import UserMemoryStore


class ProspectiveIntention(BaseModel):
    """One open intention of one user."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    intention_id: str
    tenant_id: str
    agent_id: str
    user_id: str
    statement: str = Field(min_length=1, max_length=500)
    due_at: datetime
    expires_at: datetime
    evidence_refs: tuple[str, ...]
    created_at: datetime
    updated_at: datetime
    revision: int


class IntentionReceipt(BaseModel):
    """Outcome of one intention mutation."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    intention_id: str | None = None
    revision: int | None = None
    status: Literal["applied", "duplicate", "conflict", "ignored"]


class IntentionStore:
    """Open intentions of one user; every method checks identity before any SQL."""

    def __init__(self, store: UserMemoryStore, *, grace: timedelta, max_open: int = 50) -> None:
        """Share the user store's connection through ``store.transaction()``."""
        self._store = store
        self._grace = grace
        self._max_open = max_open
        self.logger = logging.getLogger(__name__)

    @staticmethod
    def _intention_id(scope: MemoryRequestScope, event_id: str) -> str:
        """Derive a stable id from the identity triple and the retry-stable event id."""
        digest = hashlib.sha256()
        for value in (scope.tenant_id, scope.agent_id, scope.user_id or "", event_id):
            encoded = value.encode("utf-8")
            digest.update(len(encoded).to_bytes(4, "big"))
            digest.update(encoded)
        return f"ui-{digest.hexdigest()}"

    async def create(
        self, *, scope: MemoryRequestScope, event_id: str, statement: str, due_at: datetime, now: datetime
    ) -> IntentionReceipt:
        """Insert one intention; ``expires_at`` = ``due_at`` + grace; evidence is ``("event:<event_id>",)``.

        ``intention_id`` is derived from the identity triple and ``event_id``; a repeated
        ``event_id`` returns ``duplicate``. ``ignored`` when the user already has ``max_open``.

        Raises:
            ValueError: missing user identity, blank or over-long statement, naive ``due_at``,
                or ``due_at`` not after ``now``.
        """
        identity = UserMemoryStore._require_identity(scope)
        # FILL IN: validation, then one transaction: duplicate -> max_open -> INSERT — bounded by AC5

    async def open(
        self, *, scope: MemoryRequestScope, now: datetime, horizon: timedelta | None = None, limit: int = 20
    ) -> list[ProspectiveIntention]:
        """Return unexpired intentions ordered by ``due_at``; with ``horizon`` only those due by ``now + horizon``."""
        identity = UserMemoryStore._require_identity(scope)
        # FILL IN: SELECT payload ... ORDER BY due_at, intention_id LIMIT ? — bounded by AC12

    async def reschedule(
        self, intention_id: str, *, scope: MemoryRequestScope, expected_revision: int, due_at: datetime, now: datetime
    ) -> IntentionReceipt:
        """Move ``due_at`` (and ``expires_at``) and bump ``revision``; ``conflict`` on a stale revision, ``ignored`` when unknown."""
        identity = UserMemoryStore._require_identity(scope)
        # FILL IN

    async def complete(self, intention_id: str, *, scope: MemoryRequestScope, expected_revision: int) -> IntentionReceipt:
        """Delete a fulfilled intention; ``conflict`` on a stale revision, ``ignored`` when unknown."""
        identity = UserMemoryStore._require_identity(scope)
        # FILL IN — bounded by AC7

    async def cancel(self, intention_id: str, *, scope: MemoryRequestScope) -> IntentionReceipt:
        """Delete an intention without leaving a record; ``ignored`` when unknown."""
        identity = UserMemoryStore._require_identity(scope)
        # FILL IN — bounded by AC7

    async def sweep_expired(self, *, scope: MemoryRequestScope, now: datetime) -> int:
        """Demote every intention with ``expires_at <= now`` and return how many rows were removed.

        For each: ``UserMemoryStore.upsert`` of an explicit ``fact`` with event_id
        ``intention-demote:<intention_id>``, value ``{"past_intention": statement, "due_at": iso}``
        and the intention's evidence; then the row is deleted whatever the receipt
        (``applied``/``duplicate``: demoted; ``ignored``: the claim was forgotten).
        A ``storage_unavailable`` upsert leaves the row for the next sweep.
        Idempotent across crashes and concurrent callers.
        """
        identity = UserMemoryStore._require_identity(scope)
        # FILL IN: read expired rows in transaction(); upsert OUTSIDE it; delete per row — bounded by AC8, AC9
```
**Why this shape**: signatures and docstrings are copied from spec §3 Module 3 and are not
renegotiable. The id helper mirrors `_knowledge_id`, so ids are collision-safe across the identity
triple. Every SQL body is a `FILL IN` bounded by the Key Constraints above.

### `packages/ai-parrot/tests/memory/user/test_intentions.py` (CREATE)
```python
"""Prospective intention store (FEAT-942 M3) over a real SQLite file."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from parrot.memory.agent_memory.models import MemoryRequestScope
from parrot.memory.user.intentions import IntentionStore
from parrot.memory.user.store import UserMemoryStore

NOW = datetime(2026, 12, 7, 9, 0, tzinfo=timezone.utc)  # a Monday


def _scope(*, user_id: str | None = "user-1", agent_id: str = "agent-1") -> MemoryRequestScope:
    return MemoryRequestScope(tenant_id="tenant-1", agent_id=agent_id, user_id=user_id, session_id="session-1",
                              turn_id="turn-1", identity_provenance="runtime_derived")


async def test_create_validates_due_at(tmp_path: Path) -> None:
    """Naive or past datetime and blank statement raise; valid input is stored in UTC (AC5)."""
    # FILL IN


async def test_create_is_idempotent_and_capped(tmp_path: Path) -> None:
    """Same event_id -> duplicate; over max_open -> ignored."""
    # FILL IN


async def test_open_horizon_and_isolation(tmp_path: Path) -> None:
    """Due and upcoming selection; another agent or user sees nothing (AC12)."""
    # FILL IN


async def test_reschedule_complete_cancel(tmp_path: Path) -> None:
    """CAS on revision; rows deleted on complete and cancel (AC7)."""
    # FILL IN


async def test_sweep_demotes_to_fact_once(tmp_path: Path) -> None:
    """Expired row -> one explicit fact; a second sweep is a no-op (AC8)."""
    # FILL IN


async def test_sweep_respects_forget_suppression(tmp_path: Path) -> None:
    """A forgotten demoted fact is not recreated by a replayed sweep (AC9)."""
    # FILL IN: sweep, forget the fact, re-insert the same intention row via SQL, sweep again


async def test_virtual_week_scenario(tmp_path: Path) -> None:
    """Seven simulated days with an explicit now: due, rescheduled, completed, cancelled, expired (AC34).

    Original data in the style of PM-Bench's Virtual Week; nothing is vendored (spec §8 Q4).
    """
    # FILL IN: grace=timedelta(hours=72); create ~5 intentions on day 0 with different due days; loop
    #   day in range(7): now = NOW + timedelta(days=day); apply the day's scripted action (reschedule /
    #   complete / cancel), run sweep_expired, then assert open(now=now, horizon=timedelta(hours=24))
    #   returns exactly that day's expected id set; at the end assert every expired intention produced
    #   exactly one fact (store.list) and the rest produced none
```

### FILL IN checklist
- [ ] `intentions.py`: the six method bodies, per the Key Constraints.
- [ ] `test_intentions.py`: the seven test bodies; the Virtual Week script with a per-day expected set (AC34).

---

## Acceptance Criteria

- [ ] AC5: `create` refuses a datetime without offset and a past datetime; a valid one is stored in UTC.
- [ ] AC7: complete and cancel leave no row.
- [ ] AC8: an intention past `expires_at` produces exactly one explicit `fact` carrying its statement and due date, and its row is removed.
- [ ] AC9: forgetting that fact does not let a later sweep recreate it.
- [ ] AC12 (intentions part): intentions of one `(tenant_id, agent_id, user_id)` are never returned for another.
- [ ] AC34: over seven simulated days, every day's open intentions match the expected set and every expired intention yields exactly one `fact`.
- [ ] `ruff check` is clean.

## Validation Commands

- `pytest packages/ai-parrot/tests/memory/user/test_intentions.py -q`

---

## Test Specification

| Test | Asserts |
|---|---|
| `user/test_intentions.py::test_create_validates_due_at` | AC5 |
| `user/test_intentions.py::test_create_is_idempotent_and_capped` | duplicate / ignored |
| `user/test_intentions.py::test_open_horizon_and_isolation` | horizon, AC12 |
| `user/test_intentions.py::test_reschedule_complete_cancel` | CAS, AC7 |
| `user/test_intentions.py::test_sweep_demotes_to_fact_once` | AC8 |
| `user/test_intentions.py::test_sweep_respects_forget_suppression` | AC9 |
| `user/test_intentions.py::test_virtual_week_scenario` | AC34 |

---

## Agent Instructions

1. **Work in the feature worktree**: never on `base_branch`
   (`parrot sdd worktree ensure --slug memory-overlay --feature-id FEAT-942`).
2. **Read the spec** at `sdd/specs/memory-overlay.spec.md` (§2 Data Models, §3 Module 3, §7, §8 R1/R2/R4/Q4).
3. **Check dependencies**: TASK-5952 must be `done` (`transaction()` and the `user_intentions` table).
4. **Verify the Codebase Contract** before writing any code.
5. **Update status** in `sdd/tasks/index/memory-overlay.json` to `"in-progress"`.
6. **Implement** from the blueprint, completing every `# FILL IN:` marker.
7. **Verify**: run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src`.
8. **Commit the code**: stage only the files listed above.
9. **Close the task** with `scripts/sdd/close_task.sh TASK-5955 memory-overlay verified` from the worktree.
10. **Fill in the Completion Note**, then commit the SDD state.

---

## Completion Note


- Task: TASK-5955
- Feature: memory-overlay
- Implementation SHA: 4d5ebdf5e105eb56029b2941238bee8e8994a0de
- Closed at (UTC): 2026-12-03T18:32:08+00:00
- Fix commits: 4d5ebdf5e105eb56029b2941238bee8e8994a0de

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 471.5s · Tokens: n/a |

Feature review follow-up: fix commit 4a81e3b868 (atomic per-row demotion, create-time check); feedback coder-feedback:dcdc14f0d3751af085d70999; memory tests 682 passed, 7 skipped.
