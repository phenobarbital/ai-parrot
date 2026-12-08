---
id: F008
query_id: Q013, Q014, Q015, Q016
type: read
intent: "Metric registry (FEAT-756) as the template: store protocol, tenant overlay, Pg store + DDL, REST handler, migration set."
executed_at: 2026-12-08T00:45:00Z
duration_ms: 0
parent_id: null
depth: 1
lane_id: F008
---

# F008 — The metric registry is a complete, copyable template: `MetricStore` protocol, `MetricView` overlay, `PgMetricDefinitionStore` with partial-unique global rows, `BaseView` handler and a `MigrationSet`

## Summary

Core holds a 4-method `MetricStore` protocol plus an in-memory backend keyed by `(tenant, id)`; `MetricView`
composes global and tenant definitions (tenant shadows global by id, `global_only` globals win). The server holds
`PgMetricDefinitionStore` over `navigator.metric_definitions`: `tenant` nullable, `visibility`, `allowed_groups`
JSONB, `definition` JSONB, `version`, `UNIQUE (tenant, metric_id)` plus a partial unique index for global rows.
`MetricDefinitionsHandler` is one `BaseView` that server-sets `tenant`/`owner`, gates writes on
`scope.may_author`, requires a superuser for global rows, and does optimistic versioning on PUT. Table ownership
is declared by a `MigrationSet` in `server/migrations/providers.py`.

**Merged from F008** (F008 — No registry in the server invalidates a cache across workers; Redis pub/sub and `navigator_eventbus` are used only by the autonomous-jobs plane): Grep of `packages/ai-parrot-server/src/parrot` for `pubsub`, `.publish(`, `invalidate_cache`,
`navigator_eventbus`, `psubscribe`: Redis pub/sub appears in `autonomous/redis_jobs.py` (job wake-up) and the
event bus in `autonomous/orchestrator.py` and hooks; no handler or store publishes a "definition changed"
event. The registry-style stores read Postgres per call (`PgMetricDefinitionStore._get_db` opens a fresh
`AsyncDB` each time) and `MetricRegistry` keeps an in-process cache with a freshness stamp and a local
`invalidate()`.

## Citations

- path: `packages/ai-parrot/src/parrot/metrics/store.py`
  lines: 10-25
  symbol: `MetricStore`
  excerpt: |
    async def get(self, metric_id: str, *, tenant: str | None) -> MetricDefinition | None: ...
    async def list(self, *, tenant: str | None, program: str | None = None) -> list[MetricDefinition]: ...
    async def save(self, definition: MetricDefinition, *, overwrite: bool = False) -> str: ...
    async def delete(self, metric_id: str, *, tenant: str | None) -> bool: ...

- path: `packages/ai-parrot/src/parrot/metrics/store.py`
  lines: 27-64
  symbol: `InMemoryMetricStore`
  excerpt: |
    self._rows: dict[tuple[str | None, str], MetricDefinition] = {}

- path: `packages/ai-parrot/src/parrot/metrics/registry.py`
  lines: 19-71
  symbol: `MetricView`
  excerpt: |
    locked_ids = {definition.id for definition in self._global if definition.global_only}
    for definition in self._tenant_defs:
        if definition.id in locked_ids:
            ...dropping tenant metric
        if definition.id in global_by_id:
            self.report["shadowed"].append(definition.id)
        kept_tenant.append(definition)

- path: `packages/ai-parrot/src/parrot/metrics/registry.py`
  lines: 229-229
  symbol: `MetricRegistry.invalidate`
  excerpt: |
    def invalidate(self, tenant: str | None = None) -> None:

- path: `packages/ai-parrot-server/src/parrot/handlers/models/metric_definitions.py`
  lines: 21-43
  symbol: `_DDL_STATEMENTS`
  excerpt: |
    CREATE TABLE IF NOT EXISTS navigator.metric_definitions (
        metric_id VARCHAR(63) NOT NULL, tenant VARCHAR(63) NULL, name TEXT NOT NULL, owner VARCHAR NULL,
        visibility VARCHAR(16) NOT NULL DEFAULT 'tenant',
        allowed_groups JSONB NOT NULL DEFAULT '[]'::jsonb,
        global_only BOOLEAN NOT NULL DEFAULT FALSE, program VARCHAR NULL,
        definition JSONB NOT NULL, version INTEGER NOT NULL DEFAULT 1, ...
        UNIQUE (tenant, metric_id),
        CHECK (tenant IS NOT NULL OR visibility <> 'tenant'))
    CREATE UNIQUE INDEX IF NOT EXISTS metric_definitions_global_uq ON ... (metric_id) WHERE tenant IS NULL

- path: `packages/ai-parrot-server/src/parrot/handlers/models/metric_definitions.py`
  lines: 99-106
  symbol: `_LIST_VISIBLE_SQL`
  excerpt: |
    f"{_SELECT} WHERE ((tenant IS NULL AND visibility = 'public') OR tenant = $1) "
    "AND ($2::varchar IS NULL OR program = $2) ORDER BY metric_id, tenant NULLS FIRST"

- path: `packages/ai-parrot-server/src/parrot/handlers/models/metric_definitions.py`
  lines: 143-165
  symbol: `PgMetricDefinitionStore`
  excerpt: |
    def _get_db(self) -> AsyncDB:
        """Fresh ``AsyncDB("pg", dsn=self.dsn)`` per call (ui_surfaces.py:474)."""
        return AsyncDB("pg", dsn=self.dsn)
    async def ensure_schema(self) -> None:

