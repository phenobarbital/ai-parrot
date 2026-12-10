---
id: FEAT-988
title: Data Catalog — a persisted, curated list of datasets that is the only path to data for the query and database toolkits
slug: data-catalog
type: feature
mode: enrichment
status: accepted
source:
  kind: inline
  jira_key: null
  jira_url: null
  fetched_at: 2026-12-08
  summary_oneline: Data Catalog — curated, persisted, PBAC-filtered list of datasets that DatasetManager, QuerysourceToolkit and DatabaseToolkit must go through
overall_confidence: medium
base_branch: dev
projects: [ai-parrot, ai-parrot-tools, ai-parrot-server, ai-parrot-semantic, docs]
tags: [data-catalog, pbac, multi-tenancy, querysource, database-toolkit, dataset-manager]
research_state: sdd/state/FEAT-988/
created: 2026-12-08
updated: 2026-12-08
---

# FEAT-988 — Data Catalog

> **Mode**: enrichment
> **Confidence**: medium
> **Source**: `inline` (owner brainstorm, 2026-12-07 / 2026-12-08)
> **Audit**: [`sdd/state/FEAT-988/`](../state/FEAT-988/)

---

## 0. Origin

The original request, preserved verbatim. The full source, with the decisions taken during the
brainstorm, is at `sdd/state/FEAT-988/source.md`.

> El catálogo de datos, toolkits como querysource toolkit, database toolkit (que son referencias a tablas en
> schemas) o dataset manager, actualmente consumen "manualmente" registros tipados en sus declaraciones, mi idea
> es crear un data catalog, una lista "curada" de datos, llamese query-slugs, referencias de tablas o queries
> […] que se puedan organizar por tenant (epson, hisense, samsung ...), category (finance, HHRR), por data type
> (forms, surveys, stores, regions) o por producto (ai-parrot, fieldsync, etc) y a la que a su vez se puedan
> aplicar políticas de filtrado por PBAC […] una tabla en postgres reflejaría ese data-catalogo y agregar un
> nuevo dataset ya estaría al alcance de los agentes […] podemos incorporar visibilidad y nivel de
> confidencialidad de cada dataset […] Este Data-Catalog sería un atributo otorgable a los toolkits de base de
> datos. Su configuración vendría por un REST endpoint tipo CRUD […] un nuevo data-catalog entry almacena los
> metadatos del mismo (refrescandose cada vez por un endpoint específico).

**Initial signals** (extracted, not interpreted):
- Verbs: "crear", "organizar", "filtrar", "gestionar" → new capability.
- Named entities: DatasetManager, QuerysourceToolkit, DatabaseToolkit, PBAC, tenant, category, data type, product.
- Components / labels: none (inline source).
- Acceptance criteria provided: no. Thirteen owner decisions were taken in the brainstorm (§5).

---

## 1. Synthesis Summary

The request is a persisted **data catalog**: one Postgres table of curated dataset entries (query slugs,
tables, SQL queries and the other `DatasourceSpec` kinds) organized by tenant, category, data type and
product, with an ordered confidentiality level. The catalog becomes the **only path to data** for
`QuerysourceToolkit`, the SQL database toolkits and `DatabaseQueryToolkit`, and the source of the session
catalog for `DatasetManager`. Most building blocks exist: the entry payload (`DatasourceSpec`), its
materialization (`DatasetManager.replay_datasources`), a copyable tenant-scoped registry (the FEAT-756
metric registry), and the permission context that already reaches `ToolkitTool._execute`. What is missing
is the table and its REST surface, a neutral caller identity, and the gates themselves:
`SQLToolkit.execute_query` has no table check at all, and `QuerysourceToolkit._pre_execute` ignores the
caller. The feature reverses three earlier decisions on purpose (fail-open on a missing context, an
unrestricted `programs=None`, a single tenant per session). Recommendation: write the spec, preceded by a
small separate feature that adds a tenant set to `RequestScope`.

