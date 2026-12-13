# TASK-5804: RedisVectorBackend matches unset dimensions (INDEXEMPTY + migration) and stores atomically

**Feature**: FEAT-921 — bots-base-fixes
**Spec**: `sdd/specs/bots-base-fixes.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:ccf7419d7d6c`, `issue:f36630fccd91`

---

## Context

Spec §2 M3. The index created by `RedisVectorBackend.configure()` (`memory/episodic/backends/redis_vector.py:249-302`)
has no `INDEXEMPTY`, so a `None` namespace value cannot be queried and `_matches_unset_dimension` (`:66`) makes
`search_similar` (`:398`), `get_recent` (`:510`) and `count` (`:703`) return nothing (`issue:ccf7419d7d6c`).
Finding (d) of `issue:f36630fccd91`: `store()` is `HSETNX` then `HSET` (`:359-365`), so a failure in between leaves a
stub that every later write skips.

Verified live (Redis 8.12, RediSearch 8.12.01): legacy schema → `@user_id:{""}` fails `SEARCH_SYNTAX Use INDEXEMPTY`;
`FT.DROPINDEX idx` (no DD) + `FT.CREATE ... user_id TAG INDEXEMPTY` re-indexes the existing hash, the query matches it,
and `FT.INFO` `attributes` rows end with `b"INDEXEMPTY"`.

---

## Scope

- `configure()`: create with `INDEXEMPTY` on `model_id`, `user_id`, `session_id`, `room_id`, `crew_id`. On "already
  exists": read `FT.INFO`; migrate (drop without DD + re-create) when an optional dimension lacks `INDEXEMPTY` and the
  search module version is ≥ 21000; otherwise keep the index (and run `_ensure_model_index_field` as today). If the
  `INDEXEMPTY` create fails for another reason, create the legacy schema. Set `self._indexes_empty` accordingly
  (default `False` in `__init__`).
- Concurrency: an "Unknown index" error on drop is ignored; "already exists" on the re-create re-reads `FT.INFO`.
- `_namespace_clauses(namespace_filter) -> list[str] | None`: `None` value → `@f:{""}` when `_indexes_empty`, else
  return `None` (caller fails closed). Used by `search_similar`, `get_recent`, `count`. `_matches_unset_dimension`
  is kept as the fail-closed helper.
- `store()`: one `EVAL` of a write-once Lua script keyed on `created_at` (stub repaired); graceful on errors as today.
- Correct `wiki/memory/agent-memory.md:258`.
- Tests: fakes for create / migrate / legacy, clause building, atomic store; a live test gated by
  `PARROT_TEST_REDIS_STACK_URL`; remove the skipped placeholder `test_redis_live_index_migration_and_write_once_disclosed`.

