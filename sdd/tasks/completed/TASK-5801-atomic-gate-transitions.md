# TASK-5801: Atomic gate transitions — `compare_and_put` in the GateStore contract

**Feature**: FEAT-918 — atomic gate transitions (compare-and-set in the GateStore contract)
**Spec**: `sdd/specs/fixgroup-54a7f0682918.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:b00e0323a8f8`

---

## Context

`GateHost.resolve()` and `GateHost.recover()` read a gate, check `status == "pending"` and `put()` the new copy as two
separate store calls. With a durable store shared between processes, two resolvers can both win and `recover()` can
overwrite an `approved` record with `expired` (spec §1). This task adds an atomic conditional write to the store
contract, implements it in both durable stores, and routes every host transition through it (spec §2).

---

## Scope

- `GateStore` Protocol: new `compare_and_put(record, *, expected_status) -> bool`.
- `SQLiteGateStore.compare_and_put`: one `UPDATE … WHERE gate_id = ? AND status = ?`; `True` iff `rowcount == 1`.
- `RedisGateStore.compare_and_put`: one `EVAL` of a module-level Lua script (`GET`, compare `status`, `SET`,
  `SADD`/`SREM` both pending sets); `True` iff it returned 1.
- `_SessionGateStore.compare_and_put` (in-memory check-and-assign, no `await` in between) — conformance only.
- `GateHost._transition(updated) -> bool` used by `resolve()` (lost race → `GateError(NOT_PENDING)`) and `recover()`
  (lost race → skip: no write, no event, not returned). A store without `compare_and_put` falls back to
  read-check-write and logs one WARNING per host.
- New test module `tests/flows/gates/test_gate_cas.py` (sqlite / redis-with-fake-client / live redis).
- `wiki/flows/generic-gate-host.md`: document the method, per-backend atomicity, and the legacy fallback.

**NOT in scope**: Redis Cluster key co-location; `SessionHost` sequencing; `GateHost.open()`; editing the existing test
doubles (they keep working through the fallback); HelixDB.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/bots/flows/core/gates/models.py` | MODIFY | Protocol method |
| `packages/ai-parrot/src/parrot/bots/flows/core/gates/host.py` | MODIFY | `_transition`; resolve/recover use it |
| `packages/ai-parrot/src/parrot/bots/flows/core/gates/stores/sqlite.py` | MODIFY | conditional UPDATE |
| `packages/ai-parrot/src/parrot/bots/flows/core/gates/stores/redis.py` | MODIFY | Lua compare-and-set |
| `packages/ai-parrot/src/parrot/flows/dev_loop/session_state.py` | MODIFY | `_SessionGateStore.compare_and_put` |
| `packages/ai-parrot/tests/flows/gates/test_gate_cas.py` | CREATE | race + contract tests |
| `wiki/flows/generic-gate-host.md` | MODIFY | Stores section + resolve/recover bullets |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.bots.flows.core.gates import GateError, GateErrorCode, GateEvent, GateHost, GateRecord, GateSpec, GateStore  # gates/__init__.py:3-14
from parrot.bots.flows.core.gates import register_gate_kind  # gates/__init__.py:4
from parrot.bots.flows.core.gates.models import GateStatusValue  # models.py:10
from parrot.bots.flows.core.gates.stores import RedisGateStore, SQLiteGateStore  # stores/__init__.py:11-12
from redis.asyncio import Redis  # tests/unit/storage/test_chat_storage_hot_tier_seed.py:39
```