---

## 2. Codebase Findings

> All entries are grounded in the findings at `sdd/state/FEAT-988/findings/`.

### 2.1 Localization

| # | Path | Symbol | Lines | Role | Evidence |
|---|------|--------|-------|------|----------|
| 1 | `packages/ai-parrot/src/parrot/tools/toolkit.py` | `ToolkitTool._execute` | 144-207 | injects `_permission_context` into every toolkit `_pre_execute` (also when `None`) | F001 |
| 2 | `packages/ai-parrot/src/parrot/auth/permission.py` | `UserSession` | 22-50 | identity carried to tools: one `tenant_id`; programs and groups only in `metadata` | F001, F012 |
| 3 | `packages/ai-parrot/src/parrot/auth/system_account.py` | `SystemAccount` | 38-87 | env-declared service principal for request-less callers | F002 |
| 4 | `packages/ai-parrot/src/parrot/mcp/local_cli.py` | `mcp_local` | 269-359 | builds a toolkit from `.parrot/mcp-toolkits.yaml`; binds a login principal or runs anonymous | F002 |
| 5 | `packages/ai-parrot/src/parrot/auth/pbac.py` | `setup_pbac` | 69-223 | loads YAML policies at startup; default effect DENY | F003 |
| 6 | `packages/ai-parrot/src/parrot/bots/database/toolkits/sql.py` | `SQLToolkit.execute_query` | 297-341 | runs SQL after a statement-type check only | F004 |
| 7 | `packages/ai-parrot/src/parrot/bots/database/toolkits/sql.py` | `SQLToolkit._check_query_safety` | 578-599 | sqlglot safety check; where a table gate fits | F004 |
| 8 | `packages/ai-parrot/src/parrot/bots/database/toolkits/sql.py` | `SQLToolkit.explain_query` | 384-400 | `EXPLAIN ANALYZE` executes the statement | F004 |
| 9 | `packages/ai-parrot/src/parrot/bots/database/toolkits/postgres.py` | `PostgresToolkit._resolve_table` | 343-380 | table whitelist of the CRUD tools, only when `tables` is set | F004 |
| 10 | `packages/ai-parrot/src/parrot/bots/database/agent.py` | `DatabaseAgent.configure` | 340-382 | builds router and cache partitions once from shared toolkit state | F005, F013 |
| 11 | `packages/ai-parrot-tools/src/parrot_tools/querysource/toolkit.py` | `QuerysourceToolkit._pre_execute` | 860-863 | ignores the permission context | F006 |
| 12 | `packages/ai-parrot-tools/src/parrot_tools/querysource/catalog.py` | `TenantGuard` | — | static `programs` allowlist; `None` means unrestricted | F018, F006 |
| 13 | `packages/ai-parrot-tools/src/parrot_tools/querysource/config.py` | `QuerysourceToolkitConfig` | 10-22 | persisted configuration, `extra="forbid"` | F006 |
| 14 | `packages/ai-parrot/src/parrot/mcp/_toolkit_templates/querysource.yaml` | `querysource` | — | mcp-local defaults: write and raw SQL on, `programs` unset | F018 |
| 15 | `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` | `DatasetManager.replay_datasources` | 2444-2493 | materializes `DatasourceSpec` descriptors | F007 |
| 16 | `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` | `DatasetManager._pre_execute` | 3144-3204 | stores the per-call context in a ContextVar; guards skip without a context | F007 |
| 17 | `packages/ai-parrot-server/src/parrot/handlers/user_objects.py` | `UserObjectsHandler._register_context_datasources` | 556-601 | builds a session catalog from a declared context (FEAT-949) | F007, F022 |
| 18 | `packages/ai-parrot/src/parrot/tools/dataset_manager/sources/query_slug.py` | `QuerySlugSource` | 84-130 | accepts `tenant` and `principal`; tenant is in the cache key | F007, F023 |
| 19 | `packages/ai-parrot/src/parrot/tools/dataset_manager/sources/resolver.py` | `resolve_physical_resources` | — | fixed PBAC identity of a slug: `source:read` on `query_slug:<tenant\|public>:<slug>` | F017 |
| 20 | `packages/ai-parrot/src/parrot/tools/databasequery/tool.py` | `DatabaseQueryTool` | — | existing free-SQL gate: resolver → `authorize_source` → RLS | F015 |
| 21 | `packages/ai-parrot/src/parrot/metrics/store.py` | `MetricStore` | 10-25 | store protocol to copy | F008 |
| 22 | `packages/ai-parrot/src/parrot/metrics/registry.py` | `MetricView` | 19-71 | global + tenant overlay; tenant shadows global | F008 |
| 23 | `packages/ai-parrot-server/src/parrot/handlers/models/metric_definitions.py` | `PgMetricDefinitionStore` | 143-165 | Postgres store: nullable tenant, visibility, JSONB payload, version | F008 |
| 24 | `packages/ai-parrot-server/src/parrot/handlers/metric_definitions.py` | `MetricDefinitionsHandler._write_gate` | 55-65 | REST write gate on `RequestScope` | F008, F011 |
| 25 | `packages/ai-parrot-server/src/parrot/server/migrations/providers.py` | `metric_definitions_set` | 26-33 | `MigrationSet` that declares table ownership | F008 |
| 26 | `packages/ai-parrot-server/src/parrot/handlers/scope.py` | `SessionScopeResolver` | — | one tenant, only when the session has exactly one program | F019, F011 |
| 27 | `packages/ai-parrot-server/src/parrot/handlers/crew/_tenancy.py` | `resolve_session_tenant` | — | a second tenant resolver with a different rule | F019 |
| 28 | `packages/ai-parrot-tools/src/parrot_tools/metrics/toolkit.py` | `MetricsToolkit._get_querysource` | 43-73 | calls an internal `QuerysourceToolkit` directly, bypassing `_pre_execute` | F010 |
| 29 | `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_adapters.py` | `PgGraphAdapter.__init__` | 262-283 | private `PostgresToolkit` used as infrastructure | F010 |
| 30 | `packages/ai-parrot-tools/src/parrot_tools/navigator/toolkit.py` | `NavigatorToolkit` | 42 | subclass of `PostgresToolkit` | F010 |
| 31 | `packages/ai-parrot/src/parrot/knowledge/wiki/schema/models.py` | `SchemaSourceConfig` | — | `dsn_env`: credentials by environment-variable name | F021 |
| 32 | `packages/ai-parrot-server/src/parrot/handlers/credentials.py` | `CredentialsHandler` | 51-60 | per-user session vault, not a shared connection registry | F009 |
| 33 | `packages/ai-parrot-semantic/src/parrot/semantic/governance/pbac.py` | `PbacGate` | 24-63 | calls `DataPlanePolicyGuard` without reaching its fail-open branch | F020 |
| 34 | `packages/ai-parrot-semantic/src/parrot/semantic/toolkit.py` | `SemanticLayerToolkit` | 38-41 | executes compiled SQL through a database toolkit | F020 |

