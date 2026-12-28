---
kind: brief
slug: datacatalog-shared-store
key: datacatalog-shared-store
base_branch: dev
source:
  type: text
  ref: "Owner request 2026-12-17: an agent configured with DataCatalog.from_config() cannot borrow the snapshot cache"
  url: null
jira_issue_key: null
ledger_issue: null
ledger_issues: []
claim_actor: null
created: '2026-12-17'
---

# Brief: from_config() catalogs cannot borrow catalog snapshots, and PgCatalogStore opens a connection per call

## Problem

Owner request, 2026-12-17. A downstream `PandasAgent` subclass (navigator-agent-server) was migrated to FEAT-1034..1037 and benchmarked against production data. Its owner reports:

> An agent configured with `DataCatalog.from_config()` cannot borrow the cache.

When the dataset manager's catalog comes from `DataCatalog.from_config(<grant>)`, no scoped instance built by `BotManager` can borrow the startup owner's `CatalogSnapshotCache`. Each scoped instance becomes the owner of a new cache. With `preload=True` it then loads every public dataset again.

In the downstream benchmark the startup load took 41.9 s, for two `query_slug` datasets (12.0 s and 17.4 s). A scoped build that borrowed took 0.78 s and 0.81 s, with no fetch. The downstream agent avoids the problem by building a single process-wide `PgCatalogStore` itself and passing it to `DataCatalog(...)`.

The same benchmark found a second cost, on the hot path:

- every turn that adopts snapshots re-reads the stored catalog rows of its bindings;
- `PgCatalogStore` opens a new Postgres connection for each of those reads;
- `snapshot_wait_ms` was about 1.3 s on each of the 4 measured turns.

## Root cause

1. `DataCatalog.is_compatible_with` compares stores by object identity, with `and owner.store is self.store` (`packages/ai-parrot/src/parrot/datacatalog/catalog.py:303`).
2. `DataCatalog.from_config` builds a new store on every call: `return cls(PgCatalogStore(), grant=grant)` (`packages/ai-parrot/src/parrot/datacatalog/catalog.py:334`).
3. So two catalogs built from the same declarative grant are never compatible:
   - `BotManager` calls `borrow_catalog_snapshots` before configure (`packages/ai-parrot-server/src/parrot/manager/manager.py:1441`).
   - `PandasAgent.borrow_catalog_snapshots` returns False at `packages/ai-parrot/src/parrot/bots/data.py:777`.
   - The borrower's `_start_catalog_snapshots` (`packages/ai-parrot/src/parrot/bots/data.py:806`) then creates a cache of its own and preloads it (`packages/ai-parrot/src/parrot/bots/data.py:816`).
   - `share_metadata_from` (`packages/ai-parrot/src/parrot/datacatalog/catalog.py:308`) fails at the same gate, so neutral row caches are not shared either.
4. Connection cost comes from three places:
   - `PgCatalogStore._get_db` returns a fresh `AsyncDB("pg", dsn=self.dsn)` for every operation (`packages/ai-parrot/src/parrot/datacatalog/pg.py:205`);
   - `get` opens it (`packages/ai-parrot/src/parrot/datacatalog/pg.py:249`);
   - on every adoption, `DatasetManager._load_stored_catalog_rows` gathers one `store.get` per adoptable binding (`packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:2974`).

Reproduction, verified on 2026-12-17. It needs no database, because the constructor does not connect:

```python
a = DataCatalog.from_config({"products": ["verizon"]})
b = DataCatalog.from_config({"products": ["verizon"]})
a.store is b.store, a.is_compatible_with(b), b.share_metadata_from(a)   # (False, False, False)
```

## Research findings

These measurements were taken on 2026-12-17 against the production catalog database, from a developer workstation over VPN; the query round trip was about 95 ms. In-cluster latency is lower. Still, opening a connection costs several round trips (TCP, TLS, auth), while a query on an open connection costs one.

| # | Check | Result |
|---|---|---|
| 1 | `AsyncDB("pg")` open + `SELECT 1` + close, ×5 | 1284–1536 ms each |
| 2 | One open connection, `SELECT 1` ×5 | 287 ms first, then 95–97 ms |
| 3 | `PgCatalogStore.get` for 2 entries in parallel (one adoption), ×4 | 1304–1367 ms |
| 4 | Downstream agent, 4 turns, `TurnPerformanceMetrics.snapshot_wait_ms` | ≈ 1.3 s per turn |
| 5 | `DataCatalog.resolve`, cold / warm within the TTL | 4.7 s / 0.9–1.0 ms |

Other callers of `from_config` also build a store of their own today:

- `packages/ai-parrot-server/src/parrot/handlers/user_objects.py:122` — `UserObjectsHandler._resolve_data_catalog`, once per request when a manager declares its catalog as a grant or dict
- `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:924`
- `packages/ai-parrot/src/parrot/interfaces/tools.py:605`
- `packages/ai-parrot/src/parrot/bots/database/toolkits/base.py:159`
- `packages/ai-parrot/src/parrot/tools/databasequery/toolkit.py:204`
- `packages/ai-parrot/src/parrot/datacatalog/catalog.py:260`
- `packages/ai-parrot-tools/src/parrot_tools/querysource/catalog.py:192`
- `packages/ai-parrot-tools/src/parrot_tools/querysource/toolkit.py:152`

