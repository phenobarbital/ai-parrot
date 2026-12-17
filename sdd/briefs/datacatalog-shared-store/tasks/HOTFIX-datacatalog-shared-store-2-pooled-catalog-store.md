# HOTFIX-datacatalog-shared-store-2: Pool catalog connections on shared stores and verify adoption rows in one query

**Feature**: datacatalog-shared-store — from_config() catalogs cannot borrow catalog snapshots
**Spec**: `sdd/briefs/datacatalog-shared-store.brief.md`
**Status**: pending
**Priority**: medium
**Estimated effort**: M (2-4h)
**Depends-on**: HOTFIX-datacatalog-shared-store-1
**Assigned-to**: unassigned
**Discovered-from**: owner request 2026-12-17

---

## Context

On every operation, `PgCatalogStore` opens a new connection. Snapshot adoption re-reads one stored row per binding on every turn. Measured against production from a workstation:

- opening a connection, running `SELECT 1` and closing it took 1.3–1.5 s;
- `SELECT 1` on an open connection took about 95 ms;
- one adoption with 2 rows cost about 1.3 s per turn.

Task 1 gives every process a single shared store per DSN, so that store can own a small pool. The brief has the full table.

## Scope

1. In `packages/ai-parrot/src/parrot/datacatalog/pg.py`:
   - **Constructor.** Change it to `__init__(self, dsn: str | None = None, *, pool_size: int = 0, pool_idle_seconds: float = 300.0)`:
     - keep `self.pool_size = max(0, int(pool_size))` and `self.pool_idle_seconds`;
     - add the private state `_pool`, `_pool_loop`, `_pool_lock` and `_pool_retry_at`.
   - **`_pool_for_running_loop()`**. It returns None when any of these holds:
     - `pool_size == 0`;
     - `time.monotonic() < _pool_retry_at`;
     - the pool belongs to another event loop.

     Otherwise it creates the pool once. An `asyncio.Lock` created on that loop guards the creation, so concurrent first calls build one pool:
     - `AsyncPool("pg", dsn=self.dsn, min_size=1, max_clients=self.pool_size, max_inactive_timeout=self.pool_idle_seconds)`;
     - then `await pool.connect()`.

     On failure it logs one warning that carries the exception type only, with no DSN. It then sets `_pool_retry_at = monotonic() + 60` and returns None.
   - **`_connection()`** (`contextlib.asynccontextmanager`). It yields:
     - `pool.acquire()`'s connection when a pool is available;
     - otherwise the connection from `async with await self._get_db().connection() as conn`, exactly as today.

     Keep `_get_db`, because tests patch it.
   - **Operations.** Replace each `async with await db.connection() as conn:` in `ensure_schema`, `get`, `list`, `save` and `delete` with `async with self._connection() as conn:`. These are at `pg.py:231, 249, 295, 329, 369, 418`.
   - **`async def get_many(self, entry_ids: Iterable[str]) -> dict[str, CatalogEntry]`**:
     - call `_ensure_readable()`;
     - map the ids through `_as_uuid` and skip those that give None;
     - run one `fetch_all` of `SELECT {_COLUMNS} FROM navigator.data_catalog WHERE entry_id = ANY($1::uuid[])`, with the UUID list bound as one parameter;
     - return the rows keyed by the caller's id strings;
     - for an empty input, or an input with no valid id, return `{}` without a query.
   - **`async def aclose(self) -> None`**:
     - if the pool belongs to the running loop, close it (`await pool.wait_close(gracefully=True, timeout=5)`);
     - in every case, drop the reference;
     - it is idempotent.
   - **`PgCatalogStore.shared()`** (from task 1) creates stores with these settings:
     - `pool_size` from `DATA_CATALOG_POOL_SIZE`: unset or empty gives 4, and `0` disables the pool;
     - `pool_idle_seconds` from `DATA_CATALOG_POOL_IDLE_SECONDS`: unset or empty gives 300.

     Read them with `navconfig.config.get`. Do not write `config.get(...) or 4`: that turns `0` into 4.
   - **`async def close_shared_catalog_stores() -> None`**. It calls `aclose()` on every registered store and keeps the registry entries. A later call reopens its pool lazily.