Lines marked "—" come from wiki or grep findings and were not read line by line; the spec re-reads them.

### 2.2 Constraints Discovered

- **The gate cannot live only in `_pre_execute`.** The context reaches that hook on the tool path, but
  in-process callers (`MetricsToolkit._get_querysource`) call toolkit methods directly and skip it.
  *Implication*: the gate sits where data is reached (`SlugCatalog.get_allowed` / `list`, the SQL gate) and
  reads the caller from a ContextVar. *Evidence*: F001, F010
- **Toolkit instances are shared across users.** `DatabaseAgent.configure` computes its router and cache
  once. *Implication*: a per-caller catalog view cannot be instance state, and the shared metadata cache
  must never decide visibility. Three closed ledger issues are this same class of bug. *Evidence*: F005, F022
- **navigator-auth denies by default, loads YAML policies at startup, and its tenant is an integer
  `(org_id, client_id)` pair.** *Implication*: tenant and category are filtered by the catalog before PBAC;
  clearance is a small fixed policy set, never one policy per entry. Dataset visibility "by default" today
  comes from a baseline `allow dataset:*` policy, which the catalog must not rely on. *Evidence*: F003, F024, F016
- **A slug already has one PBAC identity**: `source:read` on `query_slug:<tenant|public>:<slug>`.
  *Implication*: a `query_slug` entry reuses that resource string. QuerySource's own PBAC is defence in
  depth only, because it is a no-op in a process with no PBAC runtime. *Evidence*: F017, F023
