---
id: F010
query_id: Q010
type: read
intent: "Are tenants isolated in the Postgres graph plane?"
executed_at: 2026-12-14T17:00:00Z
parent_id: null
depth: 0
---

# F010 — Tenants in one schema read and overwrite each other's nodes

## Summary

Reads ignore the tenant context and `nodes.concept_id` is the global primary key. In probe D tenant acme found a globex email. In probe K globex saved its own `person:steven` and acme then read the globex version. The code documents the shared schema as a v1 limit. `TenantContext` already carries `pgvector_schema`, which this backend does not use; the ontology code fills it in more than one way.

## Citations

- path: `packages/ai-parrot/src/parrot/knowledge/graphindex/persist_postgres.py`
  lines: 697
  symbol: `load_graph`
  excerpt: |
    async def load_graph(

- path: `packages/ai-parrot/src/parrot/knowledge/graphindex/persist_postgres.py`
  lines: 709
  symbol: `load_graph docstring`
  excerpt: |
    ctx: Tenant context (unused — the schema is shared, not

- path: `packages/ai-parrot/src/parrot/knowledge/graphindex/pg_schema.py`
  lines: 217
  symbol: `nodes`
  excerpt: |
    concept_id   text PRIMARY KEY,

- path: `packages/ai-parrot/src/parrot/knowledge/ontology/schema.py`
  lines: 775
  symbol: `TenantContext`
  excerpt: |
    class TenantContext(BaseModel):

- path: `packages/ai-parrot/src/parrot/knowledge/graphindex/factory.py`
  lines: 69
  symbol: `make_stub_tenant_context`
  excerpt: |
    pgvector_schema=f"schema_{tenant_id}",

- path: `packages/ai-parrot/src/parrot/knowledge/graphindex/pg_schema.py`
  lines: 34
  symbol: `validate_schema_name`
  excerpt: |
    def validate_schema_name(schema: str) -> None:

- path: `sdd/state/FEAT-1022/probe-output.txt`
  lines: 21
  symbol: `probe D`
  excerpt: |
    ### D. tenant isolation in one schema

- path: `sdd/state/FEAT-1022/probe-output.txt`
  lines: 47
  symbol: `probe K`
  excerpt: |
    ### K. two tenants use the same node id

## Notes

`PostgresWikiStore` shares the tables and scopes itself by `namespace`.