### Existing Signatures to Use
```python
# gates/models.py
GateStatusValue = Literal["pending", "approved", "rejected", "expired"]  # :10
@runtime_checkable
class GateStore(Protocol):  # :86-87
    async def put(self, record: GateRecord) -> None: ...  # :90
    async def get(self, gate_id: str) -> GateRecord | None: ...  # :93
    async def pending(self, owner: str | None = None) -> list[GateRecord]: ...  # :96

# gates/host.py
class GateHost:  # :23
    def __init__(self, store: GateStore, *, notifier=None, pre_reviewer=None) -> None:  # :26 (sets self.logger at :44)
    async def resolve(self, gate_id, resolution, *, resolved_by, comment="", answers=None) -> GateRecord:  # :99
        # :123 record = await self.store.get(gate_id) ; :124-127 NOT_FOUND / NOT_PENDING ; :138 await self.store.put(resolved)
    async def recover(self, *, now: float | None = None) -> list[GateRecord]:  # :142
        # :153 for record in await self.store.pending(): ... :169 await self.store.put(updated) ; :170 _emit ; :171 append
    async def _emit(self, event: GateEvent) -> None:  # :194

# gates/stores/sqlite.py
class SQLiteGateStore:  # :13 — self.path; every method opens `aiosqlite.connect(self.path)` and calls `_initialize`
    async def _initialize(self, connection: aiosqlite.Connection) -> None:  # :21
    async def put(self, record: GateRecord) -> None:  # :34
    async def get(self, gate_id: str) -> GateRecord | None:  # :53

# gates/stores/redis.py
class RedisGateStore:  # :11 — self.client (async redis), self.prefix
    def _key(self, gate_id: str) -> str:  # :20
    def _pending_key(self, owner: str | None = None) -> str:  # :24
    async def get(self, gate_id: str) -> GateRecord | None:  # :41

# flows/dev_loop/session_state.py
class _SessionGateStore:  # :1355 — self.records: Dict[str, GateRecord]
    async def put(self, record: GateRecord) -> None:  # :1367
    async def get(self, gate_id: str) -> Optional[GateRecord]:  # :1371
```