- **`SQLToolkit.execute_query` and `explain_query` have no table gate, and the InfluxDB, Elastic and
  DocumentDB toolkits do not speak SQL.** *Implication*: sqlglot table validation covers the SQL toolkits
  only. *Evidence*: F004
- **No shared named-connection registry exists.** *Implication*: an entry references its connection by
  environment-variable name, the `dsn_env` convention. *Evidence*: F009, F021
- **`RequestScope.tenant` is a write target, a read filter and a partition key, and the single-tenant rule
  is deliberate (FEAT-535).** *Implication*: add a `tenants` set beside `tenant`; do not change the type of
  `tenant`. *Evidence*: F011, F019
- **No registry invalidates caches across gunicorn workers.** *Implication*: revocations need a short TTL
  or a version check per call. *Evidence*: F008
- **`QuerysourceToolkitConfig` is `extra="forbid"`, and the mcp-local template ships with write and raw SQL
  enabled.** *Implication*: new fields are added to the model, and the template defaults change with the
  hard cut. *Evidence*: F006, F018

### 2.3 Recent History (Relevant)

| Commit / feature | When | Message | Touched |
|---|---|---|---|
| FEAT-975 | 2026-12-05 | `authorized_identity` / `identity_eval_context` | `parrot/auth/permission.py` |
| FEAT-949 + follow-ups | 2026-12-03/04 | dataset contexts; fail-closed dataset policy; session catalog isolation | `tools/dataset_manager/`, `handlers/` |
| FEAT-938, FEAT-978 | 2026-12-03/04 | `DatabaseAgent` graph mode and fix | `bots/database/agent.py` |
| FEAT-880 | 2026-11-12 | semantic source, `self_governed` sources | `tools/dataset_manager/` |

All of it is merged. `parrot_tools/querysource`, `bots/database/toolkits/*`, `handlers/scope.py` and
`parrot/metrics` have no commit in 45 days. No unmerged branch, open PR or recent spec plans this work
(F012, F013, F014). The spec must re-read `tool.py` and `permission.py`, which are fresh code.

---

## 3. Probable Scope

### Design in one page

**Entry.** One row per dataset: `name`, `tenant` (nullable), `category`, `data_type`, `product`,
`confidentiality` (`public < internal < confidential < restricted`), `payload` (a `DatasourceSpec`),
`connection_env` (name of the environment variable that holds the DSN, never the DSN), `metadata` (JSONB
snapshot) with `refreshed_at`, `is_active`, `version`. The four categorization fields are indexed scalar
columns, because they are filtered in SQL.

**Tenancy.** `tenant` NULL is a global template, run with the caller's tenant. A fixed `tenant` belongs to
that tenant only. A tenant entry shadows a global entry of the same name, evaluated per tenant.

**Effective access.** For every call:

```
entries visible = agent grant (declarative filter, e.g. {"category": "finance"})
                ∩ caller tenants (session programs; narrowed to one by an active tenant)
                ∩ caller clearance (confidentiality level, resolved by PBAC on groups)
```