**NOT in scope**: `update_metadata`, `delete_expired`, PgVector/FAISS/SQLite backends, reworking the `MODULE LIST`
RediSearch presence check beyond a version reader.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/memory/episodic/backends/redis_vector.py` | MODIFY | schema, migration, clauses, atomic store |
| `packages/ai-parrot/tests/memory/episodic/backends/test_redis_vector.py` | MODIFY | store via EVAL; configure paths; clauses |
| `packages/ai-parrot/tests/memory/dynamics/test_backend_scope.py` | MODIFY | `_MemoryRedis.eval`; drop the skipped live placeholder |
| `packages/ai-parrot/tests/memory/episodic/backends/test_redis_vector_live.py` | CREATE | live RediSearch evidence (skips without the env var) |
| `wiki/memory/agent-memory.md` | MODIFY | the Redis agent-level recall sentence (line 258) |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.memory.episodic.backends.redis_vector import RedisVectorBackend, _episode_to_hash, _hash_to_episode  # verified: test_backend_scope.py:16
from parrot.memory.episodic.models import EpisodicMemory, MemoryNamespace  # verified: test_backend_scope.py (models import)
import redis.asyncio as aioredis  # verified: redis_vector.py:224 (lazy import in configure)
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/memory/episodic/backends/redis_vector.py
_KEY_PREFIX = "ep:"  # line 28
def _escape_tag_value(value: Any) -> str:  # line 61
def _matches_unset_dimension(namespace_filter: dict[str, Any]) -> bool:  # line 66
def _episode_to_hash(episode: EpisodicMemory) -> dict[str, Any]:  # line 85 (unset dims stored as "")
class RedisVectorBackend:  # line 171
    def __init__(self, redis_url="redis://localhost:6379", index_name=_DEFAULT_INDEX, embedding_dim=384, hnsw_m=16, hnsw_ef_construction=200)  # line 198
    async def configure(self) -> None:  # line 213 (MODULE LIST :235, FT.CREATE :250-302, already-exists :306-308)
    async def _ensure_model_index_field(self) -> None:  # line 312
    async def store(self, episode: EpisodicMemory) -> str:  # line 343 (hsetnx :359, hset :362)
    async def search_similar(self, embedding, namespace_filter, top_k=5, score_threshold=0.3, include_failures_only=False)  # line 372
    async def get_recent(self, namespace_filter, limit=10, since=None)  # line 491
    async def count(self, namespace_filter) -> int:  # line 691
# packages/ai-parrot/tests/memory/dynamics/test_backend_scope.py
class _SearchRedis: ...  # line 98
class _MemoryRedis: ...  # line 114 (hsetnx/hset/hgetall)
def test_redis_live_index_migration_and_write_once_disclosed() -> None:  # line 405 (skipped placeholder)
# packages/ai-parrot/tests/memory/episodic/backends/test_redis_vector.py
def mock_redis() -> AsyncMock:  # line 54 fixture
class TestRedisVectorBackendStore:  # line 126 (asserts hset; to be updated to eval)
```

### Does NOT Exist
- ~~`RedisVectorBackend._indexes_empty`~~, ~~`_namespace_clauses`~~, ~~`_search_module_version`~~ — this task creates them.
- ~~fakeredis~~ — not installed; use hand-written fakes and the live test.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/memory/episodic/backends/redis_vector.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/memory/episodic/backends/test_redis_vector.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/memory/dynamics/test_backend_scope.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/memory/episodic/backends/test_redis_vector_live.py", "action": "CREATE"},
    {"path": "wiki/memory/agent-memory.md", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/memory/episodic/backends/redis_vector.py#RedisVectorBackend.configure",
    "sym:packages/ai-parrot/src/parrot/memory/episodic/backends/redis_vector.py#RedisVectorBackend.store",
    "sym:packages/ai-parrot/src/parrot/memory/episodic/backends/redis_vector.py#_matches_unset_dimension"
  ]
}
```

---

## Implementation Notes

- Empty-TAG query syntax needs `DIALECT 2` (already passed on every `FT.SEARCH`).
- Never drop an index the server cannot re-create with `INDEXEMPTY` (version gate before the drop).
- Lua: `if redis.call('HEXISTS', KEYS[1], 'created_at') == 1 then return 0 end redis.call('HSET', KEYS[1], unpack(ARGV)) return 1`.

---

## Implementation Blueprint

1. Schema builder `_index_schema(index_empty: bool) -> list[str]`; `configure()` per Scope.
2. `_search_module_version()` reading `MODULE LIST` rows as dicts (Redis 8) or flat lists (Redis Stack 7).
3. `_namespace_clauses()`; use it in the three query methods.
4. `store()` via `self._redis.eval(_STORE_ONCE_LUA, 1, key, *flat_pairs)`.
5. Tests + wiki line.

---

## Acceptance Criteria

- [ ] With an `INDEXEMPTY` index, `search_similar`/`get_recent`/`count` with `user_id=None, session_id=None` return the
      agent-level episodes and only them (live test).
- [ ] A legacy index is migrated once by `configure()`; documents survive; a second `configure()` does not drop again.
- [ ] Without `INDEXEMPTY` support the methods fail closed exactly as before.
- [ ] `store()` is a single `EVAL`; a stub hash (no `created_at`) is repaired; an existing episode is not overwritten.
- [ ] `ruff check` passes on the changed Python files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/memory/episodic/backends/test_redis_vector.py -q`
- `pytest packages/ai-parrot/tests/memory/dynamics/test_backend_scope.py -q`
- `pytest packages/ai-parrot/tests/memory/episodic/backends/test_redis_vector_live.py -q`