### Does NOT Exist
- ~~`GateStore.compare_and_put`~~ — added by this task.
- ~~`GateErrorCode.CONFLICT`~~ — a lost race is the existing `NOT_PENDING`.
- ~~`fakeredis`~~ — not installed; use an in-process fake client or `TEST_REDIS_URL`.
- ~~`GateStore.delete`~~ — stores never delete.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/bots/flows/core/gates/models.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/bots/flows/core/gates/host.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/bots/flows/core/gates/stores/sqlite.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/bots/flows/core/gates/stores/redis.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/flows/dev_loop/session_state.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/flows/gates/test_gate_cas.py", "action": "CREATE"},
    {"path": "wiki/flows/generic-gate-host.md", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/bots/flows/core/gates/models.py#GateStore",
    "sym:packages/ai-parrot/src/parrot/bots/flows/core/gates/host.py#GateHost.resolve",
    "sym:packages/ai-parrot/src/parrot/bots/flows/core/gates/host.py#GateHost.recover"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- The two durable implementations must be ONE store operation each (single SQL statement; single `EVAL`).
- `resolve()` keeps its first-read `NOT_FOUND` / `NOT_PENDING` checks; only the write changes.
- `recover()` must not `_emit` or return a record whose transition lost.
- Fallback for stores without `compare_and_put`: `getattr(self.store, "compare_and_put", None)`; warn once per host
  (instance flag), then get-check-put.
- Live Redis tests: `TEST_REDIS_URL`; database ≤ 3 → `pytest.fail`; unset or unreachable → `pytest.skip`
  ("ENVIRONMENTAL SKIP, not a pass"); per-test `prefix=f"test:gates:{uuid4().hex}"`; delete every key under it in
  teardown. Pattern: `tests/unit/storage/test_chat_storage_hot_tier_seed.py:27-70`.
- `black` line length 120; Google docstrings; strict type hints.

### References in Codebase
- `tests/flows/gates/test_store_contract.py` — `FakeAsyncRedis`, `make_record` shape to mirror.
- `tests/flows/gates/test_gate_host.py` — `gate_spec` / `register_gate_kind` usage for host tests.

---

## Implementation Blueprint

### `gates/models.py` (MODIFY, after `pending` at :96)
```python
    async def compare_and_put(self, record: GateRecord, *, expected_status: GateStatusValue) -> bool:
        """Atomically persist ``record`` iff the stored record with its gate_id has ``expected_status``.

        Returns:
            True when the record was written; False when it is missing or its stored status differs.
        """
```

### `gates/host.py` (MODIFY)
```python
    async def _transition(self, updated: GateRecord) -> bool:
        """Write ``updated`` only while the stored gate is still pending (compare-and-set)."""
        compare_and_put = getattr(self.store, "compare_and_put", None)
        if compare_and_put is not None:
            return bool(await compare_and_put(updated, expected_status="pending"))
        # legacy three-method store: warn once, then get · check · put (not atomic)
        ...
# resolve(): replace `await self.store.put(resolved)` (:138) with
#     if not await self._transition(resolved):
#         raise GateError(GateErrorCode.NOT_PENDING, gate_id)
# recover(): replace `await self.store.put(updated)` (:169) with
#     if not await self._transition(updated):
#         continue
```

### `gates/stores/sqlite.py` (MODIFY)
```python
    async def compare_and_put(self, record: GateRecord, *, expected_status: GateStatusValue) -> bool:
        # UPDATE gates SET owner = ?, status = ?, opened_at = ?, body = ? WHERE gate_id = ? AND status = ?
        # commit; return cursor.rowcount == 1
```

### `gates/stores/redis.py` (MODIFY)
```python
_COMPARE_AND_PUT_LUA = """..."""  # KEYS: record, pending, pending:<owner>; ARGV: json, expected, new status, gate_id

    async def compare_and_put(self, record: GateRecord, *, expected_status: GateStatusValue) -> bool:
        result = await self.client.eval(_COMPARE_AND_PUT_LUA, 3, self._key(record.gate_id), self._pending_key(),
                                        self._pending_key(record.owner), record.model_dump_json(), expected_status,
                                        record.status, record.gate_id)
        return bool(int(result))
```

### FILL IN checklist
- [ ] docstrings on every new method / class in the test module
- [ ] wiki page: replace the "Any object with put, get and pending" sentence; note cross-process first-writer-wins

---

## Acceptance Criteria

- [ ] All four §4 tests pass for `sqlite` and `redis`; the `redis-live` cases pass against a real Redis when
      `TEST_REDIS_URL` is set (otherwise they skip).
- [ ] The race tests fail against the pre-change `host.py` (mutation check: restore the bare `put` calls).
- [ ] Every Validation Contract test passes with `PYTHONPATH=packages/ai-parrot/src`.
- [ ] `ruff check` passes on the changed Python files; `parrot sdd techwiki check` reports no problem for the page.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/gates/test_gate_cas.py packages/ai-parrot/tests/flows/gates/test_gate_host.py packages/ai-parrot/tests/flows/gates/test_store_contract.py packages/ai-parrot/tests/flows/gates/test_store_redis.py packages/ai-parrot/tests/flows/gates/test_gate_models.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/test_runner_gate_store.py packages/ai-parrot/tests/flows/dev_loop/test_gate_upgrade_inflight.py packages/ai-parrot/tests/experts/test_stage_node.py packages/ai-parrot/tests/experts/test_integration_stages.py -q`

---

## Test Specification

See spec §4 Unit Tests and Integration Tests.

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`.
2. **Verify the Codebase Contract** before writing code.
3. **Update the per-spec index** → `"in-progress"` with `started_at`.
4. **Implement** following the scope, the codebase contract, and the notes above.
5. **Verify** all acceptance criteria are met.
6. **Close** with `scripts/sdd/close_task.sh` (from a worktree), fill in the Completion Note.

---

## Completion Note

Implemented by `/sdd-fix` (claude-code, 2026-12-01) in commit `8dbb740314`, resolving `issue:b00e0323a8f8`.

- `GateStore.compare_and_put(record, *, expected_status) -> bool` added to the Protocol. `SQLiteGateStore`: one
  `UPDATE … WHERE gate_id = ? AND status = ?` (`rowcount == 1`). `RedisGateStore`: one `EVAL` of
  `_COMPARE_AND_PUT_LUA` (GET, `cjson` status compare, SET, SADD/SREM both pending sets). `_SessionGateStore`:
  in-memory check-and-assign.
- `GateHost._transition` is the only write path of `resolve()` (lost race → `NOT_PENDING`) and `recover()` (lost race
  → skipped, no event, not returned). Stores without `compare_and_put` fall back to read-check-write with one WARNING
  per host, so the existing duck-typed test doubles (dev-loop, experts) needed no edits.
- `tests/flows/gates/test_gate_cas.py`: 21 cases over sqlite / redis (client fake emulating the script) / session /
  live Redis. Live cases ran against a throwaway `redis:7` (7.4.11) container on port 6393 with
  `TEST_REDIS_URL=redis://localhost:6393/15`: 21 passed. Without `TEST_REDIS_URL` they skip (environmental).
- Mutation checks: restoring the pre-change `host.py` fails 13 cases (every race test on every backend, plus the
  fallback warning test); disabling the Lua status comparison fails the 4 live compare-and-set/race cases.
- Validation Contract: 72 passed with live Redis; 67 passed + 5 environmental skips without it.
  `ruff check` and `black -l 120 --check` clean (all touched files were black-clean before).
  `parrot sdd techwiki check --spec …` → `Docs: required — ok` (`wiki/flows/generic-gate-host.md` updated).
