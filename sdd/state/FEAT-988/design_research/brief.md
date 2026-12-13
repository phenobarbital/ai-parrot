<!--
  sdd/templates/design_research.prompt.md — neutral design-research brief (FEAT-545).
  Rendered by /sdd-spec section 3b and piped to `codex exec ... --output-schema
  design_research.schema.json`.
  FORBIDDEN INPUTS: never paste the spec draft, the spec author's reasoning, a preferred
  conclusion, or any text written by the model that will author the spec. The brief carries
  ONLY the accepted exploration document (brainstorm/proposal) and verified code anchors.
  Placeholders (double-curly-brace tokens, deliberately NOT written with literal braces in
  this comment — a renderer that does a naive whole-document string replace must not also
  rewrite this sentence): problem_statement, constraints_and_goals,
  recommended_option_or_scope, code_context_paths, open_questions, question.
-->
# Independent design review — read-only

You are an independent design reviewer for **ai-parrot**, an async-first Python
framework for AI agents (aiohttp, Pydantic v2).
You have read-only access to the repository in your working directory.

## Rules
1. Read the code you cite. Every `affected_paths` entry must be a repo-relative
   path you actually opened; suggestions with unverifiable paths are discarded.
2. Judge the design intent below against what exists in the repository: what is
   missing, what is risky, what would be simpler, what the codebase already
   provides that the intent re-invents.
3. Do not restate the intent, do not praise it, do not write code. Propose at
   most 12 concrete, falsifiable suggestions, each tagged with a kind
   (`architecture` | `api` | `testing` | `risk` | `alternative`), a risk level and
   your confidence.
4. Output exactly ONE JSON object conforming to the schema you were given — no
   markdown fences, no prose before or after.

## Accepted design intent (verbatim from the exploration document)

### Problem statement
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

### Constraints and goals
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

### Recommended option / probable scope
### Design in one page

**Entry.** One row per dataset: `name`, `tenant` (nullable), `category`, `data_type`, `product`,
`confidentiality` (`public < internal < confidential < restricted`), `payload` (a `DatasourceSpec`),
`connection_env` (name of the environment variable that holds the DSN, never the DSN), `metadata` (JSONB
snapshot) with `refreshed_at`, `is_active`, `version`. The four categorization fields are indexed scalar
columns, because they are filtered in SQL.

**Tenancy.** `tenant` NULL is a global template, run with the caller's tenant. A fixed `tenant` belongs to
that tenant only. A tenant entry shadows a global entry of the same name, evaluated per tenant.

**Effective access.** For every call:

entries visible = agent grant (declarative filter, e.g. {"category": "finance"})
                ∩ caller tenants (session programs; narrowed to one by an active tenant)
                ∩ caller clearance (confidentiality level, resolved by PBAC on groups)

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

### Verified code anchors (paths only — open them yourself)
packages/ai-parrot-semantic/src/parrot/semantic/governance/pbac.py
packages/ai-parrot-semantic/src/parrot/semantic/toolkit.py
packages/ai-parrot-server/src/parrot/handlers/credentials.py
packages/ai-parrot-server/src/parrot/handlers/crew/_tenancy.py
packages/ai-parrot-server/src/parrot/handlers/metric_definitions.py
packages/ai-parrot-server/src/parrot/handlers/models/metric_definitions.py
packages/ai-parrot-server/src/parrot/handlers/scope.py
packages/ai-parrot-server/src/parrot/handlers/user_objects.py
packages/ai-parrot-server/src/parrot/server/migrations/providers.py
packages/ai-parrot/src/parrot/auth/pbac.py
packages/ai-parrot/src/parrot/auth/permission.py
packages/ai-parrot/src/parrot/auth/system_account.py
packages/ai-parrot/src/parrot/bots/database/agent.py
packages/ai-parrot/src/parrot/bots/database/toolkits/postgres.py
packages/ai-parrot/src/parrot/bots/database/toolkits/sql.py
packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_adapters.py
packages/ai-parrot/src/parrot/knowledge/wiki/schema/models.py
packages/ai-parrot/src/parrot/mcp/local_cli.py
packages/ai-parrot/src/parrot/mcp/_toolkit_templates/querysource.yaml
packages/ai-parrot/src/parrot/metrics/registry.py
packages/ai-parrot/src/parrot/metrics/store.py
packages/ai-parrot/src/parrot/tools/databasequery/tool.py
packages/ai-parrot/src/parrot/tools/dataset_manager/sources/query_slug.py
packages/ai-parrot/src/parrot/tools/dataset_manager/sources/resolver.py
packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py
packages/ai-parrot/src/parrot/tools/toolkit.py
packages/ai-parrot-tools/src/parrot_tools/metrics/toolkit.py
packages/ai-parrot-tools/src/parrot_tools/navigator/toolkit.py
packages/ai-parrot-tools/src/parrot_tools/querysource/catalog.py
packages/ai-parrot-tools/src/parrot_tools/querysource/config.py
packages/ai-parrot-tools/src/parrot_tools/querysource/toolkit.py

### Questions still open in the exploration document
- [ ] **Does `DatasetPolicyGuard` produce `dataset:dataset:<name>` in the engine?** — *Owner*: spec author.
  *Blocks claims*: C6. A read of the guard against the Rust matcher settles it.
- [ ] **Does `DatabaseAgent.create_system_prompt` inject table names outside `search_schema`?** — *Owner*: spec author.
  *Blocks claims*: C8. If it does, the prompt is one more surface to filter.
- [ ] **Cache TTL value for the resolved catalog.** — *Owner*: spec author. *Blocks claims*: C14.

---

## Question
Given this accepted design intent and these verified code anchors, how would you build it? What is missing, risky, or better done another way?