2. In `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py`, `DatasetManager._load_stored_catalog_rows`:
   - When `callable(getattr(store, "get_many", None))`, call it once.
   - If it raises an `Exception`, log the existing warning (`"Catalog snapshot binding could not be verified: %s"` with the type name) and return `{}`, so adoption fails closed.
   - Otherwise keep today's per-id `gather` (`InMemoryCatalogStore` and custom stores).
3. In `packages/ai-parrot-server/src/parrot/manager/manager.py`, `BotManager.setup`:
   - Right after `self.app.on_cleanup.append(self._cleanup_all_bots)`, register `self.app.on_cleanup.append(self._close_catalog_stores)`. Pools then close after the bots' own cleanup.
   - Add `async def _close_catalog_stores(self, app: web.Application) -> None`. It awaits `close_shared_catalog_stores()`, and logs a failure without raising it.
4. Add the tests in the Test Specification.

**NOT in scope**:

- The default `PgCatalogStore()` / `PgCatalogStore(dsn)` behaviour, which stays at one connection per call.
- `InMemoryCatalogStore` and the `CatalogStore` protocol, which get no `get_many`.
- `DataCatalogHandler.store`.
- Batching `list()`.
- Retry semantics of `save`.
- Any pool outside the data catalog.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/datacatalog/pg.py` | MODIFY | pool, `_connection()`, `get_many`, `aclose`, pool settings in `shared()`, `close_shared_catalog_stores` |
| `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` | MODIFY | `_load_stored_catalog_rows` prefers `get_many` |
| `packages/ai-parrot-server/src/parrot/manager/manager.py` | MODIFY | close the shared pools on app cleanup |
| `packages/ai-parrot/tests/datacatalog/test_pg_store_pool.py` | CREATE | offline tests with a fake `AsyncPool` |
| `packages/ai-parrot-server/tests/manager/test_manager_studio_lookup.py` | MODIFY | hook registration test next to `test_setup_registers_hooks_once` |

---

## Codebase Contract (Anti-Hallucination)

### Verified anchors (origin/dev b26bf3d48d, 2026-12-17)

- `packages/ai-parrot/src/parrot/datacatalog/pg.py:12` — `from asyncdb import AsyncDB` (`asyncdb` also exports `AsyncPool`: `asyncdb/__init__.py` line 8 — `from .connections import AsyncDB, AsyncPool, asyncdb`)
- `packages/ai-parrot/src/parrot/datacatalog/pg.py:82` — `_GET_SQL = f"SELECT {_COLUMNS} FROM navigator.data_catalog WHERE entry_id = $1"`
- `packages/ai-parrot/src/parrot/datacatalog/pg.py:94` — `def _as_uuid(value: Any) -> UUID | None:`
- `packages/ai-parrot/src/parrot/datacatalog/pg.py:110` — `async def _fetch_rows(conn: Any, sql: str, *args: Any) -> list[Any]:`
- `packages/ai-parrot/src/parrot/datacatalog/pg.py:123` — `def _row_to_entry(row: Any) -> CatalogEntry:`
- `packages/ai-parrot/src/parrot/datacatalog/pg.py:195` — `def __init__(self, dsn: str | None = None) -> None:`
- `packages/ai-parrot/src/parrot/datacatalog/pg.py:214` — `async def _ensure_readable(self) -> None:`
- `packages/ai-parrot/src/parrot/datacatalog/pg.py:224 / 242 / 253 / 307 / 411` — `ensure_schema`, `get`, `list`, `save`, `delete`
- `packages/ai-parrot/src/parrot/datacatalog/pg.py:231, 249, 295, 329, 369, 418` — `async with await db.connection() as conn:`
- `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:2950` — `async def _load_stored_catalog_rows(self) -> Dict[str, Any]:`; line 2974 is the per-id `asyncio.gather`
- `packages/ai-parrot-server/src/parrot/manager/manager.py:2664` — `def setup(`; line 2717 is `self.app.on_cleanup.append(self._cleanup_all_bots)`
- `packages/ai-parrot-server/tests/manager/test_manager_studio_lookup.py:171` — `def test_setup_registers_hooks_once():` (uses `_manager()` and `manager.setup(app, studio_routes=False)`)
- `packages/ai-parrot/tests/datacatalog/test_store.py:37` (`_FakeConnCtx`) and `:239` (`_make_pg_store`) — the fake-connection pattern to reuse
- asyncdb 2.16.3 `drivers/pg.py`:
  - `pgPool.__init__` reads the kwargs `min_size`, `max_clients` and `max_inactive_timeout`;
  - `pgPool.acquire()` returns an async context manager that yields a `pg` driver;
  - `pgPool.wait_close(gracefully=True, timeout=5)` closes the pool.

### Does NOT Exist

- ~~`PgCatalogStore.get_many`~~, ~~`PgCatalogStore.aclose`~~, ~~`PgCatalogStore._connection`~~, ~~`close_shared_catalog_stores`~~, ~~`BotManager._close_catalog_stores`~~: this task adds them.
- `PgCatalogStore.shared` and `reset_shared_catalog_stores` come from HOTFIX-datacatalog-shared-store-1.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/datacatalog/pg.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/src/parrot/manager/manager.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/datacatalog/test_pg_store_pool.py", "action": "CREATE"},
    {"path": "packages/ai-parrot-server/tests/manager/test_manager_studio_lookup.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/datacatalog/pg.py#PgCatalogStore.__init__",
    "sym:packages/ai-parrot/src/parrot/datacatalog/pg.py#PgCatalogStore.ensure_schema",
    "sym:packages/ai-parrot/src/parrot/datacatalog/pg.py#PgCatalogStore.get",
    "sym:packages/ai-parrot/src/parrot/datacatalog/pg.py#PgCatalogStore.list",
    "sym:packages/ai-parrot/src/parrot/datacatalog/pg.py#PgCatalogStore.save",
    "sym:packages/ai-parrot/src/parrot/datacatalog/pg.py#PgCatalogStore.delete",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager._load_stored_catalog_rows",
    "sym:packages/ai-parrot-server/src/parrot/manager/manager.py#BotManager.setup"
  ]
}
```

---

## Implementation Notes

- **A pool must never be a new way to fail.**
  - Fall back to a connection per call when the pool cannot be created, and when the call runs on another loop.
  - Do not retry the creation in a loop.
- **The pool is bound to the event loop that created it** (asyncpg). Never share it across loops.
- **Keep the pool small.** asyncdb defaults to `min_size=10` and `max_clients=300`, so always pass the store's own values.
- **No credentials in logs.** Never log the DSN or the identity.
- **`get_many` binds the ids.** Bind the UUID list as a single `$1` parameter, as the other grant predicates do with `= ANY($n)`. Never format ids into the SQL.

---

## Acceptance Criteria

- [ ] **AC-1**: `PgCatalogStore()` and `PgCatalogStore(dsn)` open one connection per call, as today, and `test_store.py` passes unchanged.
- [ ] **AC-2**: For a store with `pool_size=N > 0`:
      - concurrent first calls create exactly one pool;
      - the pool is built with `min_size=1`, `max_clients=N` and `max_inactive_timeout=pool_idle_seconds`;
      - `ensure_schema`, `get`, `list`, `save`, `delete` and `get_many` all run through it.
- [ ] **AC-3**: When the pool cannot be created:
      - reads still succeed through a connection per call;
      - the store logs one warning, which does not contain the DSN;
      - there is no new attempt for 60 s.
- [ ] **AC-4**: A call from a loop other than the pool's uses a connection per call and does not touch the pool.
- [ ] **AC-5**: `aclose()` is idempotent, and the next call after it recreates the pool lazily.
- [ ] **AC-6**: Stores from `shared()` honour `DATA_CATALOG_POOL_SIZE` (unset gives 4, `0` gives no pool) and `DATA_CATALOG_POOL_IDLE_SECONDS` (unset gives 300).
- [ ] **AC-7**: `get_many` behaves as follows:
      - it runs one query, with the UUID list bound as one parameter;
      - it runs no query when the input is empty or has no valid id;
      - its result is keyed by the caller's ids, and missing ids are absent.
- [ ] **AC-8**: `_load_stored_catalog_rows`:
      - calls `get_many` once when the store has it;
      - when `get_many` raises, logs the existing warning and returns `{}`;
      - keeps the per-id `get` for stores that lack `get_many`.
- [ ] **AC-9**: After `BotManager.setup`, `app.on_cleanup` holds `_close_catalog_stores` once, after `_cleanup_all_bots`. A failure inside it is logged and not raised.
- [ ] **AC-10**: `close_shared_catalog_stores()` closes the pool of every shared store.
- [ ] **AC-11**: The validation commands pass, and `ruff check` is clean on the changed files.

Manual follow-up, not a gate: from the same workstation, with ENV=prod, a warm `PgCatalogStore.shared().get_many(<2 ids>)` should take about one round trip (< 300 ms), down from 1.3 s.

---

## Validation Commands

- `PYTHONPATH=packages/ai-parrot/src pytest packages/ai-parrot/tests/datacatalog/test_pg_store_pool.py -q`
- `PYTHONPATH=packages/ai-parrot/src pytest packages/ai-parrot/tests/datacatalog/test_store.py -q`
- `PYTHONPATH=packages/ai-parrot/src pytest packages/ai-parrot/tests/datacatalog/test_shared_store.py -q`
- `PYTHONPATH=packages/ai-parrot/src pytest packages/ai-parrot/tests/datacatalog/test_dataset_manager_catalog.py -q`
- `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-server/src pytest packages/ai-parrot-server/tests/manager/test_scoped_bot_lifecycle.py -q`
- `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-server/src pytest packages/ai-parrot-server/tests/manager/test_manager_studio_lookup.py -q`

---

## Test Specification

```python
# packages/ai-parrot/tests/datacatalog/test_pg_store_pool.py — offline: monkeypatch parrot.datacatalog.pg.AsyncPool
# with a fake that records its kwargs, counts connect()/wait_close(), and whose acquire() yields a recording
# connection (pattern: test_store.py:37 and :239). Clear the shared registry around every test.

async def test_unpooled_store_opens_a_connection_per_call(): ...        # AC-1: AsyncPool never built
async def test_pooled_store_builds_one_pool_for_concurrent_calls(): ...  # AC-2
async def test_pool_failure_falls_back_and_waits_before_retry(): ...    # AC-3 (patch time.monotonic)
async def test_other_loop_uses_a_connection_per_call(): ...             # AC-4
async def test_aclose_is_idempotent_and_reopens_lazily(): ...           # AC-5
def test_shared_store_reads_pool_settings(): ...                         # AC-6 (patch parrot.datacatalog.pg.config)
async def test_get_many_runs_one_bound_query(): ...                     # AC-7
async def test_close_shared_catalog_stores_closes_every_pool(): ...     # AC-10
async def test_load_stored_catalog_rows_prefers_get_many(): ...         # AC-8 (patch _snapshot_binding_candidate)
```

```python
# packages/ai-parrot-server/tests/manager/test_manager_studio_lookup.py — next to test_setup_registers_hooks_once
def test_setup_registers_catalog_store_cleanup():  # AC-9
    app, manager = web.Application(), _manager()
    manager.setup(app, studio_routes=False)
    hooks = list(app.on_cleanup)
    assert hooks.count(manager._close_catalog_stores) == 1
    assert hooks.index(manager._cleanup_all_bots) < hooks.index(manager._close_catalog_stores)
```

---

## Agent Instructions

1. Work in this brief's worktree, never on `dev`. Start only after HOTFIX-datacatalog-shared-store-1 is done.
2. Read the brief and verify every anchor above before you edit anything.
3. Implement, run the validation commands, and commit only the files listed above.
4. Close the task with `parrot sdd task close HOTFIX-datacatalog-shared-store-2 datacatalog-shared-store verified`.

---

## Completion Note

Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 3 · Duration: ~780s

Pooled PgCatalogStore (`_connection()`, `get_many`, `aclose`, `close_shared_catalog_stores`), `_load_stored_catalog_rows` prefers `get_many` and fails closed, and BotManager closes the shared pools on app cleanup. Attempts 1-2 were rejected: attempt 2 left an undeclared 0-byte `base_tool.py` and its `get_many` test fed non-string ids into the new `isinstance(str)` filter. I recovery-reviewed both, excluded the stray file, and the repair attempt 3 fixed the test and merged.

Validation: datacatalog + manager tests 223 pass; the 3 failures (test_caller, 2x test_sql_toolkit_gate) fail on the base too. ruff clean. The merge-tier sweep reported `failed` (260 failures across unrelated PandasAgent/ontology suites); re-running those suites on a baseline tree and on this branch gave identical results (3 failed, 197 passed), so no new red was attributable to this change, but the sweep's own verdict was not green.

