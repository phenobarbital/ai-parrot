---
id: FC-009
query_id: Q013
type: grep
intent: "Tenant mapping per store: ONTOLOGY_DB_TEMPLATE and friends, how stores use ctx.arango_db / ctx.tenant_id."
executed_at: 2026-12-10T00:00:00Z
duration_ms: 0
parent_id: null
depth: 0
---

# FC-009 — Tenant mapping is per backend; env-name indirection is an established convention

## Summary

How a store turns a `TenantContext` into a physical location differs by backend. The SQLite ontology
store uses only `ctx.tenant_id` (file `sha256(tenant_id).sqlite` under its `root`) and never reads
`ctx.arango_db`; the ArangoDB store selects the database from `ctx.arango_db` and names the graph from
`ctx.tenant_id`. The database name is produced once, by a template in settings
(`ONTOLOGY_DB_TEMPLATE`). For connection details the codebase consistently stores the NAME of an
environment variable, never the value (`dsn_env`, `credentials_env`, `token_env`). Covers Q013 and
the indirection parts of Q005 and Q016.

## Citations

- path: `packages/ai-parrot/src/parrot/knowledge/ontology/sqlite_store.py`
  lines: 205-232
  symbol: `SQLiteOntologyGraphStore._tenant_path`
  excerpt: |
    """ctx: Tenant context; only ``tenant_id`` is used."""
    digest = hashlib.sha256(tenant_id.encode("utf-8")).hexdigest()
    path = root / f"{digest}.sqlite"

- path: `packages/ai-parrot/src/parrot/knowledge/ontology/graph_store.py`
  lines: 83-110
  symbol: `ArangoOntologyGraphStore`
  excerpt: |
    await self._client.use(ctx.arango_db)
    ...
    await db.create_database(ctx.arango_db)

- path: `packages/ai-parrot/src/parrot/knowledge/ontology/graph_store.py`
  lines: 171-171
  symbol: `ArangoOntologyGraphStore`
  excerpt: |
    graph_name = f"{ctx.tenant_id}_ontology_graph"

- path: `packages/ai-parrot/src/parrot/conf.py`
  lines: 154-157
  symbol: `ONTOLOGY_DB_TEMPLATE`
  excerpt: |
    ONTOLOGY_DB_TEMPLATE = config.get("ONTOLOGY_DB_TEMPLATE", fallback="{tenant}_ontology")
    ONTOLOGY_PGVECTOR_SCHEMA_TEMPLATE = config.get("ONTOLOGY_PGVECTOR_SCHEMA_TEMPLATE", fallback="{tenant}")

- path: `packages/ai-parrot/src/parrot/knowledge/ontology/schema.py`
  lines: 531-546
  symbol: `TenantContext`
  excerpt: |
    class TenantContext(BaseModel):
        tenant_id: str
        arango_db: str
        pgvector_schema: str
        ontology: MergedOntology

- path: `packages/ai-parrot/src/parrot/knowledge/graphindex/factory.py`
  lines: 45-72
  symbol: `make_stub_tenant_context`
  excerpt: |
    def make_stub_tenant_context(tenant_id: str) -> TenantContext:
        """Build a minimal TenantContext for local graph planes."""
        ontology = MergedOntology.model_construct(name="graphindex", ...)
        return TenantContext(tenant_id=tenant_id, arango_db=f"db_{tenant_id}", pgvector_schema=f"schema_{tenant_id}", ontology=ontology)

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/schema/models.py`
  lines: 17-26
  symbol: `SchemaPlaneConfig`
  excerpt: |
    dsn_env: str = Field(..., description="Environment variable NAME holding the DSN")

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/schema/service.py`
  lines: 72-102
  symbol: `SchemaPlaneService.from_dir`
  excerpt: |
    dsn = (dsn_resolver or _env_dsn)(cfg.dsn_env)

## Notes

- Reuse verdict, M2 ctx mapping: the spec's per-plane `ctx.model_copy(update={tenant_id: …,
  arango_db: …})` matches how both stores consume the context, and `TenantContext` is a plain
  Pydantic model, so `model_copy` works with no signature change — consistent with the claim that
  FEAT-1007's signatures are unaffected.
- Simplification: `PlaneDef.database` is meaningful only for ArangoDB planes (SQLite ignores
  `arango_db`), and the existing way to derive it is a `{tenant}` template. `PlaneDef.tenant` +
  `PlaneDef.database` therefore duplicate the pair (`tenant_id`, `ONTOLOGY_DB_TEMPLATE`) that
  `TenantOntologyManager.resolve` already applies. The spec should say the plane's `database` template
  defaults to the manager's `db_template`, not to "keep `ctx.arango_db`" — otherwise a remapped
  tenant (`tenant: shared`) keeps the ORIGINAL tenant's database name on ArangoDB and reads the
  wrong database.
- Second gotcha, same root: the ArangoDB graph name is `"{ctx.tenant_id}_ontology_graph"`, so
  remapping `tenant_id` also changes which named graph is traversed. Fine when intended, but it means
  a plane = (database, graph) on ArangoDB and = (root, tenant file) on SQLite; the spec's table
  should show both.
- Reuse verdict, Q2: adopt the `*_env` convention already used three times (`dsn_env`,
  `credentials_env`, `token_env` in wiki/project.py:563). For `kind: graph` planes that means an
  optional `options_env`-style field naming env vars, with `PlaneDef.options` kept for non-secret,
  non-environment values. No new mechanism: `resolve_setting` (wiki/project.py:883) already reads
  navconfig then the environment.
- `make_stub_tenant_context` is the existing way to get a `TenantContext` for a local graph plane
  outside the ontology pipeline — useful for M2 tests and fixtures instead of hand-building contexts.
- Q016 (graphindex composition): the only non-test `TenantContext(` construction outside the tenant
  manager under graphindex/contracts/manuals/bots is this stub; `create_ontology_graph_store` has no
  caller in those packages. GraphIndex does no multi-store routing — nothing to reuse.