**Active tenant.** A caller scope carries a tenant set and an optional active `tenant`. When the active
tenant is set, only that tenant is served. It can only narrow: it must be one of the caller's tenants, or
the call is denied. It is set by the server or the agent configuration, never by a tool argument the model
writes. With no active tenant, a caller with several programs is offered a global template once per tenant
(`epson.sales`, `hisense.sales`), so the tenant is part of the name the model sees.

**Default deny, from code.** A toolkit under the hard cut denies when it has no catalog or no caller. The
only exemption is a code-only constructor flag for trusted in-process consumers; stored configuration
(Agent Studio specs, `.parrot/mcp-toolkits.yaml`) cannot set it.

**Callers without a session.** An anonymous caller has the lowest clearance: `public` entries only. A
global template then needs a tenant declared in the server configuration. `allow_uncataloged` is a
migration flag — off by default, server configuration only, still limited by `programs`, every use logged;
a catalogued, non-public slug is always denied, flag or not.

### What's New

- **`parrot/datacatalog/` (core)** — `CatalogEntry`, `CatalogStore` protocol, in-memory store,
  `DataCatalog.resolve(caller, grant)`. Named `datacatalog` because `parrot.semantic.catalog` exists.
  *If not built*: no curated list exists; every dataset stays hand-declared in code.
- **`CallerScope`** — one neutral identity (user, tenant set, active tenant, groups, clearance) built from
  a `PermissionContext`, a `RequestScope`, a `SystemAccount` or an anonymous caller.
  *If not built*: three toolkits and the REST handler would each read identity differently, and
  session-less callers would have no defined clearance.
- **`PgDataCatalogStore`, `DataCatalogHandler`, `MigrationSet` (server)** — CRUD including DELETE, and
  `POST …/{id}/refresh`. Writes accept an explicit tenant from an administrator or superuser.
  *If not built*: administrators cannot manage entries without code or SQL.
- **QuerySource gate** — the catalog decision inside `SlugCatalog.get_allowed` and `list`, with the caller
  from a ContextVar. *If not built*: the toolkit keeps running any slug of its programs with no user check.
- **SQL gate** — sqlglot table extraction in front of `execute_query` and `explain_query`, a filtered
  `search_schema` / `describe_table`, and a per-request table set for the CRUD tools; the same gate on
  `DatabaseQueryToolkit` / `DatabaseQueryTool`. *If not built*: the catalog is discovery only and the model
  can still query any table of the allowed schemas.
- **DatasetManager adapter** — resolve the entries for the caller and replay them into the session catalog.
  *If not built*: DatasetManager agents still need datasets typed into their configuration.
- **Metadata refresh** — a JSONB snapshot per entry, filled from what each kind already offers.
  *If not built*: entries carry no schema for the agent; the request asks for a refresh endpoint.
- **`allow_uncataloged` and anonymous `public` clearance.**
  *If not built*: `parrot mcp-local querysource` stops working on the day of the hard cut.
- **Prerequisite feature (separate spec): `RequestScope.tenants`** — an additive set, filled by one shared
  resolver. *If not built*: a user with several programs gets no tenant and sees nothing.

### What Changes

- **`packages/ai-parrot-tools/src/parrot_tools/querysource/toolkit.py`::`QuerysourceToolkit`** — accepts
  `data_catalog`; stores the caller in `_pre_execute`; a model-supplied `tenant` is checked against the
  caller, never trusted. *Evidence*: F006
- **`packages/ai-parrot-tools/src/parrot_tools/querysource/catalog.py`::`TenantGuard`** — composed with the
  catalog decision; `programs=None` no longer means unrestricted. *Evidence*: F018
- **`packages/ai-parrot-tools/src/parrot_tools/querysource/config.py`::`QuerysourceToolkitConfig`** — new
  fields `data_catalog`, `allow_uncataloged`. *Evidence*: F006
- **`packages/ai-parrot/src/parrot/mcp/_toolkit_templates/querysource.yaml`** — safe defaults; declares
  `programs` and the migration flag. *Evidence*: F018
