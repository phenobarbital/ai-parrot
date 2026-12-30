# TASK-6927: Use a legacy crew key only for the default tenant's own crew

**Feature**: FEAT-1100 — Crew Redis Persistence Fixes
**Spec**: `sdd/specs/crew-redis-persistence-fixes.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:1e6123f22ebd`

---

## Context

Implements spec §3 Module 1. The legacy key `crew:{name}` can be another tenant's own key.

## Scope

**Ladder**: R7 · reuses `CrewRedis._normalize_tenant` (redis_persistence.py:121) · est. 60 LOC

- Add `_legacy_owner()` and `_get_owned_legacy()`.
- `load_crew`, `crew_exists`: treat a foreign legacy value as absent.
- `delete_crew`: check the legacy value before the first delete.
- `snapshot_crew` / `delete_snapshot`: never return or delete a foreign legacy value.
- README key-format note and tests.

**NOT in scope**: the reverse direction and reserved names (spec §1 Non-Goals); the key format.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/crew/redis_persistence.py` | MODIFY | ownership check |
| `packages/ai-parrot-server/src/parrot/handlers/crew/README_REDIS_PERSISTENCE.md` | MODIFY | legacy key rule |
| `packages/ai-parrot-server/tests/unit/test_crew_redis_snapshot.py` | MODIFY | tests |

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from redis.exceptions import ResponseError  # redis-py; GET on a non-string key
from parrot.handlers.crew.redis_persistence import CrewRedis, CrewRedisCleanupResult  # verified: packages/ai-parrot-server/tests/unit/test_crew_redis_snapshot.py:10
```

### Existing Signatures to Use
```python
# packages/ai-parrot-server/src/parrot/handlers/crew/redis_persistence.py
def _get_legacy_key(self, name: str) -> str  # line 145
async def load_crew(self, name, tenant=None) -> Optional[CrewDefinition]  # line 371
async def delete_crew(self, name, tenant=None) -> bool  # line 437
```

### Does NOT Exist
- `CrewRedis._legacy_owner` before this task
- `fakeredis` — not installed

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-server/src/parrot/handlers/crew/redis_persistence.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/src/parrot/handlers/crew/README_REDIS_PERSISTENCE.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/tests/unit/test_crew_redis_snapshot.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/handlers/crew/redis_persistence.py#CrewRedis.load_crew",
    "sym:packages/ai-parrot-server/src/parrot/handlers/crew/redis_persistence.py#CrewRedis.delete_crew",
    "sym:packages/ai-parrot-server/src/parrot/handlers/crew/redis_persistence.py#CrewRedis.crew_exists",
    "sym:packages/ai-parrot-server/src/parrot/handlers/crew/redis_persistence.py#CrewRedis.snapshot_crew",
    "sym:packages/ai-parrot-server/src/parrot/handlers/crew/redis_persistence.py#CrewRedis.delete_snapshot"
  ]
}
```

## Implementation Blueprint

### Steps (in order)
1. Add the helpers — *why*: five methods need one rule.
2. Switch the call sites; in `delete_crew` read before deleting — *why*: an outage must not leave a half-deleted crew.

### `packages/ai-parrot-server/src/parrot/handlers/crew/redis_persistence.py` (MODIFY)
```python
# occurrences: 1 — BEFORE `def _get_legacy_list_key(self) -> str:` (redis_persistence.py:148)
def _legacy_owner(self, raw: str) -> tuple[str, str] | None:
    """Return the (name, tenant) recorded in a stored payload, or None when it cannot be read."""
    # FILL IN: json.loads, dict check, tenant normalized — bounded by AC6

async def _get_owned_legacy(self, name: str) -> str | None:
    """Return the legacy payload of ``name`` only when it is the default tenant's own."""
    # FILL IN: ResponseError means not ours — bounded by AC4
```
**Why**: the payload records its owner; a prefix parsed from the name would refuse legitimate `:` names.

### `packages/ai-parrot-server/src/parrot/handlers/crew/README_REDIS_PERSISTENCE.md` (MODIFY)
```markdown
<!-- occurrences: 1 — extend the paragraph `An absent tenant normalizes to` (line 166) -->
```
**Why**: it documents the fallback.

### `packages/ai-parrot-server/tests/unit/test_crew_redis_snapshot.py` (MODIFY)
```python
# occurrences: 1 — extend FakeRedis after `async def smembers(` (line 26) with exists/delete/srem/scard
# FILL IN: tests of spec §4 — bounded by AC1-AC6
```
**Why**: the file already owns the Redis double.

### FILL IN checklist
- [ ] `_legacy_owner` — bounded by AC6
- [ ] `_get_owned_legacy` — bounded by AC4
- [ ] tests — bounded by AC1-AC6

## Acceptance Criteria

Covers: AC1, AC2, AC3, AC4, AC5, AC6, AC10

- [ ] Scope implemented; no file outside the table changed
- [ ] Validation Commands pass and `ruff check` is clean on the changed files

## Validation Commands

- `pytest packages/ai-parrot-server/tests/unit/test_crew_redis_snapshot.py -q`
- `pytest packages/ai-parrot-server/tests/unit/test_crew_redis_legacy_payloads.py -q`
- `pytest packages/ai-parrot-server/tests/unit/test_crew_definition_storage.py -q`

## Completion Note

Implemented as specified. The new tests failed on the unfixed code (load, delete, index keys). Also run against a real Redis (db 15, throwaway key prefix), including the cleanup script. Left out and filed: issue:3440f5af9ecb, issue:7f574c0f7e77.

Verification: Validation Commands pass; `ruff check` and the shared lint pass are clean.
