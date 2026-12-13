---
id: FW-007
query_id: Q039
type: wiki_query
intent: "Schema plane as metadata source for table entries."
executed_at: 2026-12-08T01:39:30Z
duration_ms: 0
parent_id: null
depth: 1
---

# FW-007 — The schema plane (FEAT-600) already stores table metadata with freshness, a `schema.table` allowlist and the DSN by environment-variable name

## Summary

FEAT-600 keeps SQL data-model knowledge as a plane. Its configuration model `SchemaSourceConfig` declares one SQL
source with `alias`, `dialect`, `dsn_env` ("Never holds a DSN — only the env-var NAME"), `allowed_schemas`, an
optional `tables` allowlist in `schema.table` form, and a per-table `include_samples` allowlist. `TableRecord`
carries `origin`, `dialect`, `TableMetadata`, `content_hash` and `introspected_at`; `LookupResult` exposes
`age_days` and `stale`, and `SchemaPlaneConfig.stale_after_days` sets staleness thresholds. `CachePartition` has a
plane tier with write-through, and `SQLToolkit` warms from the plane and repairs on error (TASK-3691, TASK-3692).
`DatabaseToolkit(origin=)` is the alias that ties a toolkit to a plane source.

## Citations

- wiki: `file:packages/ai-parrot/src/parrot/knowledge/wiki/schema/models.py` (parent query score=36.55), `file:sdd/tasks/completed/TASK-3691-cache-partition-plane-tier.md` (Q039 score=40.62), `file:sdd/tasks/completed/TASK-3692-sqltoolkit-plane-repair.md` (score=34.89), `file:sdd/specs/sql-schema-plane.spec.md` (score=36.28)

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/schema/models.py`
  symbol: `SchemaSourceConfig`
  excerpt: |
    class SchemaSourceConfig(BaseModel):
        """One declared SQL source. Never holds a DSN — only the env-var NAME (spec G7)."""
        alias: str = Field(..., description="Origin alias; defaults to the dialect at add-source time")
        dsn_env: str = Field(..., description="Environment variable NAME holding the DSN")
        allowed_schemas: list[str] = Field(default_factory=lambda: ["public"])
        tables: list[str] | None = Field(default=None, description='Optional "schema.table" allowlist')

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/schema/models.py`
  symbol: `TableRecord`
  excerpt: |
    origin: str
    dialect: str
    metadata: TableMetadata
    content_hash: str
    introspected_at: str = Field(..., description="ISO-8601 UTC")

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/schema/models.py`
  symbol: `LookupResult`
  excerpt: |
    age_days: float
    stale: bool

- path: `packages/ai-parrot/src/parrot/bots/database/toolkits/base.py`
  symbol: `DatabaseToolkitConfig`
  excerpt: |
    origin: Optional[str] = Field(
        default=None, description="Schema-plane origin alias (FEAT-600); defaults to database_type"
    )

## Notes

- **Meaning for the data catalog — reuse and a constraint.**
  - Credentials by reference (decision 8) has a shipped precedent: `dsn_env` names an environment variable. A
    catalog entry of kind `table` can reference `(origin, schema.table)` and let the origin resolve the DSN.
  - The metadata refresh endpoint (decision 8) duplicates the plane for table entries if it stores columns in its
    own JSONB. Two options exist: the catalog stores its own snapshot (works for every kind, including slugs), or
    table entries point at the plane's `TableRecord` and reuse `content_hash` / `introspected_at`. The plane lives
    in the wiki SQLite store, not in Postgres, and is per repository checkout; a server-side catalog cannot assume
    it is present.
  - `SchemaSourceConfig.tables` is a second allowlist of tables per source. With the catalog as the security
    allowlist for `DatabaseToolkit`, the plane's list stays a discovery scope only; the proposal should say so.
- **Session-less consumer.** The schema plane's live producer builds `PostgresToolkit` / `BigQueryToolkit` itself
  (ledger issues `4cecdcffd46e` / `8488c3fc6cca` name `producers/live.py toolkit_for()`), in addition to
  `graph_adapters.py`. It introspects whole schemas, which a `public`-clearance catalog would block; it needs the
  explicit system mode from decision 7 or an exemption for introspection-only use.
- [cross-lane: type=grep, intent=find every construction of a database toolkit under knowledge/wiki/schema (producers/live.py toolkit_for, graph_adapters.py) to complete the hard-cut blast radius]
