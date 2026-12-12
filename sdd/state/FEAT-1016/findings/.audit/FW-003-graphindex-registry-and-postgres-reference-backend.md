---
id: FW-003
query_id: Q001
type: wiki_query
intent: "Orient: GraphIndex persistence backends and the FEAT-540 backend-neutral contracts. (also covers Q002: FEAT-520 PostgreSQL backend, U1 shared schema)"
executed_at: 2026-12-11T21:37:00Z
duration_ms: 0
parent_id: null
depth: 1
---

# FW-003 — GraphIndex: one lazy registry, four built-ins, a reusable conformance suite; the Postgres plane (FEAT-520) is the richest reference and keeps its DDL and settings in a separate `pg_schema.py`

## Summary

`graphindex/backends.py` is the single composition root: `GraphBackendSpec(name, factory="module:callable", required_options, capabilities, extra, project_options)`, `register_graph_backend`, `async create_graph_persistence`. Built-ins: `sqlite` (`incremental`, `source_coherence`), `null`, `postgres` (`temporal`, `embeddings`, `hybrid`, `incremental`, `source_coherence`; extra `graphindex-postgres`), `arangodb` (extra `arangodb`). A BigQuery backend is one more `GraphBackendSpec` with `extra="bigquery"`; no registry change is needed. The conformance suite (`tests/knowledge/graphindex/persistence_conformance.py`) is a set of importable `case_*` coroutines (`ALL_CASES` / `STATELESS_CASES`) that a per-backend test calls with a fresh `persistence` and `ctx` — it is already reusable, not copied per backend. The Postgres plane splits into `pg_schema.py` (settings via `resolve_setting("GRAPHINDEX_PG_*")`, DDL templated on `{schema}`) and `persist_postgres.py` (`PostgresPersistence`, a module-level `_node_content_hash`). `PostgresWikiStore` (`wiki/postgres_store.py`, 1113 lines) is a second contract over the same `graphindex.*` schema (spec U1). The wiki findings do not show any module shared between `persist_sqlite.py` and `persist_postgres.py` for commit/revert logic.

## Citations

- path: `packages/ai-parrot/src/parrot/knowledge/graphindex/backends.py`
  lines: 22-52
  symbol: `GraphBackendSpec`
  wiki_page_id: file:sdd/state/FEAT-824/findings/F010-graphindex-backend-registry-postgres-shipped-no-synth-cache.md (score 0.86, query "GraphIndex persistence backends registry postgres sqlite")
  excerpt: |
    class GraphBackendSpec(BaseModel):
        name: str
        factory: str
        required_options: tuple[str, ...] = ()
        capabilities: tuple[str, ...] = ()
        extra: str | None = None
        project_options: str | None = None

- path: `packages/ai-parrot/src/parrot/knowledge/graphindex/backends.py`
  lines: 235-254
  symbol: built-in backend registrations
  excerpt: |
    236:        name="sqlite",
    239:        capabilities=("incremental", "source_coherence"),
    243:        name="postgres",
    245:        capabilities=("temporal", "embeddings", "hybrid", "incremental", "source_coherence"),
    246:        extra="graphindex-postgres",
    249:        name="arangodb",

- path: `packages/ai-parrot/src/parrot/knowledge/graphindex/pg_schema.py`
  lines: 60-126
  symbol: `resolve_pg_settings`
  excerpt: |
    60:DEFAULT_PG_SCHEMA = "graphindex"
    97:    schema_name = str(resolve_setting("GRAPHINDEX_PG_SCHEMA", explicit=schema, default=DEFAULT_PG_SCHEMA))
    100:        dsn=resolve_setting("GRAPHINDEX_PG_DSN", explicit=dsn),

- path: `packages/ai-parrot/src/parrot/knowledge/graphindex/pg_schema.py`
  lines: 211-345
  symbol: Postgres DDL
  excerpt: |
    CREATE TABLE IF NOT EXISTS {schema}.nodes / node_versions (EXCLUDE USING gist) / edges / embeddings vector(dim)
    / symbols / files / commits / commit_items

- path: `packages/ai-parrot/src/parrot/knowledge/graphindex/persist_postgres.py`
  lines: 207-226
  symbol: `PostgresPersistence`
  excerpt: |
    class PostgresPersistence:   # __init__(dsn=None, *, pool=None, schema='graphindex') :226

- path: `packages/ai-parrot/src/parrot/knowledge/graphindex/persist_postgres.py`
  symbol: `_node_content_hash`
  wiki_page_id: sym:packages/ai-parrot/src/parrot/knowledge/graphindex/persist_postgres.py#_node_content_hash
  excerpt: |
    Compute the stable no-op-detection hash for a node's persisted fields.

- path: `packages/ai-parrot/tests/knowledge/graphindex/persistence_conformance.py`
  lines: 1-45
  symbol: `case_apply_and_revert`
  excerpt: |
    """Reusable GraphPersistence conformance cases (FEAT-540 M7).
    Import the ``case_*`` coroutines (or ``ALL_CASES`` / ``STATELESS_CASES``) from a per-backend test and call each
    with a fresh ``persistence`` and a ``ctx`` that has a ``tenant_id``.

- path: `packages/ai-parrot/src/parrot/knowledge/graphindex/protocols.py`
  lines: 102-191
  symbol: `GraphPersistence`
  excerpt: |
    - ``apply_update`` is atomic ... allocates ``CommitReceipt.seq`` ... strictly monotonic per tenant
      (SQLite: rowid/seq table, Postgres: sequence, Arango: ``_next_seq`` doc; HelixDB: Meta counter);

- path: `sdd/proposals/graphindex-postgres-backend.proposal.md`
  symbol: FEAT-520 proposal
  wiki_page_id: file:sdd/proposals/graphindex-postgres-backend.proposal.md (score 1.00, query "graphindex postgres backend U1 shared schema wiki store")
  excerpt: |
    Postgres backend for GraphIndex — native bitemporal plane + one-pass hybrid retrieval

## Notes

- Line numbers come from FEAT-824 findings dated 2026-11-06 and can have drifted; the brainstorm's own Code Context gives `backends.py:22-116`, consistent with these.
- Postgres tenancy is ONE schema (`graphindex`) with rows scoped by tenant/namespace, not a schema per tenant; the brainstorm's dataset-per-tenant is the SQLite model (`<tenant_id>.db`) and the Arango model, not the Postgres one. "Mirror `PostgresPersistence`'s U1" and "dataset per tenant" are two different layouts and the brainstorm asks for both.
- Monotonic `seq` is a hard part of the base contract (`apply_update`). BigQuery has no sequence; the brainstorm proposes a multi-statement transaction on a metadata table.
- [cross-lane: type=read, intent=persist_sqlite.py vs persist_postgres.py — which commit/revert/pre-image helpers are duplicated and could move to a shared module before a third SQL backend is written]
- [cross-lane: type=grep, intent=how PostgresPersistence scopes tenants inside the shared graphindex schema (tenant_id column vs namespace) — packages/ai-parrot/src/parrot/knowledge/graphindex/pg_schema.py]
- Known open issue on this seam: `ledger::issue:dc9271bcf6b3` — `GraphIndexLoader._CapturingPersistence` hides backend capabilities and leaks connections (FEAT-540 review finding).