- **`packages/ai-parrot/src/parrot/bots/database/toolkits/sql.py`::`SQLToolkit.execute_query`** — table
  gate before execution; the same for `explain_query`. *Evidence*: F004
- **`packages/ai-parrot/src/parrot/bots/database/toolkits/postgres.py`::`PostgresToolkit._resolve_table`**
  — reads the per-request allowed table set. *Evidence*: F004
- **`packages/ai-parrot/src/parrot/tools/databasequery/tool.py`::`DatabaseQueryTool`** — the catalog check
  joins its existing resolver → guard chain. *Evidence*: F015
- **`packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py`::`DatasetManager.replay_datasources`** —
  threads the tenant and resolves the connection reference before replay; with a catalog attached, a
  missing context denies. *Evidence*: F007
- **`packages/ai-parrot-server/src/parrot/handlers/user_objects.py`::`UserObjectsHandler._register_context_datasources`**
  — builds the session catalog from resolved entries. *Evidence*: F007
- **`packages/ai-parrot-tools/src/parrot_tools/metrics/toolkit.py`::`MetricsToolkit._get_querysource`** —
  passes the caller to the internal toolkit. *Evidence*: F010
- **`packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_adapters.py`::`PgGraphAdapter.__init__`**
  and **`packages/ai-parrot-tools/src/parrot_tools/navigator/toolkit.py`::`NavigatorToolkit`** — take the
  code-only exemption. *Evidence*: F010
- **`packages/ai-parrot-server/src/parrot/handlers/scope.py`::`SessionScopeResolver`** — (prerequisite
  feature) fills `tenants`. *Evidence*: F019, F011

### What's Untouched (Non-Goals)

- `parrot/clients/base.py`.
- navigator-auth itself: no new resource type, no engine change.
- QuerySource's own PBAC layer and its tenant stores.
- The schema plane as a discovery store; its `tables` list stays a discovery scope, not an allowlist.
- The semantic layer's `GovernancePipeline`.
- Deferred: InfluxDB, Elastic and DocumentDB toolkits as catalogued sources — they are denied under the
  hard cut; a follow-up feature catalogues them (entry = measurement / index / collection).
- Deferred: a shared connections table with its own CRUD — build it when environment variables stop
  scaling (many tenants with their own databases).
- Deferred: per-entry PBAC policies authored through REST — needs a database-backed policy store.
- Deferred: column-level catalog rules — `DatasetPolicyGuard.filter_columns` exists; add when an entry
  needs masked columns.
- Deferred: push invalidation across workers — a short TTL plus a version check, until revocation latency
  is measured as a problem.
- Deferred: a frontend catalog UI.

### Patterns to Follow

- The FEAT-756 registry shape: protocol in core; Pg store, `BaseView` and `MigrationSet` in the server. *Evidence*: F008
- A ContextVar-scoped caller (`_pctx_var`) and a per-request session catalog. *Evidence*: F007, F022
- `PbacGate`: call the guard without ever reaching its fail-open branch. *Evidence*: F020
- `DatabaseQueryTool._execute`: resolver → authorize → RLS for free SQL. *Evidence*: F015
- `dsn_env`: store a reference to the secret, never the secret. *Evidence*: F021
- A tenant is never taken from tool arguments the model writes (`MetricsToolkit`). *Evidence*: F010

### Integration Risks

- **A gate only in `_pre_execute` is bypassed by in-process callers**: gate at the data choke points and
  test through `MetricsToolkit`. *Evidence*: F010, F006
- **A per-user view leaks through shared toolkit state or the shared metadata cache**: request-scoped view
  through a ContextVar; the cache never decides visibility. *Evidence*: F005, F022
- **The hard cut breaks trusted infrastructure**: code-only exemption, not settable from stored
  configuration. *Evidence*: F010, F021
- **Raw SQL nodes, external sources and inline pipelines in `QuerysourceToolkit` reach data without a
  slug**: denied under a catalog unless explicitly enabled; never for anonymous callers. *Evidence*: F006, F018