---

## Test Specification

```python
# test_redis_vector.py (append)
async def test_store_is_one_eval(...): ...
async def test_configure_creates_index_with_indexempty(...): ...
async def test_configure_migrates_legacy_index(...): ...
async def test_configure_keeps_legacy_index_on_old_search_module(...): ...
async def test_unset_dimension_becomes_empty_tag_clause(...): ...

# test_redis_vector_live.py (new; skips unless PARROT_TEST_REDIS_STACK_URL is set)
async def test_live_migration_and_unset_dimension_recall() -> None: ...
async def test_live_store_is_write_once_and_repairs_a_stub() -> None: ...
```

---

## Agent Instructions

Work in `feat-FEAT-921-bots-base-fixes`. Verify the contract, implement, run the Validation Commands with
`PYTHONPATH=packages/ai-parrot/src`, plus the live file with `PARROT_TEST_REDIS_STACK_URL=redis://localhost:6392/0`
against a throwaway `redis:8` container. Commit only the listed files, close with `scripts/sdd/close_task.sh`.

---

## Completion Note

**Completed**: 2026-12-01 · **Commit**: `80b3d5fbac` · **Verification**: verified

- `configure()` → `_create_or_migrate_index()`: `FT.CREATE` with `INDEXEMPTY` on `model_id`, `user_id`, `session_id`,
  `room_id`, `crew_id`. On "already exists" it reads `FT.INFO`; when an optional dimension lacks `INDEXEMPTY` and
  `MODULE LIST` reports search ≥ 21000 it runs `FT.DROPINDEX` (no `DD`) + `FT.CREATE`; a lost race ("already exists" on
  the re-create) re-reads `FT.INFO`. A server that rejects `INDEXEMPTY` gets the legacy schema; an old server keeps an
  existing legacy index (and `_ensure_model_index_field` as before). `_indexes_empty` records the outcome (default
  False) (`issue:ccf7419d7d6c`).
- `_namespace_clauses()` builds the TAG pre-filter for `search_similar`/`get_recent`/`count`: `None` on an optional
  dimension → `@field:{""}` when `_indexes_empty`; otherwise (or for a required dimension) the method fails closed as
  before via `_matches_unset_dimension`.
- `store()` is one `EVAL` of `_STORE_ONCE_LUA` (skip a hash with `created_at`, else `HSET` every pair), atomic and
  write-once; a stub left by the old `HSETNX` + `HSET` is completed (`issue:f36630fccd91` finding d).
- `MODULE LIST` rows are read as dicts (Redis 8) or flat lists (Redis Stack 7).
- `wiki/memory/agent-memory.md`: the Redis agent-level recall sentence corrected.
- Tests: `test_redis_vector.py` (one atomic EVAL; create / migrate-once / old-module keep / reject → legacy; clause
  building), `test_backend_scope.py` (`_MemoryRedis.eval`, stub repair, empty-TAG clauses on all three query methods;
  the skipped `test_redis_live_index_migration_and_write_once_disclosed` placeholder replaced by the live file),
  `test_redis_vector_live.py` (new). Two pre-existing B905 `zip()` findings in `test_redis_vector.py` fixed with
  `strict=True` (the file failed `ruff check` on dev).
- Live evidence: `docker run --rm --name sddfix-redis-g1 -p 6392:6379 redis:8` (Redis 8.12.0, search 8.12.01),
  `PARROT_TEST_REDIS_STACK_URL=redis://localhost:6392/0 pytest test_redis_vector_live.py` → 2 passed (legacy index
  migrated in place, agent-level recall returns only the unset-user/session episode through get_recent and
  search_similar, `FT.INFO` flags the five dimensions, a second configure does not drop again; write-once + stub repair).
  Without the env var the file skips.
- Mutation check: against the dev `redis_vector.py`, both live tests and all 6 new unit tests fail.
- Validation (PYTHONPATH=packages/ai-parrot/src): `test_redis_vector.py` + `test_backend_scope.py` → 36 passed,
  1 skipped (the pgvector live placeholder); live file → 2 passed.