Every new store also runs its `ensure_schema` check once (`_ensure_ready`, `packages/ai-parrot/src/parrot/datacatalog/pg.py:209`). A process-wide store pays that once.

asyncdb 2.16.3 `pgPool` (`asyncdb/drivers/pg.py`, `pgPool.__init__`):

- Its defaults are `min_size=10`, `max_clients=300` and `max_inactive_timeout=360000`. That is far too large for the catalog, so the store must pass its own values.
- `pgPool.acquire()` returns an async context manager that yields the same `pg` driver (`fetch_one`, `fetch_all`, `execute`) that `AsyncDB("pg").connection()` yields.
- An asyncpg pool is bound to the event loop that created it.

Tests:

- `packages/ai-parrot/tests/datacatalog/test_store.py:452` (`test_pg_store_fresh_connections_bound_params_and_native_jsonb`) pins one fresh connection per call, through a fake `_get_db` (`test_store.py:239`). An explicitly constructed `PgCatalogStore()` must keep that behaviour.
- No test builds two catalogs through `from_config` and checks that they are compatible.

## Decisions (owner, 2026-12-17)

- **Both identity fixes**:
  - `from_config` uses one process-wide `PgCatalogStore` per DSN.
  - `is_compatible_with` also accepts two distinct stores of the same type and value identity (the same DSN), for hosts that build `PgCatalogStore(dsn)` themselves.
- **Pooling goes in this brief, as a second task**: a lazy connection pool on shared stores, plus a `get_many` used for adoption.

## Assumptions

- **Base is `dev`**: FEAT-1034 (`CatalogSnapshotCache`, `borrow_catalog_snapshots`) is on `origin/dev` and not on `origin/main`.
- **Value identity**:
  - It is an `identity` property, `("pg", dsn)` for `PgCatalogStore`.
  - Stores without that property (`InMemoryCatalogStore`, custom stores) keep object identity.
  - Types must match exactly, so a subclass that filters rows never borrows a plain store's snapshots.
  - The grant and TTL checks are unchanged.
- **The DSN may hold credentials**: `identity` is compared, never logged, and stays out of `repr`.
- **`PgCatalogStore()` is unchanged**: it is still a new, unpooled store. Only `PgCatalogStore.shared()` and `from_config` use the process-wide registry.
- **Pool defaults**:
  - The pool is opt-in per store; `pool_size=0` keeps one connection per call.
  - Shared stores read `DATA_CATALOG_POOL_SIZE` (default 4; `0` disables) and `DATA_CATALOG_POOL_IDLE_SECONDS` (default 300), with `min_size=1`.
- **Pool failures never fail a read**:
  - If the pool cannot be created, the store logs once, uses one connection per call, and does not retry the pool for 60 s.
  - A call from a loop other than the pool's also uses one connection per call.
- **Shutdown**: `BotManager.setup` registers an `on_cleanup` hook that closes the shared stores' pools after the per-bot cleanup.
- **`DATA_CATALOG_TTL` keeps its 30 s default**: the downstream agent sets its own TTL (3600 s).

Out of scope:

- `DatasetManager` auto-exposes the async `seed_public_snapshot` as the LLM tool `dataset_seed_public_snapshot`; its schema falls back to `AbstractToolArgsSchema`. It belongs in `_ADMIN_AND_INTERNAL_TOOLS` and needs a separate fix.
- issue:cd697c4c8cb5 (the FEAT-1034 review suggestions, adoption cost among them) is related but not claimed here.
- `DataCatalogHandler.store` (`packages/ai-parrot-server/src/parrot/handlers/datacatalog.py:63`) keeps its app-scoped store.

## Fix plan

- HOTFIX-datacatalog-shared-store-1 — add `PgCatalogStore.shared()` and `identity`; `is_compatible_with` accepts value identity; `from_config` uses the shared store.
- HOTFIX-datacatalog-shared-store-2 — a lazy connection pool for shared stores, a `PgCatalogStore.get_many` that `_load_stored_catalog_rows` uses, and pools closed on app cleanup. Depends on task 1.

## Validation commands

- `PYTHONPATH=packages/ai-parrot/src pytest packages/ai-parrot/tests/datacatalog/test_shared_store.py -q`
- `PYTHONPATH=packages/ai-parrot/src pytest packages/ai-parrot/tests/datacatalog/test_pg_store_pool.py -q`
- `PYTHONPATH=packages/ai-parrot/src pytest packages/ai-parrot/tests/datacatalog/test_catalog.py -q`
- `PYTHONPATH=packages/ai-parrot/src pytest packages/ai-parrot/tests/datacatalog/test_store.py -q`
- `PYTHONPATH=packages/ai-parrot/src pytest packages/ai-parrot/tests/datacatalog/test_dataset_manager_catalog.py -q`
- `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-server/src pytest packages/ai-parrot-server/tests/manager/test_scoped_bot_lifecycle.py -q`
- `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-server/src pytest packages/ai-parrot-server/tests/manager/test_manager_studio_lookup.py -q`