- **Stale grants for the cache TTL after a revocation**: short TTL plus a `version` check. *Evidence*: F008
- **Two tenant axes in QuerySource (store schema vs. program allowlist)**: the entry records the slug's
  store separately from the catalog tenant, so a global template cannot resolve to a different slug per
  caller. *Evidence*: F018
- **Reversed decisions**: FEAT-228 fail-open on a missing context (F015), FEAT-558 U4 unrestricted
  `programs` (F018), FEAT-535 single tenant for reads (F019). The spec must state each reversal and update
  the documents that record the old rule. The prerequisite feature overlaps the FEAT-442 `TenantContext`
  plan and must say whether it supersedes or feeds it. *Evidence*: F015, F018, F019

---

## 4. Confidence Map

| ID | Claim | Evidence | Confidence | Reasoning |
|----|-------|----------|------------|-----------|
| C1 | The permission context already reaches every toolkit `_pre_execute` | F001 | high | read of `ToolkitTool._execute` |
| C2 | `QuerysourceToolkit` has one choke point for slug reads and ignores the caller today | F006 | high | every guard call site grepped |
| C3 | SQL toolkits have no table gate on `execute_query` / `explain_query` | F004 | high | direct read |
| C4 | `DatasourceSpec` + `replay_datasources` materialize an entry with no new registration code | F007 | high | replay function and both callers read |
| C5 | The metric registry is a copyable template that needs four changes | F008 | high | store, handler and DDL read |
| C6 | navigator-auth denies by default; dataset visibility comes from a baseline allow policy | F024, F016, F003 | high | verified against the installed 0.29.0 |
| C7 | Tenant and category must be filtered by the catalog, not by PBAC | F024, F003 | high | PBAC tenant is an integer pair; resources match by name |
| C8 | The hard cut in `src` touches MetricsToolkit, NavigatorToolkit, PgGraphAdapter, the schema live producer and DatabaseAgent | F010, F021, F005 | medium | construction sites grepped; two of them not read in full |
| C9 | A logged-in `mcp-local` carries one tenant and roles, no programs or groups | F002 | medium | CLI principal builder checked by grep only |
| C10 | `RequestScope` can gain a `tenants` set without touching existing consumers | F011, F019 | medium | consumer list is count-level; one citation failed the probe (core uses `MemoryRequestScope`, another type) |
| C11 | No shared named-connection registry exists | F009 | medium | two handlers read in part |
| C12 | No in-flight branch, PR or spec collides | F014, F012, F013 | medium | spec bodies not searched |
| C13 | The semantic layer runs SQL through `DatabaseQueryToolkit`, a third free-SQL surface | F020, F015 | medium | seen by grep |
| C14 | A short TTL is enough for revocation | F008 | low | no measurement |

Distribution: **7** high, **6** medium, **1** low.

---

## 5. Open Questions

### Resolved (during the brainstorm and proposal phase)

- [x] **Hard cut or opt-in?** — *Resolved*: hard cut; both toolkits work only through a catalog and inherit the permission context.
- [x] **Is the catalog security or discovery in the database toolkit?** — *Resolved*: security; the SQL is validated against the allowed tables.
- [x] **How are resources filtered by categorization?** — *Resolved*: in the catalog, by tenant, category, data type and product.
- [x] **Single or multiple tenants per caller?** — *Resolved*: multi-tenancy; tenant is Navigator's `program_slug`.
- [x] **Global or per-tenant entries?** — *Resolved*: both, in one table; the tenant entry shadows the global one.
- [x] **Confidentiality: levels or labels?** — *Resolved*: ordered levels.
- [x] **Callers without a session?** — *Resolved*: `public` entries only, plus the `allow_uncataloged` migration flag, off by default.
- [x] **U1 — Does the hard cut cover `DatabaseQueryToolkit` / `DatabaseQueryTool`?** — *Resolved*: "si". *Resolves claims*: C13, C8
- [x] **U2 — Non-SQL database toolkits?** — *Resolved*: "correcto, un follow-up feat los cubrirá" (denied until then). *Resolves claims*: C3
- [x] **U3 — Connection reference?** — *Resolved*: "si, por ahora una variable de entorno". *Resolves claims*: C11
- [x] **U4 — Tenant of a global template for a multi-program caller?** — *Resolved*: one entry per tenant, and "podríamos tener un atributo 'tenant' que de no ser nulo, debería entregar solo ese tenant" — the active tenant narrows the set to one. *Resolves claims*: C10
- [x] **U5 — Exemption of trusted consumers, and DatasetManager without a context?** — *Resolved*: "la denegación debe ser por defecto, desde código" — default deny; exemption is code-only. *Resolves claims*: C8