- path: `packages/ai-parrot-server/src/parrot/handlers/metric_definitions.py`
  lines: 55-65
  symbol: `MetricDefinitionsHandler._write_gate`
  excerpt: |
    scope = await self._scope()
    if not scope.may_author:
        return self._error("Not allowed to author metric definitions", status=403)
    if scope.tenant is None and not scope.is_superuser:
        return self._error("Global metric definitions require a superuser", status=403)

- path: `packages/ai-parrot-server/src/parrot/handlers/metric_definitions.py`
  lines: 67-84
  symbol: `MetricDefinitionsHandler._parse_definition`
  excerpt: |
    forbidden = [key for key in _SERVER_SET_FIELDS if key in body.definition]
    if forbidden:
        return self._error(f"Server-set fields not allowed in body: {forbidden}", status=422)
    payload = {**body.definition, "tenant": scope.tenant, "owner": user_id}

- path: `packages/ai-parrot-server/src/parrot/handlers/metric_definitions.py`
  lines: 132-158
  symbol: `MetricDefinitionsHandler.put`
  excerpt: |
    definition = definition.model_copy(update={"version": existing.version + 1, "owner": existing.owner or user_id})
    await self.store.save(definition, overwrite=True, expected_version=existing.version)

- path: `packages/ai-parrot-server/src/parrot/server/migrations/providers.py`
  lines: 26-33
  symbol: `metric_definitions_set`
  excerpt: |
    return MigrationSet(name="metric_definitions", package="parrot.server.migrations",
        resource_dir="sql/metric_definitions", tables=("navigator.metric_definitions",))

- path: `packages/ai-parrot-server/src/parrot/autonomous/redis_jobs.py`
  lines: 114-153
  symbol: `publish`
  excerpt: |
    await self._redis.publish(
    ...
    pubsub = self._subscriber.pubsub()
    await pubsub.subscribe(f"{self.CHANNEL_PREFIX}new_job")

- path: `packages/ai-parrot-server/src/parrot/autonomous/orchestrator.py`
  lines: 27-30
  symbol: `EventBus`
  excerpt: |
    # moved to navigator_eventbus (bus core + hooks now live in the package;
    from navigator_eventbus import EventBus, Event, EventPriority

- path: `packages/ai-parrot/src/parrot/metrics/registry.py`
  lines: 135-135
  symbol: `MetricRegistry._fresh`
  excerpt: |
    def _fresh(self, stamp: float) -> bool:

- path: `packages/ai-parrot/src/parrot/metrics/registry.py`
  lines: 229-229
  symbol: `MetricRegistry.invalidate`
  excerpt: |
    def invalidate(self, tenant: str | None = None) -> None:

## Notes

- Data-catalog meaning: **template**, with four deliberate differences the catalog needs:
  1. **Tenant is server-set to the author's single tenant** (`payload["tenant"] = scope.tenant`). A catalog
     administrator must be able to author an entry *for* a tenant (Epson, Hisense) and global entries; the write
     gate must accept an explicit tenant from a superuser/administrator instead of forcing the caller's own.
  2. **Visibility vocabulary differs.** The metric table uses `visibility` in {private, tenant, groups} plus the
     literal `'public'` for global rows in `_LIST_VISIBLE_SQL`; the catalog adds an ordered confidentiality level
     and categorization columns (category, data_type, product) that must be indexed scalar columns, not JSONB,
     because decision 3 filters in SQL.
  3. **`list_visible` takes one tenant (`tenant = $1`).** Multi-tenancy (decision 4) needs `tenant = ANY($1)`.
  4. **No DELETE and no refresh route** in the metric handler (FEAT-756 D5 deferred DELETE). The catalog needs
     DELETE (or a soft `is_active` flag) and `POST .../refresh`.
- `MetricView` shadows by id within one tenant. With a set of tenants, "tenant entry shadows the global one"
  must be evaluated per tenant: a global template and an Epson override can both be effective for a caller who
  also has Hisense. The entry identity the LLM sees then has to include the tenant.
- The Pg store opens a fresh `AsyncDB("pg")` per call and has idempotent DDL (`ensure_schema`) in addition to
  the `MigrationSet`; `MetricRegistry` caches with a freshness stamp (`_fresh`, line 135) and an in-process
  `invalidate()` — see F008 for the cross-worker gap.

- Data-catalog meaning: **design choice with a security edge**. The established pattern is "read Postgres per
  request, optional short TTL cache per process" — no cross-worker push. For the catalog that is acceptable for
  additions (a new entry shows up within the TTL) but matters for **revocations**: raising an entry's
  confidentiality or deleting it must not stay readable from another gunicorn worker's cache. Options that fit
  the existing code: no cache on the authorization decision (one indexed query per tool call), or a TTL cache
  keyed by a cheap `max(updated_at)` / version probe.
- `navigator_eventbus` is in the stack ("Reuse first" table of the conventions) and could carry a
  `catalog.changed` event, but nothing in the handlers plane uses it that way today, so it would be a new
  pattern, not a reuse.
- The session-scoped `DatasetManager` copies (FEAT-949) are a second cache: a catalog change does not reach a
  session catalog already built ("Stale profile" gotcha in the FEAT-949 wiki page, seen in the brainstorm).
  The refresh/rebuild rule for session catalogs must be stated.
