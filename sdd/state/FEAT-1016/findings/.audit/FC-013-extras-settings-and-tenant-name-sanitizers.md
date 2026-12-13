---
id: FC-013
query_id: Q028,Q029,Q032
type: grep
intent: "Extras and pins for bigquery/duckdb; BIGQUERY_* settings; tenant -> physical name sanitizers that already exist."
executed_at: 2026-12-11T21:44:00Z
duration_ms: 0
parent_id: null
depth: 0
---

# FC-013 — Extras, settings and tenant-naming: what exists and where the brainstorm's claims are off

## Summary

Extras: core `ai-parrot[bigquery]` = `aiogoogle>=5.17,<6` + `google-cloud-bigquery>=3.30.0`;
`ai-parrot-embeddings[bigquery]` = `google-cloud-bigquery>=3.30.0`; `ai-parrot-semantic[bigquery]` and
`[duckdb]` also exist; core `[duckdb]` = `duckdb>=1.0`; core `[db]` already pulls `asyncdb[bigquery,...]`.
`google-cloud-bigquery-storage` and `db-dtypes` are declared nowhere (brainstorm claim confirmed).
`pyarrow>=25.0` and `sqlglot>=30.1,<31` are core dependencies. Settings: only `BIGQUERY_CREDENTIALS`,
`BIGQUERY_PROJECT_ID` (fallback `"navigator"`), `BIGQUERY_DATASET` (fallback `"navigator"`) in
`parrot/conf.py` L322-324, plus `BIGQUERY_CREDENTIALS_PATH` read in `interfaces/database.py`; none of
`BIGQUERY_LOCATION`, `BIGQUERY_DATASET_PREFIX`, `BIGQUERY_MAX_BYTES_BILLED`, `BIGQUERY_CACHE_*` exist.
Tenant → physical name: every backend has its own rule and there is no shared sanitizer —
SQLite GraphIndex `_db_path`, SQLite ontology `_tenant_path` (`sha256(tenant_id)`.sqlite),
Arango wiki `document_key`, and `validate_schema_name` duplicated in `graphindex/pg_schema.py` and
`ontology/vocabulary/pg_schema.py`.

## Citations

- path: `packages/ai-parrot/pyproject.toml`
  lines: 245-249
  symbol: `bigquery`
  excerpt: |
    bigquery = [
        "aiogoogle>=5.17,<6",
        "google-cloud-bigquery>=3.30.0",
    ]

- path: `packages/ai-parrot/pyproject.toml`
  lines: 242
  symbol: `db`
  excerpt: |
    "asyncdb[bigquery,mongodb,arangodb,influxdb,boto3,sqlalchemy]>=2.16.2",

- path: `packages/ai-parrot-embeddings/pyproject.toml`
  lines: 73-75
  symbol: `bigquery`
  excerpt: |
    bigquery = [
        "google-cloud-bigquery>=3.30.0",

- path: `packages/ai-parrot-semantic/pyproject.toml`
  lines: 15-16
  symbol: `duckdb`
  excerpt: |
    duckdb = ["duckdb>=1.0"]
    bigquery = ["google-cloud-bigquery>=3.30"]

- path: `packages/ai-parrot/src/parrot/conf.py`
  lines: 322-324
  symbol: `BIGQUERY_PROJECT_ID`
  excerpt: |
    BIGQUERY_CREDENTIALS = config.get("BIGQUERY_CREDENTIALS")
    BIGQUERY_PROJECT_ID = config.get("BIGQUERY_PROJECT_ID", fallback="navigator")
    BIGQUERY_DATASET = config.get("BIGQUERY_DATASET", fallback="navigator")

- path: `packages/ai-parrot/src/parrot/knowledge/graphindex/pg_schema.py`
  lines: 31-110
  symbol: `resolve_pg_settings`
  excerpt: |
    _VALID_SCHEMA_NAME = re.compile(r"^[a-z_][a-z0-9_]*$")
    def validate_schema_name(schema: str) -> None:                                  # L34
    class PgSettings(BaseModel):                                                    # L69
    def resolve_pg_settings(*, dsn=None, schema=None) -> PgSettings:                # L78
    _LAZY_SETTING_FIELDS = {...}; def __getattr__(name)                             # L107-115

- path: `packages/ai-parrot/src/parrot/knowledge/ontology/vocabulary/pg_schema.py`
  lines: 24
  symbol: `validate_schema_name`
  excerpt: |
    def validate_schema_name(schema: str) -> None:

- path: `packages/ai-parrot/src/parrot/knowledge/ontology/sqlite_store.py`
  lines: 210-237
  symbol: `SQLiteOntologyGraphStore._tenant_path`
  excerpt: |
    """Resolve the tenant's database file inside the configured root."""   # <root>/<sha256(tenant_id)>.sqlite

- path: `packages/ai-parrot/src/parrot/knowledge/graphindex/persist_sqlite.py`
  lines: 162-171
  symbol: `SQLitePersistence._db_path`
  excerpt: |
    """Return the path to the tenant's SQLite database file."""

- path: `packages/ai-parrot/src/parrot/tools/databasequery/sources/bigquery.py`
  lines: 20
  symbol: `_validate_bq_resource`
  excerpt: |
    def _validate_bq_resource(name: str, context: str) -> str:

## Notes

- Settings precedent to copy: `pg_schema.resolve_pg_settings()` + `PgSettings` + module `__getattr__` for
  lazy `GRAPHINDEX_PG_*` — a framework-free settings resolver that does NOT import `parrot.conf`
  (`backends._create_postgres` docstring: "the graph tree is framework-free and no longer falls back to the
  parrot.conf database default"). The brainstorm's "Verified Imports" lists
  `from parrot.conf import BIGQUERY_CREDENTIALS, ...` for use by the kernel — importing `parrot.conf` from
  the knowledge tree is what FEAT-540 removed. Use a `BigQuerySettings` + `resolve_bigquery_settings()` in the
  same style (and note `BIGQUERY_PROJECT_ID`/`BIGQUERY_DATASET` silently default to `"navigator"` in conf).
- Dependency note: adding `google-cloud-bigquery-storage` + `db-dtypes` to core `[bigquery]` is additive.
  `pandas-gbq` arrives only through `asyncdb[bigquery]` (`[db]` extra), not through core `[bigquery]`; if the
  feature reuses the asyncdb driver, core `[bigquery]` must add `asyncdb[bigquery]` or the plane needs
  `ai-parrot[db,bigquery]`.
- Tenant naming: SQLite ontology hashes the tenant id (opaque but collision-free); the brainstorm proposes
  `<prefix>_<sanitized>` + hash-on-collision. A single helper `tenant_physical_name(tenant_id, *, prefix,
  pattern, max_len)` in `knowledge/common/` would serve BigQuery datasets and replace the two
  `validate_schema_name` copies' callers. BigQuery dataset ids allow `[A-Za-z0-9_]`, max 1024 chars.
- [cross-lane: type=git_log, intent=when/why was aiogoogle added to the core [bigquery] extra (the
  BigQueryGraphAdapter feature id) — to name the owner of the async REST stack.]