### Unresolved (defer to spec / implementation)

- [ ] **Does `DatasetPolicyGuard` produce `dataset:dataset:<name>` in the engine?** — *Owner*: spec author.
  *Blocks claims*: C6. A read of the guard against the Rust matcher settles it.
- [ ] **Does `DatabaseAgent.create_system_prompt` inject table names outside `search_schema`?** — *Owner*: spec author.
  *Blocks claims*: C8. If it does, the prompt is one more surface to filter.
- [ ] **Cache TTL value for the resolved catalog.** — *Owner*: spec author. *Blocks claims*: C14.

---

## 6. Recommended Next Step

**`/sdd-spec FEAT-988`** — *Rationale*: localization is high-confidence and the design was explored with
the owner; every architectural fork is now an owner decision recorded in §5.

Write the prerequisite first as its own spec: **`RequestScope.tenants`** (additive tenant set, one shared
resolver, statement on FEAT-442). FEAT-988 depends on it for multi-program callers only; the rest of the
catalog can be built in parallel.

### Alternatives

- **`/sdd-brainstorm FEAT-988`** — only if the per-request view mechanism (ContextVar vs. a request-scoped
  toolkit copy) should be compared in depth before the spec.
- **Manual review** — of §3 "Reversed decisions", before the spec changes three recorded rules.

---

## 7. Research Audit

| Artifact | Path |
|----------|------|
| State checkpoints | `sdd/state/FEAT-988/state.json` |
| Source (raw) | `sdd/state/FEAT-988/source.md` |
| Research plan | `sdd/state/FEAT-988/research_plan.json` |
| Findings (digests) | `sdd/state/FEAT-988/findings/F001-*.md` … `F024-*.md` |
| Lane originals and citation probe | `sdd/state/FEAT-988/findings/.audit/` |
| Synthesis (JSON) | `sdd/state/FEAT-988/synthesis.json` |

**Budget consumed** (profile `default`, three parallel lanes):
- Files read: 32 / 40
- Grep calls: 27 / 25 — the codebase lane used 25 against its quota of 20, with symbol-location greps in
  place of full reads of very large files
- Git calls: 10 / 10
- Truncated: **no**

**Citation check**: 144 citations checked with the `sdd-contract-probe` fixed commands, run inline. One was
missing and is tagged in F011; nine point to sibling repositories (QuerySource, navigator-auth) and were
not checked here.

**Mode determination**: `auto` → `enrichment` (additive request).

**Gates**: the research plan was not shown for approval (it only verified points already agreed in the
brainstorm); the synthesis and the five unknowns were reviewed and answered by the owner.

---

## 8. Provenance

| Field | Value |
|-------|-------|
| Generated by | `/sdd-proposal v1.0` |
| Synthesis prompt | `sdd/templates/synthesis.prompt.md v1.0` |
| Plan prompt | `sdd/templates/research_plan.prompt.md v1.0` |
| Schema versions | state=1.0, synthesis=1.0, research_plan=1.0 |
| Operator | Jesus Lara with Claude Code |
