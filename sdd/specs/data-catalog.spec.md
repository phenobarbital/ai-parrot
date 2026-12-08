---
type: feature
base_branch: dev
projects: [ai-parrot, ai-parrot-tools, ai-parrot-server, ai-parrot-semantic, docs]
tags: [data-catalog, pbac, multi-tenancy, querysource, database-toolkit, dataset-manager]
docs:
  policy: required
  pages:
    - wiki/tools/data-catalog.md
    - wiki/tools/querysource-toolkit.md
    - wiki/tools/mcp-local-toolkits.md
    - wiki/tools/dataset-context-profiles.md
  api_modules: [parrot.datacatalog]
---

# Feature Specification: Data Catalog — the only path to data for the query and database toolkits

**Feature ID**: FEAT-988
**Date**: 2026-12-08
**Author**: Jesus Lara
**Status**: approved
**Target version**: 2.4.0

---

## 1. Motivation & Business Requirements

### Problem Statement

Datasets reach agents by being typed into code or agent configuration: query slugs in `QuerysourceToolkit`,
tables in the database toolkits, descriptors in `DatasetManager`. Nothing curates them, nothing organizes
them by tenant or business area, and two of the three toolkits never look at who is asking:

- `QuerysourceToolkit._pre_execute` ignores the permission context; its only tenant control is a static
  `programs` list where `None` means unrestricted.
- `SQLToolkit.execute_query` and `explain_query` check the statement type only. `allowed_schemas` and `tables`
  scope schema search, not the SQL that runs.
- `DatabaseQueryToolkit` runs free SQL with credentials the model may supply.

The owner asked for a persisted **data catalog**: one Postgres table of curated entries (query slugs, tables,
SQL queries and the other `DatasourceSpec` kinds), organized by tenant, category, data type and product, with
an ordered confidentiality level, managed through REST by administrators, and enforced as the **only path to
data** for these toolkits. A finance agent is then configured with "category finance", and an Epson employee
asking it sees Epson finance data and nothing else. Adding a dataset is a row, not a code change.

### Goals

- G1. A catalog entry is one row: name, tenant (nullable), category, data type, product, confidentiality,
  a `DatasourceSpec` payload, a connection reference, and a metadata snapshot.
- G2. Effective access on every call is `agent grant ∩ caller tenants ∩ caller clearance`.
- G3. Hard cut: `QuerysourceToolkit`, the SQL database toolkits and `DatabaseQueryToolkit` reach data only
  through a catalog view. No catalog means no data. The denial is the default in code.
- G4. `DatasetManager` builds its session catalog from resolved entries, with no dataset typed into
  configuration.
- G5. Global entries (tenant NULL) and per-tenant entries live in one table; a tenant entry shadows the global
  entry of the same name.
- G6. Confidentiality is an ordered level (`public < internal < confidential < restricted`); the caller's
  clearance is resolved by PBAC.
- G7. A caller with several tenants sees a tenant-bound entry once per tenant; an active tenant narrows the
  set to one and can never widen it.
- G8. A caller with no session sees `public` entries only. `allow_uncataloged` keeps existing
  `parrot mcp-local querysource` setups working during migration; it is off by default.
- G9. Administrators manage entries through a REST CRUD, including delete and a metadata refresh endpoint.
- G10. Trusted in-process consumers are exempt through a mechanism that stored configuration cannot express.
- G11. Secrets are never stored in the catalog: an entry references its connection by environment-variable
  name.

### Non-Goals (explicitly out of scope)

- `parrot/clients/base.py`.
- navigator-auth itself: no new resource type, no engine change.
- QuerySource's own PBAC layer and its tenant stores.
- The schema plane as a discovery store; its `tables` list stays a discovery scope, not an allowlist.
- The semantic layer's `GovernancePipeline`.
- Changing `RequestScope` — that is FEAT-989 (`sdd/specs/request-scope-tenants.spec.md`).
- Deferred: InfluxDB, Elastic and DocumentDB toolkits as catalogued sources — they are denied under the
  hard cut; a follow-up feature catalogues them (entry = measurement / index / collection).
- Deferred: a shared connections table with its own CRUD — build it when environment variables stop
  scaling (many tenants with their own databases).
- Deferred: per-entry PBAC policies authored through REST — needs a database-backed policy store.
- Deferred: column-level catalog rules — `DatasetPolicyGuard.filter_columns` exists; add when an entry
  needs masked columns.
- Deferred: push invalidation across workers — a short TTL, until revocation latency is measured as a
  problem. A per-call version check is deferred with it.
- Deferred: a frontend catalog UI.
- Deferred: a tenant key on `sql`-kind global entries — a global `sql` entry must be tenant-agnostic or be
  written per tenant; add templated tenant binding when a real entry needs it.
- Deferred: catalog gating of `file`, `airtable`, `smartsheet`, `iceberg`, `mongo` and `deltatable` payloads in
  the SQL and QuerySource toolkits — those kinds are served through `DatasetManager` only.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:ab7c9b32be42aede7faf801f2fd18d48782c669697f341bc9823b648bac06b7c evaluation_digest=sha256:bfaf49a133011becb90062c3e7ad5e3c7bb4c839a73f381266004995ea18f005 rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

**One store, one resolver, three gates.** A new core package `parrot/datacatalog/` holds the entry model, the
store protocol with an in-memory and a Postgres implementation, the caller identity, and
`DataCatalog.resolve(caller)`, which returns a `CatalogView`. Each gated toolkit takes a `data_catalog`
argument and asks the view before it reaches data. The server package adds the REST handler and the migration
set.

**Entry.** `name`, `tenant`, `category`, `data_type`, `product`, `confidentiality`, `payload`
(`DatasourceSpec`), `connection_env`, `tenant_key`, `source_tenant`, `metadata` + `refreshed_at`, `is_active`,
`version`. The four categorization fields are indexed scalar columns because they are filtered in SQL. A
payload that carries `dsn` or `credentials` is rejected on write.

**Tenancy.**
- `tenant` set: the entry belongs to that tenant only.
- `tenant` NULL with `tenant_key`: a global template. It runs with the caller's tenant: `tenant_key` names
  the slug condition (query slugs) or the column (tables) that carries the tenant, and the gate forces it to
  the caller's effective tenants.
- `tenant` NULL without `tenant_key`: tenant-agnostic shared data (for example a regions table), the same for
  every caller.
- A tenant entry shadows a global entry of the same name, evaluated per tenant.
- Only a superuser writes global entries.

**Effective access**, computed per call and never stored on a toolkit instance:

```
view = entries matching the agent grant (category / data_type / product / names)
     ∩ entries whose tenant is NULL or in the caller's effective tenants
     ∩ entries whose confidentiality <= the caller's clearance
     ∩ is_active
```

Effective tenants are the caller's tenants, narrowed to one when an active tenant is set. The active tenant
comes from the agent grant (`CatalogGrant.tenant`) or from the server-resolved `RequestScope.tenant`; it must
be one of the caller's tenants or the view is empty. It never comes from a tool argument.

**Names the model sees.** With one effective tenant an entry is exposed under its `name`. With several, a
tenant-bound entry (fixed tenant, or global template) is exposed once per tenant as `<tenant>.<name>`. A
tenant-agnostic entry is always exposed once, as `name`.

**Caller.** `CallerScope` is the one identity the catalog reads. It is built from a `PermissionContext`
(tool path), from a `RequestScope` (REST path), or as anonymous. Gated toolkits bind it in `_pre_execute`
into a ContextVar; the gates read it where data is reached, so an in-process caller that skips the tool path
(`MetricsToolkit`) is still gated. A missing caller is the anonymous caller: clearance `public`, no tenants
except those the toolkit configuration declares.

**Clearance.** A `ClearanceResolver` returns the highest level the caller may read. The PBAC implementation
asks the shared `PolicyEvaluator` for `datasource:read` on `datasource:catalog:<level>`, highest level first.
That is four fixed resources, shipped as a sample policy file, never one policy per entry. It does not use the
`dataset` resource type, because the baseline `allow dataset:*` policy would grant every level. With no
evaluator, or on any error, clearance is `public`.

**Default deny, from code.** A gated toolkit with `data_catalog=None` raises `CatalogAccessDenied` on every
data call. The exemption is the sentinel object `TRUSTED_INTERNAL`, passed as `data_catalog` by code. YAML and
JSON configuration cannot produce that object, and the configuration models do not accept it.

**The three gates.**
- *QuerySource*: `SlugCatalog.get_allowed` and `SlugCatalog.list` are the only slug read paths. They keep the
  `TenantGuard` check and add the view check. Raw SQL nodes, external sources and files in pipelines are
  refused under a catalog. A model-supplied `tenant` argument is checked against the caller's tenants.
- *SQL toolkits*: `execute_query`, `explain_query`, `validate_query` and `PostgresToolkit.execute_sql`
  extract the physical tables with sqlglot and require every one to be a `table` entry of the view for the
  toolkit's connection; a global template adds a tenant predicate. `search_schema`, `describe_table` and the
  CRUD table whitelist are filtered by the view. The shared metadata cache is filtered after lookup and never
  decides visibility. InfluxDB, Elastic and DocumentDB toolkits deny.
- *DatabaseQueryToolkit*: the same table check before its existing resolver → guard chain; model-supplied
  credentials are refused, and the connection comes from the matched entries' `connection_env`.

**DatasetManager.** With a catalog attached, `load_catalog()` resolves the view and replays its
`DatasourceSpec` list through the existing `replay_datasources`. The view fills `dsn` from the environment at
that moment and adds the tenant to `permanent_filter`; nothing is persisted. The server builds the per-session
catalog the same way.

**Reversed decisions**, on purpose:
- FEAT-228: a missing permission context is fail-open in the data-plane gate. Under a catalog it is the
  anonymous caller (public only).
- FEAT-558 U4: `programs=None` means unrestricted. Under the hard cut nothing is reachable without a catalog
  entry, and `allow_uncataloged` requires `programs`.
- FEAT-535: one tenant per session. Catalog reads use the tenant set (FEAT-989); writes still need one tenant.

### Component Diagram

```
                       REST  /api/v1/datacatalog[/{id}[/refresh]]
                                     │  DataCatalogHandler (server)
                                     ▼
 navigator.data_catalog ◄── PgCatalogStore ──► CatalogStore (protocol) ◄── InMemoryCatalogStore
                                     ▲
 PermissionContext ─┐                │
 RequestScope ──────┼─► CallerScope ─┴─► DataCatalog.resolve(caller) ──► CatalogView
 (no session) ──────┘        ▲ ClearanceResolver (PBAC)                     │
                             │                                             │
        bind_caller() in _pre_execute (ContextVar)          ┌──────────────┼───────────────┬───────────────┐
                                                            ▼              ▼               ▼               ▼
                                              SlugCatalog.get_allowed   SQL gate     DatabaseQuery     DatasetManager
                                              SlugCatalog.list          (sqlglot)    Toolkit gate      .load_catalog()
                                              (QuerysourceToolkit)      SQLToolkit                     → replay_datasources
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `DatasourceSpec` | uses | entry payload, unchanged |
| `DatasetManager.replay_datasources` | uses | unchanged; fed by `CatalogView.datasources()` |
| `DatasetManager.__init__`, `DatasetManagerConfig` | extends | `data_catalog` argument / field |
| `UserObjectsHandler._register_context_datasources` | uses | called with the resolved view's descriptors |
| `QuerysourceToolkit`, `QuerysourceToolkitConfig` | extends | `data_catalog`, `allow_uncataloged` |
| `SlugCatalog.get_allowed` / `list` | modifies | view check after the guard check |
| `TenantGuard` | unchanged | composed with the view |
| `DatabaseToolkit.__init__` | extends | `data_catalog`, `catalog_connection` |
| `SQLToolkit.execute_query` / `explain_query` / `validate_query` / `search_schema` / `describe_table` | modifies | gate / filter |
| `PostgresToolkit._resolve_table` / `execute_sql` | modifies | view-based whitelist / gate |
| `InfluxDBToolkit`, `ElasticToolkit`, `DocumentDBToolkit` | modifies | deny unless trusted |
| `DatabaseQueryToolkit` | extends | `data_catalog`; gate on its query tools |
| `physical_tables`, `inject_rls_sql` | uses | table extraction, tenant predicate |
| `PolicyEvaluator.check_access` | uses | clearance |
| `parrot.auth.context._pctx_var` | uses | fallback source of the caller |
| `MetricsToolkit` | modifies | binds the caller; passes its catalog to the internal toolkit |
| `PgGraphAdapter`, `NavigatorToolkit`, schema `toolkit_for`, semantic `Executor` | modifies | pass `TRUSTED_INTERNAL` |
| `RequestScope.tenants` (FEAT-989) | depends | REST and session-catalog paths |
| `MigrationSet`, `BaseView`, `manager` router | uses | FEAT-756 registry shape |

### Data Models

```python
class Confidentiality(IntEnum):
    PUBLIC = 0
    INTERNAL = 1
    CONFIDENTIAL = 2
    RESTRICTED = 3

class CatalogEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")
    entry_id: str | None = None            # server-assigned
    name: str                              # ^[a-z][a-z0-9_-]{0,62}$ — no dots: "." separates tenant from name
    tenant: str | None = None
    category: str
    data_type: str | None = None
    product: str | None = None
    confidentiality: Confidentiality = Confidentiality.INTERNAL
    description: str | None = None
    payload: DatasourceSpec
    connection_env: str | None = None      # NAME of the env var holding the DSN; None = the toolkit default
    tenant_key: str | None = None          # global templates: slug condition / table column carrying the tenant
    source_tenant: str | None = None       # query_slug only: QuerySource tenant store; None = public.queries
    metadata: dict[str, Any] | None = None
    refreshed_at: datetime | None = None
    is_active: bool = True
    version: int = 1
    owner: str | None = None

class CatalogGrant(BaseModel):
    model_config = ConfigDict(extra="forbid")
    categories: list[str] | None = None
    data_types: list[str] | None = None
    products: list[str] | None = None
    names: list[str] | None = None
    tenant: str | None = None              # active tenant fixed by the agent configuration
```

```sql
CREATE TABLE IF NOT EXISTS navigator.data_catalog (
    entry_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name VARCHAR(63) NOT NULL,
    tenant VARCHAR(63) NULL,
    category VARCHAR(63) NOT NULL,
    data_type VARCHAR(63) NULL,
    product VARCHAR(63) NULL,
    confidentiality SMALLINT NOT NULL DEFAULT 1,
    kind VARCHAR(32) NOT NULL,
    description TEXT NULL,
    payload JSONB NOT NULL,
    connection_env VARCHAR(127) NULL,
    tenant_key VARCHAR(63) NULL,
    source_tenant VARCHAR(63) NULL,
    metadata JSONB NULL,
    refreshed_at TIMESTAMPTZ NULL,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    version INTEGER NOT NULL DEFAULT 1,
    owner VARCHAR NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (tenant, name),
    CHECK (confidentiality BETWEEN 0 AND 3)
);
CREATE UNIQUE INDEX IF NOT EXISTS data_catalog_global_uq ON navigator.data_catalog (name) WHERE tenant IS NULL;
CREATE INDEX IF NOT EXISTS data_catalog_filter_idx ON navigator.data_catalog (tenant, category, data_type, product);
```

### New Public Interfaces

See the Interface Skeletons in §3. REST surface:

| Method | Path | Who | Result |
|---|---|---|---|
| GET | `/api/v1/datacatalog` | any authenticated caller | entries of the caller's view; `?category=&data_type=&product=&tenant=` narrow it. An administrator also sees inactive entries of their tenants. |
| GET | `/api/v1/datacatalog/{entry_id}` | same | one entry, 404 when outside the view |
| POST | `/api/v1/datacatalog` | `may_administer` or superuser | 201; `tenant` in the body must be in `scope.tenants`; `tenant: null` requires a superuser |
| PUT | `/api/v1/datacatalog/{entry_id}` | same | 200; `version` mismatch gives 409 |
| DELETE | `/api/v1/datacatalog/{entry_id}` | same | 204, 404 when absent |
| POST | `/api/v1/datacatalog/{entry_id}/refresh` | same | 200 with the new `metadata` and `refreshed_at` |

Responses never include a DSN; `connection_env` is returned as a name.

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: entry and grant models | R7 | `DatasourceSpec` — verified: `packages/ai-parrot/src/parrot/tools/dataset_manager/config.py:118`. Does NOT Exist `parrot.datacatalog` (query: `ls packages/*/src/parrot/datacatalog`; `grep -rn "class CatalogEntry" packages/*/src`) | G1, G5, G6, G10, G11, AC 1–3 | 4 models, 1 exception, 1 sentinel | ~110 |
| M2: caller scope and clearance | R7 | `PermissionContext` — verified: `packages/ai-parrot/src/parrot/auth/permission.py:88`; `_pctx_var` — verified: `packages/ai-parrot/src/parrot/auth/context.py:33`; `PolicyEvaluator.check_access` call shape — verified: `packages/ai-parrot/src/parrot/auth/dataset_guard.py:327`; `to_eval_context` — verified: `permission.py:240`. Does NOT Exist `CallerScope` (query: `grep -rn "CallerScope\|bind_caller" packages/*/src`) | G2, G6, G7, G8, AC 4–7 | 1 dataclass, 3 functions, 1 protocol, 1 class | ~130 |
| M3: catalog stores | R7 | `MetricStore` shape — verified: `packages/ai-parrot/src/parrot/metrics/store.py:11`; `PgMetricDefinitionStore` idiom — verified: `packages/ai-parrot-server/src/parrot/handlers/models/metric_definitions.py:143`; `default_dsn` — verified: `packages/ai-parrot/src/parrot/conf.py:72`. Does NOT Exist `CatalogStore`, `navigator.data_catalog` (query: `grep -rn "data_catalog" packages/*/src`) | G1, G5, G9, AC 8–9 | 1 protocol, 2 stores | ~200 |
| M4: resolver and view | R7 | `physical_tables` — verified: `packages/ai-parrot/src/parrot/tools/dataset_manager/sources/resolver.py:69`; `inject_rls_sql` — verified: `packages/ai-parrot/src/parrot/tools/dataset_manager/sources/rls.py:72`. Does NOT Exist `DataCatalog`, `CatalogView` (same query as M1) | G2, G5, G7, G11, AC 10–15 | 2 classes | ~220 |
| M5: QuerySource gate | R7 | `SlugCatalog.get_allowed` — verified: `packages/ai-parrot-tools/src/parrot_tools/querysource/catalog.py:202`; `TenantGuard` — verified: `catalog.py:119`; `forced_conditions` — verified: `packages/ai-parrot-tools/src/parrot_tools/querysource/toolkit.py:110`. No caller check exists: `_pre_execute` at `toolkit.py:860` only blocks the write tool | G3, G8, AC 16–22 | view checks in 2 methods, 2 ctor args, 2 config fields, template defaults | ~120 |
| M6: SQL toolkit gate | R7 | `SQLToolkit._check_query_safety` — verified: `packages/ai-parrot/src/parrot/bots/database/toolkits/sql.py:578`; `PostgresToolkit._resolve_table` — verified: `packages/ai-parrot/src/parrot/bots/database/toolkits/postgres.py:343`. No table gate exists: `execute_query` at `sql.py:297` calls only `_check_query_safety` | G3, AC 23–29 | 1 gate method, calls at 6 sites, 3 deny sites | ~150 |
| M7: DatabaseQueryToolkit gate | R7 | `resolve_physical_resources` — verified: `resolver.py:120`; existing guard chain — verified: `packages/ai-parrot/src/parrot/tools/databasequery/tool.py:591` | G3, G11, AC 30–32 | 1 gate method, calls at 4 tools | ~80 |
| M8: DatasetManager adapter | R7 | `DatasetManager.replay_datasources` — verified: `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:2444`; `_register_context_datasources` — verified: `packages/ai-parrot-server/src/parrot/handlers/user_objects.py:556` | G4, AC 33–35 | 1 ctor arg, 1 method, 1 config field, 1 handler branch | ~70 |
| M9: REST handler and migration | R7 | `MetricDefinitionsHandler` — verified: `packages/ai-parrot-server/src/parrot/handlers/metric_definitions.py:29`; `metric_definitions_set` — verified: `packages/ai-parrot-server/src/parrot/server/migrations/providers.py:26`; route registration — verified: `packages/ai-parrot-server/src/parrot/manager/manager.py:2783`. Does NOT Exist `DataCatalogHandler` (query: `grep -rn "datacatalog" packages/ai-parrot-server/src`) | G9, AC 36–42 | 1 handler, 1 migration set, 2 SQL files, 3 routes | ~260 |
| M10: metadata refresh | R7 | `DataSource.prefetch_schema` — verified: `packages/ai-parrot/src/parrot/tools/dataset_manager/sources/base.py:54`; `replay_datasources` (as M8) | G9, AC 43 | 1 function | ~50 |
| M11: trusted consumers and MetricsToolkit | R6 | construction sites — verified: `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_adapters.py:275`, `packages/ai-parrot-tools/src/parrot_tools/navigator/toolkit.py:139`, `packages/ai-parrot/src/parrot/knowledge/wiki/schema/producers/live.py:18`, `packages/ai-parrot-semantic/src/parrot/semantic/toolkit.py:96`, `packages/ai-parrot-semantic/src/parrot/semantic/accounting/toolkit.py:173`, `packages/ai-parrot-tools/src/parrot_tools/metrics/toolkit.py:72` | G10, AC 44–46 | one argument per site | ~25 |
| M12: existing tests and examples | R6 | every test and example that builds a gated toolkit | AC 47 | `data_catalog=` argument or fixture per site | 0 |
| M13: documentation and sample policy | R7 | `wiki/tools/querysource-toolkit.md`, `wiki/tools/mcp-local-toolkits.md`, `policies/datasets/` | G6, AC 48 | 1 new page, 3 updated pages, 1 policy file | 0 |

Totals: 13 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 2 · new 11 · deferred 8 · est. new LOC 1415

M8 is R7 because its scoped deliverable includes a new catalog-adapter test file; the production adapter
continues to reuse `replay_datasources` unchanged. M13 is R7 because it creates the catalog guide and
sample clearance policy. These classifications do not expand either module’s implementation scope.

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1 | yes | models, validators and error type fixed below | — |
| M2 | yes | field list, tenant derivation rule, clearance algorithm and failure semantics fixed | — |
| M3 | yes | protocol, DDL and Pg idiom fixed; copies `PgMetricDefinitionStore` | — |
| M4 | no | — | shadowing, naming and tenant narrowing interact; the thinking model writes the blueprint with the truth table of §4 |
| M5 | no | — | touches every slug path, including pipeline validation; needs judgement on the raw-node paths |
| M6 | no | — | shared-cache filtering and the CRUD paths need a read of each method |
| M7 | yes | gate method and the four call sites fixed | — |
| M8 | yes | signatures fixed; reuses replay unchanged | — |
| M9 | yes | route table, gates and status codes fixed; copies the metric handler | — |
| M10 | no | — | the schema accessor after replay must be confirmed in code first (§8) |
| M11 | yes | one argument per listed site | — |
| M12 | yes | mechanical; list produced by grep at task time | — |
| M13 | yes | pages and content listed in §10 | — |

### Module 1: Entry and grant models
- **Path**: `packages/ai-parrot/src/parrot/datacatalog/models.py`, `packages/ai-parrot/src/parrot/datacatalog/__init__.py`
- **Responsibility**: the data shapes, the denial exception and the trusted sentinel.
- **Depends on**: `parrot.tools.dataset_manager.config.DatasourceSpec`.
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot/src/parrot/datacatalog/models.py  (new)
  class Confidentiality(IntEnum):
      """Ordered confidentiality level: PUBLIC < INTERNAL < CONFIDENTIAL < RESTRICTED."""

  class CatalogEntry(BaseModel):
      """One curated dataset. Fields as in §2 Data Models.

      Validation (raises ``ValueError``, surfaced as 422 by the REST handler):
        - ``name`` matches ``^[a-z][a-z0-9_-]{0,62}$``.
        - ``payload.dsn`` and ``payload.credentials``, where the kind has them, must be ``None``:
          secrets are never stored; use ``connection_env``.
        - ``connection_env`` matches ``^[A-Z][A-Z0-9_]{0,126}$``.
        - ``tenant_key`` is only allowed when ``tenant`` is ``None`` and ``payload.kind`` is
          ``query_slug`` or ``table``.
        - ``source_tenant`` is only allowed when ``payload.kind == "query_slug"``.
      """

  class CatalogGrant(BaseModel):
      """Declarative filter an agent or toolkit is configured with. ``None`` on a field means
      "any". ``tenant`` fixes the active tenant. An empty grant matches every entry the caller
      may see."""

      def matches(self, entry: CatalogEntry) -> bool:
          """True when ``entry`` satisfies every non-``None`` field."""

  class ResolvedEntry(BaseModel):
      """An entry as one caller sees it: ``entry``, ``tenant`` (the effective tenant, ``None``
      for tenant-agnostic entries) and ``exposed_name``."""

  class CatalogAccessDenied(PermissionError):
      """Raised by every gate. The message names the toolkit and the reason, never an entry the
      caller cannot see."""

  TRUSTED_INTERNAL: Final  # singleton of a private class; `data_catalog=TRUSTED_INTERNAL` exempts
                           # an in-process consumer. Not constructible from YAML/JSON.
  ```

### Module 2: Caller scope and clearance
- **Path**: `packages/ai-parrot/src/parrot/datacatalog/caller.py`
- **Responsibility**: one neutral identity, its ContextVar, and clearance resolution.
- **Depends on**: Module 1.
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot/src/parrot/datacatalog/caller.py  (new)
  @dataclass(frozen=True)
  class CallerScope:
      """Who is asking. ``tenants`` is the membership set; ``active_tenant`` narrows it to one."""
      user_id: str | None
      tenants: frozenset[str]
      active_tenant: str | None = None
      groups: frozenset[str] = frozenset()
      roles: frozenset[str] = frozenset()
      is_superuser: bool = False
      permission_context: "PermissionContext | None" = field(default=None, compare=False, hash=False)

      def __post_init__(self) -> None:
          """Normalize ``tenants`` / ``groups`` / ``roles`` to ``frozenset[str]`` (empty strings
          dropped). Raises ``TypeError`` for a ``str`` collection or a non-``str`` element. An
          ``active_tenant`` outside ``tenants`` is KEPT as given so that ``effective_tenants``
          returns the empty set — it is never silently replaced by another tenant."""

      @property
      def anonymous(self) -> bool:
          """True when ``user_id`` is ``None``."""

      def effective_tenants(self, grant_tenant: str | None = None) -> frozenset[str]:
          """``{t}`` when an active tenant ``t`` (the grant's, else the scope's) is in ``tenants``;
          the empty set when an active tenant is set but is NOT in ``tenants``; else ``tenants``."""

      @classmethod
      def from_permission_context(cls, pctx: "PermissionContext | None") -> "CallerScope":
          """Tool path. ``None`` gives the anonymous caller. ``tenants`` is
          ``session.metadata["programs"]`` when present; otherwise ``{session.tenant_id}`` only if
          it differs from ``session.user_id`` (``build_principal_context`` defaults the tenant to
          the principal — verified: permission.py:212). Groups from ``metadata["groups"]``.
          No active tenant is taken from the session."""

      @classmethod
      def from_request_scope(cls, scope: "RequestScope", pctx: "PermissionContext | None" = None) -> "CallerScope":
          """REST path (duck-typed: ``user_id``, ``tenant``, ``tenants``, ``groups``,
          ``is_superuser`` — FEAT-989). ``active_tenant`` is ``scope.tenant``."""

      @classmethod
      def anonymous_caller(cls, tenants: Iterable[str] = ()) -> "CallerScope":
          """No session. ``tenants`` come from the toolkit configuration, never from a caller."""

  def bind_caller(pctx: "PermissionContext | None") -> None:
      """Set the caller ContextVar for the running task. Called from a gated toolkit's
      ``_pre_execute`` on every call, including with ``None`` (pattern:
      semantic/accounting/toolkit.py:197)."""

  def current_caller(anonymous_tenants: Iterable[str] = ()) -> CallerScope:
      """The bound caller; else one built from ``_pctx_var`` (verified: auth/context.py:33);
      else the anonymous caller with ``anonymous_tenants``."""

  class ClearanceResolver(Protocol):
      async def clearance(self, caller: CallerScope) -> Confidentiality: ...

  class PbacClearanceResolver:
      """Clearance from the shared ``PolicyEvaluator``.

      Checks ``datasource:read`` on ``datasource:catalog:<level>`` (``ResourceType.DATASOURCE``)
      from RESTRICTED down and returns the first allowed level. Returns PUBLIC for an anonymous
      caller, when no level is allowed, when navigator-auth cannot be imported, and on any
      evaluator error (logged at WARNING). Never fails open.

      A ``DataCatalog`` built with NO resolver (a process without a PBAC runtime, such as a
      logged-in ``parrot mcp-local``) does not use this class: an authenticated caller gets
      ``DataCatalog.authenticated_clearance`` (default INTERNAL, ``DATA_CATALOG_DEFAULT_CLEARANCE``)
      and an anonymous caller gets PUBLIC. A resolver that is configured and fails still
      answers PUBLIC.
      """
      def __init__(self, evaluator: Any) -> None: ...
      async def clearance(self, caller: CallerScope) -> Confidentiality: ...
  ```

### Module 3: Catalog stores
- **Path**: `packages/ai-parrot/src/parrot/datacatalog/store.py`, `packages/ai-parrot/src/parrot/datacatalog/pg.py`
- **Responsibility**: persistence boundary; in-memory and Postgres backends.
- **Depends on**: Module 1.
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot/src/parrot/datacatalog/store.py  (new)
  @runtime_checkable
  class CatalogStore(Protocol):
      async def get(self, entry_id: str) -> CatalogEntry | None: ...
      async def list(self, *, tenants: Iterable[str] | None, grant: CatalogGrant | None = None,
                     include_inactive: bool = False) -> list[CatalogEntry]:
          """Global entries plus the entries of ``tenants`` (``None`` = every tenant, superuser
          listing only), filtered by ``grant`` in the store. No clearance filtering here."""
      async def save(self, entry: CatalogEntry, *, expected_version: int | None = None) -> CatalogEntry:
          """Insert (``entry_id`` None) or update; bumps ``version``. Raises
          ``CatalogVersionConflict`` on a version mismatch, ``ValueError`` on a duplicate
          ``(tenant, name)``."""
      async def delete(self, entry_id: str) -> bool: ...

  class CatalogVersionConflict(ValueError): ...
  class InMemoryCatalogStore: ...   # tests, notebooks, processes without Postgres

  # packages/ai-parrot/src/parrot/datacatalog/pg.py  (new)
  class PgCatalogStore:
      """Postgres ``CatalogStore`` over ``navigator.data_catalog`` (idiom:
      handlers/models/metric_definitions.py:143 — fresh ``AsyncDB("pg", dsn=...)`` per call,
      idempotent ``ensure_schema``). All values are bound parameters; grant fields become
      ``= ANY($n)`` predicates."""
      def __init__(self, dsn: str | None = None) -> None: ...
      async def ensure_schema(self) -> None: ...
  ```

### Module 4: Resolver and view
- **Path**: `packages/ai-parrot/src/parrot/datacatalog/catalog.py`
- **Responsibility**: compute the per-caller view and answer the gates.
- **Depends on**: Modules 1–3.
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot/src/parrot/datacatalog/catalog.py  (new)
  class DataCatalog:
      """Resolves entries for a caller. Safe to share across users: it keeps no caller state.

      Rows are cached per ``(frozenset(tenants), grant)`` for ``ttl`` seconds (default 30,
      ``DATA_CATALOG_TTL``); clearance and naming are applied on every call. The cache holds
      entries, never a decision about one caller.
      """
      def __init__(self, store: CatalogStore, *, grant: CatalogGrant | None = None,
                   clearance: ClearanceResolver | None = None, ttl: float = 30.0,
                   authenticated_clearance: Confidentiality = Confidentiality.INTERNAL) -> None: ...

      @classmethod
      def from_config(cls, value: "DataCatalog | CatalogGrant | dict | None") -> "DataCatalog | None":
          """Toolkit constructors call this. A ``DataCatalog`` is returned as is; a grant or dict
          builds one over ``PgCatalogStore()``; ``None`` stays ``None``. ``TRUSTED_INTERNAL`` is
          NOT accepted here — toolkits test for it by identity before calling."""

      async def resolve(self, caller: CallerScope) -> "CatalogView":
          """Apply grant, effective tenants, shadowing, clearance and ``is_active``. A superuser
          still gets only the tenants of the caller's set. Never raises for "nothing visible":
          returns an empty view."""

      def invalidate(self) -> None: ...

  class CatalogView:
      """What one caller may reach. Immutable; built per call."""
      entries: tuple[ResolvedEntry, ...]

      def slug(self, slug: str, *, source_tenant: str | None) -> list[ResolvedEntry]:
          """``query_slug`` entries for this slug in this store (empty = not catalogued for the caller)."""
      def is_catalogued_slug(self, slug: str, *, source_tenant: str | None) -> bool:
          """True when ANY entry exists for the slug, visible or not — decided by the catalog,
          used only to refuse ``allow_uncataloged`` for a catalogued, non-visible slug."""
      def tables(self, *, driver: str, connection_env: str | None) -> dict[str, list[ResolvedEntry]]:
          """``schema.table`` (lower case) → entries of kind ``table`` for that connection."""
      def authorize_sql(self, sql: str, *, driver: str, dialect: str,
                        connection_env: str | None) -> str:
          """Return the SQL to run. Extracts physical tables (``physical_tables``, which already
          excludes CTE aliases and walks nested queries); raises ``CatalogAccessDenied`` when the
          SQL does not parse, when extraction is empty, when a name has more than two parts
          (a catalog/database-qualified name), or when a table is outside ``tables(...)``. An
          unqualified name is resolved against the toolkit's primary schema by the caller before
          the lookup. A view is a table for this check: it must itself be catalogued. For a global
          template with ``tenant_key`` the tenant predicate is injected with ``inject_rls_sql``;
          values are the caller's effective tenants."""
      def datasources(self) -> list[BaseModel]:
          """``DatasourceSpec`` models ready for ``DatasetManager.replay_datasources``: ``name`` is
          the exposed name, ``dsn`` is read from ``os.environ[connection_env]`` now (entry skipped
          with a WARNING naming only the variable when it is unset), a global template adds
          ``{tenant_key: tenant}`` to ``permanent_filter``, and ``metadata`` carries
          ``catalog_entry_id`` and ``catalog_tenant`` so a registered dataset can be traced to
          its entry."""
  ```
  **Resolution key and order.** The view is keyed by `(effective tenant, name)`. For each effective tenant the
  entry with that fixed tenant wins over the global entry of the same name; a fixed-tenant entry never affects
  another tenant. Tenant-agnostic entries are keyed by `(None, name)` and are shadowed only when *every*
  effective tenant has its own entry of that name. `entries` is sorted by `exposed_name`. Exposed names cannot
  collide: `name` has no dot, and `<tenant>.<name>` always has one.
  `is_catalogued_slug` needs rows the caller cannot see; `resolve` therefore keeps the unfiltered slug keys of
  the fetched rows on the view as a private set of `(source_tenant, slug)`. For that check only, the store is
  asked for `query_slug` entries without the tenant filter.

### Module 5: QuerySource gate
- **Path**: `packages/ai-parrot-tools/src/parrot_tools/querysource/catalog.py`, `.../querysource/toolkit.py`,
  `.../querysource/config.py`, `packages/ai-parrot/src/parrot/mcp/_toolkit_templates/querysource.yaml`
- **Responsibility**: every slug read goes through the caller's view.
- **Depends on**: Modules 1, 2, 4.
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot-tools/src/parrot_tools/querysource/toolkit.py  (modifies)
  class QuerysourceToolkit(AbstractToolkit):  # verified: toolkit.py:76
      def __init__(self, programs: list[str] | None = None, allow_write: bool = False,
                   allow_raw_sql: bool = False, allow_external_sources: bool = True,
                   include_sql: bool = True, max_rows: int = 200,
                   forced_conditions: dict[str, Any] | None = None, dsn: str | None = None,
                   multiquery_timeout: float = 600.0,
                   data_catalog: Any = None, allow_uncataloged: bool = False,   # NEW
                   **kwargs: Any) -> None:
          """``data_catalog``: a ``DataCatalog``, a grant (model or dict), ``TRUSTED_INTERNAL`` or
          ``None``. ``None`` denies every data call. ``allow_uncataloged=True`` requires
          ``programs`` (raises ``ValueError`` otherwise)."""

      async def _pre_execute(self, tool_name: str, /, **kwargs: Any) -> None:  # verified: toolkit.py:860
          """Existing write block, plus ``bind_caller(kwargs.get("_permission_context"))``."""

  # packages/ai-parrot-tools/src/parrot_tools/querysource/catalog.py  (modifies)
  class SlugCatalog:  # verified: catalog.py:153
      def __init__(self, dsn: str, guard: TenantGuard, *, data_catalog: Any = None,
                   allow_uncataloged: bool = False) -> None: ...

      async def get_allowed(self, slug: str, *, tenant: str | None = None) -> SlugRecord:  # verified: catalog.py:202
          """``get()``, ``guard.assert_allowed()``, then the view rule:
          - trusted: allowed.
          - no catalog: ``CatalogAccessDenied``.
          - the view has an entry for ``(slug, source_tenant=tenant)``: allowed, provided the
            slug's own tenant agrees — for an entry with a fixed tenant,
            ``record.program_slug == entry.tenant``; a mismatch is denied and logged at WARNING
            (the entry is misfiled).
          - no entry, slug not catalogued at all, ``allow_uncataloged``: allowed only when
            ``record.program_slug`` is in ``programs`` AND, for a caller with a session, in the
            caller's effective tenants; logged at WARNING with slug and program (never data).
          - otherwise ``CatalogAccessDenied``.
          A non-``None`` ``tenant`` must be in the caller's effective tenants.
          The tenant of a slug is its ``program_slug`` attribute (verified: catalog.py:65; equal
          to the store schema for tenant stores, catalog.py:55). The tenant prefix some slug
          names carry is a naming convention and is never read for authorization."""

      async def list(self, *, search: str | None, program: str | None, limit: int,
                     tenant: str | None = None) -> list[SlugRecord]:  # verified: catalog.py:208
          """Existing listing, filtered by the same rule per record."""

      def forced_tenant_conditions(self, slug: str, *, tenant: str | None) -> dict[str, Any]:
          """``{tenant_key: [effective tenants]}`` for a global-template entry, else ``{}``. The
          toolkit merges it over ``forced_conditions`` (toolkit.py:287, :629) — the catalog wins."""
  ```
  Under a catalog that is not `TRUSTED_INTERNAL`, pipeline validation refuses raw SQL nodes, external sources
  and files regardless of `allow_raw_sql` / `allow_external_sources` (existing checks at `toolkit.py:724-744`).
  `QuerysourceToolkitConfig` gains `data_catalog: CatalogGrant | None = None` and
  `allow_uncataloged: bool = False`. The template sets `allow_write: false`, `allow_raw_sql: false`, and shows
  `programs` and `allow_uncataloged` as commented migration options.

### Module 6: SQL toolkit gate
- **Path**: `packages/ai-parrot/src/parrot/bots/database/toolkits/base.py`, `sql.py`, `postgres.py`,
  `influx.py`, `elastic.py`, `documentdb.py`
- **Responsibility**: no SQL runs against a table outside the caller's view.
- **Depends on**: Modules 1, 2, 4.
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot/src/parrot/bots/database/toolkits/base.py  (modifies)
  class DatabaseToolkit(AbstractToolkit, ABC):  # verified: base.py:82
      def __init__(self, dsn: str, ..., data_catalog: Any = None,
                   catalog_connection: str | None = None, **kwargs: Any) -> None:  # verified: base.py:108
          """``catalog_connection`` is the ``connection_env`` NAME this toolkit's DSN corresponds
          to; ``table`` entries match only when their ``connection_env`` equals it (both ``None``
          = the default DSN)."""

      async def _pre_execute(self, tool_name: str, /, **kwargs: Any) -> None:
          """``bind_caller(kwargs.get("_permission_context"))``."""

      async def _catalog_view(self) -> "CatalogView | None":
          """``None`` when trusted; the caller's view otherwise. Raises ``CatalogAccessDenied``
          when ``data_catalog`` is ``None``. Subclasses call it at every data entry point."""

  # sql.py  (modifies)
  class SQLToolkit(DatabaseToolkit):  # verified: sql.py:46
      async def _gate_sql(self, sql: str) -> str:
          """``view.authorize_sql`` with this toolkit's dialect and ``catalog_connection``; returns
          ``sql`` unchanged when trusted. Called first in ``execute_query`` (sql.py:297),
          ``explain_query`` (sql.py:384) and ``validate_query`` (sql.py:520); a denial is returned
          in each method's existing error shape, never raised to the model as a traceback."""
      # search_schema (sql.py:97), describe_table (sql.py:172) and generate_query (sql.py:205):
      # tables outside view.tables(...) are dropped AFTER the cache/DB lookup and never reach
      # the model. Cache keys stay caller-independent.

  # postgres.py  (modifies)
  class PostgresToolkit(SQLToolkit):  # verified: postgres.py:28
      def _resolve_table(self, table: str) -> tuple[str, str, TableMetadata]: ...  # verified: postgres.py:343
      # CRUD tools (insert_row/upsert_row/update_row/delete_row/select_rows) resolve their table
      # through an async wrapper that checks the view first; the sync whitelist on self.tables stays.
      async def execute_sql(self, sql: str, ...) -> Any: ...  # verified: postgres.py:895 — calls _gate_sql first
  ```
  `InfluxDBToolkit.execute_query` (`influx.py:66`), `ElasticToolkit.execute_query` (`elastic.py:45`) and
  `DocumentDBToolkit.execute_query` (`documentdb.py:46`), and their `search_schema`, call `_catalog_view()` and
  raise `CatalogAccessDenied` unless trusted.

### Module 7: DatabaseQueryToolkit gate
- **Path**: `packages/ai-parrot/src/parrot/tools/databasequery/toolkit.py`
- **Responsibility**: the third free-SQL surface obeys the catalog.
- **Depends on**: Modules 1, 2, 4.
- **Interface Skeleton**:
  ```python
  class DatabaseQueryToolkit(AbstractToolkit):  # verified: toolkit.py:115
      def __init__(self, **kwargs: Any) -> None:  # verified: toolkit.py:154 — pops ``data_catalog``
          ...
      async def _pre_execute(self, tool_name: str, /, **kwargs: Any) -> None:
          """``bind_caller(kwargs.get("_permission_context"))``."""
      async def _gate(self, driver: str, query: str | None,
                      credentials: dict[str, Any] | None) -> tuple[str | None, dict[str, Any] | None]:
          """Returns ``(query, credentials)`` to use. Trusted: unchanged. Otherwise: raises
          ``CatalogAccessDenied`` when ``credentials`` is given, when the driver's query language
          is not SQL, or when the matched tables use more than one ``connection_env``; rewrites
          the query with ``view.authorize_sql``; returns credentials built from the single
          ``connection_env`` (``{"dsn": os.environ[...]}``), or ``None`` for the default."""
  ```
  Called first in `execute_database_query` (`toolkit.py:355`), `fetch_database_row` (`:397`), `validate_query`
  (`:265`) and `get_table_metadata` (`:298`). `get_database_metadata` (`:234`) returns only tables of the view.
  `test_connection` (`:325`) is denied unless trusted.

### Module 8: DatasetManager adapter
- **Path**: `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py`, `.../dataset_manager/config.py`,
  `packages/ai-parrot-server/src/parrot/handlers/user_objects.py`
- **Responsibility**: fill a DatasetManager from the caller's view.
- **Depends on**: Modules 1, 2, 4.
- **Interface Skeleton**:
  ```python
  class DatasetManager(AbstractToolkit):
      def __init__(self, ..., contexts: Optional[Dict[str, List[Any]]] = None,
                   data_catalog: Any = None, **kwargs) -> None:  # verified: tool.py:764
          ...
      async def load_catalog(self, caller: "CallerScope | None" = None) -> list[str]:
          """Resolve the view for ``caller`` (default: ``current_caller()``) and register its
          ``datasources()`` through ``replay_datasources`` (verified: tool.py:2444). Returns the
          registered names. With no catalog returns ``[]``. An anonymous caller gets public
          entries only. Never registers on a shared instance for a specific user: callers use it
          on the per-session manager (FEAT-949)."""
  ```
  With a catalog attached, the datasource registration tools stay hidden from the model even when
  `expose_admin_tools=True` (verified: `tool.py:773`): the constructor raises `ValueError` for that
  combination. `load_catalog` and the session handler are the only two callers of `view.datasources()`, so
  both paths resolve connections and tenants the same way.
  `DatasetManagerConfig` gains `data_catalog: CatalogGrant | None = None` (verified: `config.py:134`).
  `UserObjectsHandler`, when the agent's DatasetManager configuration has `data_catalog`, builds
  `CallerScope.from_request_scope(...)`, resolves the view and passes `view.datasources()` to the existing
  `_register_context_datasources` (verified: `user_objects.py:556`) for the session catalog.

### Module 9: REST handler and migration
- **Path**: `packages/ai-parrot-server/src/parrot/handlers/datacatalog.py`,
  `packages/ai-parrot-server/src/parrot/server/migrations/providers.py`,
  `packages/ai-parrot-server/src/parrot/server/migrations/sql/data_catalog/001_baseline.sql`,
  `.../sql/data_catalog/001_baseline.check.sql`, `packages/ai-parrot-server/pyproject.toml`,
  `packages/ai-parrot-server/src/parrot/manager/manager.py`
- **Responsibility**: administration surface.
- **Depends on**: Modules 1–4, FEAT-989.
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot-server/src/parrot/handlers/datacatalog.py  (new)
  class DataCatalogHandler(BaseView):
      """CRUD + refresh for ``navigator.data_catalog`` (shape: handlers/metric_definitions.py:29).

      Store: ``app["data_catalog_store"]`` or a lazily created ``PgCatalogStore()``.
      Gates (in order): 401 without a user; writes need ``scope.may_administer`` or
      ``scope.is_superuser`` (403); body ``tenant`` must be in ``scope.tenants`` unless superuser
      (403); ``tenant: null`` needs a superuser (403); model validation errors are 422; a
      ``CatalogVersionConflict`` is 409. ``tenant`` is always read from the validated body and
      checked against the scope — never trusted. Reads go through ``DataCatalog.resolve`` with
      ``CallerScope.from_request_scope``; an entry outside the view is 404, not 403.
      Every write, delete and refresh is logged at INFO with user id, entry id, tenant and
      name — never the payload. A refresh that fails leaves ``metadata``, ``refreshed_at`` and
      ``version`` untouched and answers 422.
      """
      async def get(self) -> web.Response: ...
      async def post(self) -> web.Response: ...
      async def put(self) -> web.Response: ...
      async def delete(self) -> web.Response: ...

  # providers.py  (modifies)
  def data_catalog_set() -> MigrationSet:
      """Own navigator.data_catalog only."""
  ```
  Routes: `/api/v1/datacatalog`, `/api/v1/datacatalog/{entry_id}`, `/api/v1/datacatalog/{entry_id}/refresh`.
  Entry point `data_catalog = "parrot.server.migrations.providers:data_catalog_set"` beside line 121 of the
  server `pyproject.toml`.

### Module 10: Metadata refresh
- **Path**: `packages/ai-parrot/src/parrot/datacatalog/refresh.py`
- **Responsibility**: fill an entry's metadata snapshot from what its kind already offers.
- **Depends on**: Modules 1, 4.
- **Interface Skeleton**:
  ```python
  async def refresh_metadata(entry: CatalogEntry, *, tenant: str | None = None) -> dict[str, Any]:
      """Return ``{"columns": {name: type}, "kind": ..., "source": ...}`` for ``entry``.

      Builds the entry's datasource in a private ``DatasetManager`` through
      ``replay_datasources`` and reads the source's ``prefetch_schema()`` (verified:
      dataset_manager/sources/base.py:54). ``tenant`` is required for a global template. Raises
      ``ValueError`` when the source cannot be built (unset ``connection_env``, unknown kind) —
      including when ``replay_datasources`` returns no name, because it skips failures instead
      of raising; the handler maps it to 422. Never returns rows of data, a DSN or credentials.
      """
  ```

### Module 11: Trusted consumers and MetricsToolkit
- **Path**: `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_adapters.py`,
  `packages/ai-parrot/src/parrot/knowledge/wiki/schema/producers/live.py`,
  `packages/ai-parrot-tools/src/parrot_tools/navigator/toolkit.py`,
  `packages/ai-parrot-semantic/src/parrot/semantic/toolkit.py`,
  `packages/ai-parrot-semantic/src/parrot/semantic/accounting/toolkit.py`,
  `packages/ai-parrot-tools/src/parrot_tools/metrics/toolkit.py`
- **Responsibility**: infrastructure keeps working; the metrics path carries the caller.
- **Depends on**: Modules 5–7.
- **Interface Skeleton**: no new symbol. `PgGraphAdapter`, `toolkit_for`, `NavigatorToolkit` and the two
  semantic `Executor` constructions pass `data_catalog=TRUSTED_INTERNAL`. `MetricsToolkit._pre_execute` calls
  `bind_caller(...)`; `_get_querysource` passes `data_catalog` from `querysource_kwargs` unchanged, so the
  internal toolkit is gated by the same view.

### Module 12: Existing tests and examples
- **Path**: every file under `packages/*/tests` and `examples/` that constructs a gated toolkit.
- **Responsibility**: keep suites green under the hard cut. Tests of toolkit internals pass
  `data_catalog=TRUSTED_INTERNAL`; tests of access behaviour use an `InMemoryCatalogStore`.
- **Depends on**: Modules 5–8.

### Module 13: Documentation and sample policy
- **Path**: `wiki/tools/data-catalog.md` and the pages in §10; `policies/datasets/catalog-clearance.yaml`.
- **Responsibility**: the operator guide, the three reversed rules, and the four clearance policies.
- **Depends on**: all modules.

---

## 4. Test Specification

### Unit Tests

| Test | Module | Description |
|---|---|---|
| `test_entry_rejects_secrets_and_bad_names` | M1 | `dsn`/`credentials` in the payload, dotted names, lower-case env names raise |
| `test_entry_tenant_key_rules` | M1 | `tenant_key` with a fixed tenant or a `sql` payload raises |
| `test_grant_matches` | M1 | every field combination; empty grant matches all |
| `test_caller_from_permission_context` | M2 | programs → tenants; `tenant_id == user_id` gives no tenant; `None` is anonymous |
| `test_effective_tenants_active_only_narrows` | M2 | active tenant in the set → one; outside the set → empty |
| `test_current_caller_fallbacks` | M2 | bound caller, `_pctx_var`, anonymous with configured tenants |
| `test_pbac_clearance_levels_and_fail_closed` | M2 | highest allowed level; evaluator error, no evaluator and anonymous give PUBLIC |
| `test_store_contract` (in-memory and Pg) | M3 | CRUD, duplicate `(tenant, name)`, version conflict, grant filtering, `tenants=None` |
| `test_view_grant_tenant_clearance_intersection` | M4 | the three-way intersection, inactive entries dropped |
| `test_view_tenant_shadows_global` | M4 | per-tenant shadowing with two tenants |
| `test_view_exposed_names` | M4 | single tenant → `name`; two tenants → `<tenant>.<name>`; agnostic → `name` once |
| `test_view_active_tenant_from_grant` | M4 | grant tenant narrows; grant tenant outside the caller's set → empty view |
| `test_authorize_sql` | M4 | allowed table passes; unknown table, unparseable SQL, other connection, CTE alias handling; tenant predicate injected for a template |
| `test_datasources_resolve_env_and_filter` | M4 | `dsn` from env, unset env skipped, `permanent_filter` carries the tenant |
| `test_catalog_cache_is_not_per_caller` | M4 | two callers with different clearance share cached rows and get different views |
| `test_slug_gate_matrix` | M5 | trusted / no catalog / visible / catalogued-not-visible / uncatalogued with and without the flag |
| `test_slug_list_filtered` | M5 | listing shows only view slugs |
| `test_slug_tenant_is_program_slug` | M5 | entry tenant ≠ `program_slug` denied; a slug named `epson_x` owned by another program is not granted to Epson; uncatalogued slug outside the caller's tenants denied even with the flag |
| `test_clearance_without_resolver` | M2, M4 | no resolver: authenticated → `internal`, anonymous → `public`; failing resolver → `public` |
| `test_allow_uncataloged_requires_programs` | M5 | constructor raises |
| `test_model_tenant_argument_checked` | M5 | a `tenant` outside the caller's set is denied |
| `test_pipeline_raw_nodes_refused_under_catalog` | M5 | raw SQL, external sources, files |
| `test_metrics_toolkit_internal_querysource_is_gated` | M5, M11 | the direct-call path is denied for a slug outside the view |
| `test_execute_query_table_gate` | M6 | allowed, denied, denial returned as `QueryExecutionResponse(success=False)` |
| `test_explain_validate_execute_sql_gated` | M6 | the three other SQL entry points |
| `test_search_schema_filtered_after_cache` | M6 | a cached table outside the view is not returned to a second caller |
| `test_crud_tools_respect_view` | M6 | `select_rows` / `insert_row` on a table outside the view |
| `test_non_sql_toolkits_denied` | M6 | Influx, Elastic, DocumentDB |
| `test_no_catalog_denies_trusted_passes` | M5, M6, M7 | `None` denies; `TRUSTED_INTERNAL` passes; config models reject the sentinel |
| `test_dbquery_gate` | M7 | model credentials refused; tables outside the view; two connections; metadata filtered |
| `test_load_catalog_registers_view` | M8 | names registered; anonymous gets public only; no catalog → `[]` |
| `test_refresh_metadata` | M10 | columns returned; unset env and a skipped replay raise `ValueError`; no secret in the snapshot |
| `test_direct_call_equals_tool_call` | M5, M6, M7 | for each gated toolkit, a direct method call and a `ToolkitTool` call give the same decision, with and without a bound caller |
| `test_cross_path_matrix` | M4–M8 | anonymous, single tenant, two tenants, active tenant, clearance below the entry: each case asserts both discovery (listing, schema search) and execution are denied or allowed together |

### Integration Tests

| Test | Description |
|---|---|
| `test_datacatalog_handler_crud` | 401 / 403 / 422 / 409 / 404 gates; tenant outside `scope.tenants`; global needs superuser; no DSN in responses |
| `test_datacatalog_handler_read_uses_view` | a confidential entry is 404 for a caller without clearance |
| `test_datacatalog_refresh_endpoint` | metadata and `refreshed_at` persisted |
| `test_session_catalog_from_data_catalog` | a session's DatasetManager holds exactly the view's datasets |
| `test_migration_set_baseline` | `data_catalog_set` passes the existing migration packaging and baseline suites |
| `test_finance_agent_two_tenants` | grant `{categories: [finance]}`: an Epson caller reaches Epson finance only; a two-tenant caller sees both, prefixed |

### Validation Contract

tests:
- packages/ai-parrot/tests/datacatalog/test_models.py
- packages/ai-parrot/tests/datacatalog/test_caller.py
- packages/ai-parrot/tests/datacatalog/test_store.py
- packages/ai-parrot/tests/datacatalog/test_catalog.py
- packages/ai-parrot/tests/datacatalog/test_refresh.py
- packages/ai-parrot/tests/datacatalog/test_sql_toolkit_gate.py
- packages/ai-parrot/tests/datacatalog/test_dbquery_gate.py
- packages/ai-parrot/tests/datacatalog/test_dataset_manager_catalog.py
- packages/ai-parrot-tools/tests/querysource/test_data_catalog_gate.py
- packages/ai-parrot-server/tests/handlers/test_datacatalog_handler.py
- packages/ai-parrot-tools/tests/querysource/test_catalog.py
- packages/ai-parrot-tools/tests/querysource/test_catalog_tenant.py
- packages/ai-parrot-tools/tests/querysource/test_execute_slug.py
- packages/ai-parrot-tools/tests/querysource/test_multiquery_tools.py
- packages/ai-parrot/tests/bots/database/test_sql_toolkit_methods.py
- packages/ai-parrot/tests/bots/database/test_database_agent.py
- packages/ai-parrot/tests/tools/dataset_manager/test_replay_datasources.py
- packages/ai-parrot-semantic/tests/accounting/test_runtime.py
- packages/ai-parrot-server/tests/integration/test_linked_surfaces_e2e.py
- packages/ai-parrot-tools/tests/querysource/test_build_linked_dashboard_tool.py
- packages/ai-parrot-tools/tests/querysource/test_build_linked_python_transform.py
- packages/ai-parrot-tools/tests/querysource/test_build_linked_surface_tool.py
- packages/ai-parrot-tools/tests/querysource/test_components_validate.py
- packages/ai-parrot-tools/tests/querysource/test_dashboard_widget_model.py
- packages/ai-parrot-tools/tests/querysource/test_materialize_widget_roundtrip.py
- packages/ai-parrot-tools/tests/querysource/test_querysource_config.py
- packages/ai-parrot-tools/tests/querysource/test_registry_and_integration.py
- packages/ai-parrot-tools/tests/querysource/test_toolkit_core.py
- packages/ai-parrot-tools/tests/querysource/test_toolkit_tenant.py
- packages/ai-parrot/tests/integration/bots/database/test_feat_172_no_regression.py
- packages/ai-parrot/tests/tools/databasequery/test_integration.py
- packages/ai-parrot/tests/tools/databasequery/test_toolkit.py
- packages/ai-parrot/tests/tools/databasequery/test_toolkit_abstracttoolkit_contract.py
- packages/ai-parrot/tests/tools/databasequery/test_toolkit_ddl_guard.py
- packages/ai-parrot/tests/unit/bots/database/test_compute_active_tools.py
markers: none

### Test Data / Fixtures

```python
@pytest.fixture
def catalog_store() -> InMemoryCatalogStore:
    """Global template `sales` (tenant_key=program_slug), `epson.sales` shadow, `hisense` finance table
    (confidential), a public agnostic `regions` table."""

@pytest.fixture
def epson_caller() -> CallerScope: ...
@pytest.fixture
def analyst_caller() -> CallerScope:  # tenants {epson, hisense}
```

---

## 5. Acceptance Criteria

- [ ] AC 1. A `CatalogEntry` with `dsn` or `credentials` in its payload is rejected.
- [ ] AC 2. `Confidentiality` orders `public < internal < confidential < restricted`.
- [ ] AC 3. `TRUSTED_INTERNAL` cannot be produced by `QuerysourceToolkitConfig`, `DatasetManagerConfig`, a
      YAML toolkit file or a JSON body.
- [ ] AC 4. A missing permission context yields the anonymous caller, never an error and never full access.
- [ ] AC 5. An active tenant outside the caller's tenants yields an empty view.
- [ ] AC 6. Clearance is PUBLIC whenever a configured PBAC resolver cannot answer, and for every anonymous
      caller. With no resolver configured, an authenticated caller gets the fixed level (default `internal`).
- [ ] AC 7. Clearance uses `datasource:catalog:<level>`, not the `dataset` resource type.
- [ ] AC 8. `(tenant, name)` is unique, and a global name is unique among global entries.
- [ ] AC 9. The Pg store binds every value as a parameter.
- [ ] AC 10. The view is exactly `grant ∩ effective tenants ∩ clearance ∩ is_active`.
- [ ] AC 11. A tenant entry shadows the global entry of the same name for that tenant only.
- [ ] AC 12. Two effective tenants expose tenant-bound entries as `<tenant>.<name>`.
- [ ] AC 13. `DataCatalog` and every gated toolkit hold no per-caller state between calls.
- [ ] AC 14. A global template never returns another tenant's rows: the tenant condition or predicate is
      forced by the gate.
- [ ] AC 15. `CatalogView.datasources()` reads the DSN from the environment at call time; no DSN is stored
      or logged.
- [ ] AC 16. `QuerysourceToolkit` with `data_catalog=None` denies every slug read.
- [ ] AC 17. A slug outside the caller's view is denied in `execute_slug`, `describe_slug`, pipelines and
      listing.
- [ ] AC 18. `allow_uncataloged` is off by default, requires `programs`, logs every use, and never admits a
      slug that is catalogued but not visible.
- [ ] AC 19. A `tenant` argument written by the model is checked against the caller's tenants.
- [ ] AC 19b. A slug's tenant is its `program_slug`; an entry whose fixed tenant differs from it is denied,
      and the slug-name prefix is never used to authorize.
- [ ] AC 20. Under a catalog, raw SQL nodes, external sources and files in pipelines are refused.
- [ ] AC 21. `MetricsToolkit`'s internal QuerySource path is gated.
- [ ] AC 22. The mcp-local template ships with `allow_write: false` and `allow_raw_sql: false`.
- [ ] AC 23. `execute_query`, `explain_query`, `validate_query` and `PostgresToolkit.execute_sql` refuse SQL
      that references a table outside the view.
- [ ] AC 24. SQL that does not parse is refused under a catalog.
- [ ] AC 25. `search_schema` and `describe_table` return nothing outside the view, including from the shared
      metadata cache.
- [ ] AC 26. The Postgres CRUD tools refuse a table outside the view.
- [ ] AC 27. InfluxDB, Elastic and DocumentDB toolkits deny unless trusted.
- [ ] AC 28. `table` entries match only the toolkit whose `catalog_connection` equals their `connection_env`.
- [ ] AC 29. `DatabaseAgent`'s system prompt names no table outside the caller's view (§8 Q1).
- [ ] AC 30. `DatabaseQueryToolkit` refuses model-supplied credentials under a catalog.
- [ ] AC 31. `DatabaseQueryToolkit` refuses tables outside the view and non-SQL drivers.
- [ ] AC 32. `get_database_metadata` lists only tables of the view.
- [ ] AC 33. `DatasetManager.load_catalog()` registers exactly the view's datasets.
- [ ] AC 34. A session catalog built from `data_catalog` needs no datasource in the agent configuration.
- [ ] AC 35. `replay_datasources` is not modified.
- [ ] AC 36–41. The REST gates of §2 hold: 401, 403 (not administrator; tenant outside the scope; global
      without superuser), 422, 409, 404 outside the view, 204 on delete.
- [ ] AC 42. The migration set passes the existing packaging and baseline suites.
- [ ] AC 43. `POST …/refresh` stores `metadata` and `refreshed_at` and returns no data rows.
- [ ] AC 44. `PgGraphAdapter`, schema `toolkit_for`, `NavigatorToolkit` and the semantic executors keep
      working, through `TRUSTED_INTERNAL`.
- [ ] AC 45. No other construction site in `packages/*/src` passes `TRUSTED_INTERNAL`.
- [ ] AC 46. `parrot mcp-local querysource` with no login serves `public` entries, and uncatalogued slugs of
      its `programs` only with the flag.
- [ ] AC 47. Every existing test and example that builds a gated toolkit passes.
- [ ] AC 48. The wiki pages of §10 exist and record the three reversed rules (`parrot sdd techwiki check`).
- [ ] AC 49. No public symbol, file or dependency beyond §3 Interface Skeletons, §6 Edit Sites and §7
      External Dependencies.
- [ ] AC 50. The Validation Contract passes.

---

## 6. Codebase Contract

### Verified Imports

```python
from parrot.tools.dataset_manager.config import DatasourceSpec, DatasetManagerConfig  # config.py:118, :134
from parrot.tools.dataset_manager.sources.resolver import physical_tables, resolve_physical_resources, ReadOnlyViolation  # resolver.py:69, :120, :39
from parrot.tools.dataset_manager.sources.rls import inject_rls_sql  # rls.py:72
from parrot.tools.dataset_manager.sources.dialects import driver_to_dialect  # used at databasequery/tool.py:598
from parrot.auth.context import _pctx_var  # context.py:33
from parrot.auth.permission import PermissionContext, UserSession, to_eval_context  # permission.py:88, :22, :240
from parrot.conf import default_dsn  # conf.py:72 (None when DB settings are absent, conf.py:76)
from navigator_auth.abac.policies.resources import ResourceType  # members include DATASOURCE, DATASET, SLUG
from navigator_auth.abac.policies.environment import Environment  # used at auth/dataset_guard.py:319
from parrot.handlers.scope import RequestScope, get_scope_resolver  # handlers/scope.py:40, :145
from parrot.migrations.models import MigrationSet  # server/migrations/providers.py:3
```

### Existing Class Signatures

```python
# packages/ai-parrot/src/parrot/tools/toolkit.py
class ToolkitTool(AbstractTool):                       # line 39
    async def _execute(self, **kwargs) -> Any:         # line 144 — always passes _permission_context (even None) to _pre_execute, line 185
class AbstractToolkit(...):                            # line 232
    async def _pre_execute(self, tool_name: str, /, **kwargs) -> None:  # line 513

# packages/ai-parrot/src/parrot/auth/permission.py
class UserSession:                                     # line 22: user_id, tenant_id, roles, metadata
class PermissionContext:                               # line 88: session, request_id, channel, trace_context, extra, channel_user_id
def build_principal_context(principal, *, channel, tenant_id=None, roles=None)  # line 176; tenant_id defaults to principal (line 212)

# packages/ai-parrot/src/parrot/auth/dataset_guard.py
#   self._evaluator.check_access(ctx=eval_ctx, resource_type=ResourceType.DATASET,
#       resource_name=f"dataset:{dataset_name}", action="dataset:read", env=env)   # line 327; result.allowed
# PolicyEvaluator.check_access(ctx, resource_type, resource_name, action, env=None, owner_reports_to=None, org_id=1, client_id=1)

# packages/ai-parrot/src/parrot/tools/dataset_manager/config.py
class _DatasourceBase(BaseModel):                      # line 17: name, description, metadata, is_active (extra="forbid")
class QuerySlugDatasource(_DatasourceBase):            # line 25: kind="query_slug", slug, permanent_filter
class SqlDatasource(_DatasourceBase):                  # line 31: kind="sql", sql, driver, dsn, credentials
class TableDatasource(_DatasourceBase):                # line 39: kind="table", table, driver, dsn, credentials, strict_schema, permanent_filter, allowed_columns
class DatasetManagerConfig(BaseModel):                 # line 134 (extra="forbid")

# packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py
class DatasetManager:
    def __init__(self, df_prefix="df", generate_guide=True, include_summary_stats=False, auto_detect_types=True,
                 policy_guard=None, dataplane_guard=None, usage_rules=None, expose_admin_tools=False,
                 contexts=None, **kwargs)              # line 764
    async def replay_datasources(self, datasources: Sequence[Any]) -> list[str]:  # line 2444
    async def _pre_execute(self, tool_name: str, /, **kwargs) -> None:            # line 3144 (sets _pctx_var, line 3170)

# packages/ai-parrot/src/parrot/tools/dataset_manager/sources/resolver.py
def physical_tables(sql: str, dialect: str) -> set[str]:   # line 69; raises ReadOnlyViolation for a non-SELECT root
# sources/rls.py
def inject_rls_sql(sql: str, dialect: str, predicates: "list[RlsPredicate]") -> tuple[str, dict[str, list[str]]]:  # line 72

# packages/ai-parrot-tools/src/parrot_tools/querysource/catalog.py
class TenantGuard:                                     # line 119: programs, restricted, assert_allowed(record), resolve_write_program
class SlugCatalog:                                     # line 153
    def __init__(self, dsn: str, guard: TenantGuard) -> None:                                   # line 156
    async def get(self, slug: str, *, tenant: str | None = None) -> SlugRecord:                 # line 171
    async def get_allowed(self, slug: str, *, tenant: str | None = None) -> SlugRecord:         # line 202
    async def list(self, *, search, program, limit, tenant=None) -> list[SlugRecord]:           # line 208
# querysource/toolkit.py
class QuerysourceToolkit(AbstractToolkit):             # line 76; __init__ line 89; SlugCatalog built at line 132
    # get_allowed call sites: lines 229, 273, 720, 797, 816; list call site: line 176
    async def _pre_execute(self, tool_name: str, /, **kwargs: Any) -> None:                     # line 860
# querysource/config.py
class QuerysourceToolkitConfig(BaseModel):             # line 10 (extra="forbid")

# packages/ai-parrot/src/parrot/bots/database/toolkits/base.py
class DatabaseToolkit(AbstractToolkit, ABC):           # line 82; __init__ line 108; self.tables line 137
# sql.py
class SQLToolkit(DatabaseToolkit):                     # line 46; __init__ line 66
    async def search_schema(self, search_term, schema_name=None, limit=10) -> List[TableMetadata]:   # line 97
    async def describe_table(self, schema, table) -> Optional[TableMetadata]:                         # line 172
    async def execute_query(self, query, limit=1000, timeout=30) -> Union[QueryExecutionResponse, RetryContext]:  # line 297
    async def explain_query(self, query: str) -> str:                                                 # line 384
    async def validate_query(self, sql: str) -> Dict[str, Any]:                                       # line 520
    def _check_query_safety(self, sql: str) -> Optional[str]:                                         # line 578
# postgres.py
class PostgresToolkit(SQLToolkit):                     # line 28
    def _resolve_table(self, table: str) -> tuple[str, str, TableMetadata]:                           # line 343
    async def execute_sql(self, sql, params=(), conn=None, returning=True, single_row=False) -> Any:  # line 895
# bigquery.py:19 BigQueryToolkit(SQLToolkit) · influx.py:15 · elastic.py:15 · documentdb.py:15 (DatabaseToolkit)

# packages/ai-parrot/src/parrot/tools/databasequery/toolkit.py
class DatabaseQueryToolkit(AbstractToolkit):           # line 115; __init__(**kwargs) line 154
    # get_database_metadata :234 · validate_query :265 · get_table_metadata :298 · test_connection :325
    # execute_database_query(driver, query, credentials=None, params=None, max_rows=10000) :355 · fetch_database_row :397

# packages/ai-parrot-server/src/parrot/handlers/metric_definitions.py
class MetricDefinitionsHandler(BaseView):              # line 29; store :39; _scope :47; _error :51; _write_gate :55
# handlers/models/metric_definitions.py
class PgMetricDefinitionStore:                         # line 143; _get_db :156; ensure_schema :165
# handlers/user_objects.py
    async def _register_context_datasources(self, dataset_manager, profile, context, failed=None) -> List[str]:  # line 556
```

### Integration Points

| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| `bind_caller` | `AbstractToolkit._pre_execute` overrides | call | `tools/toolkit.py:185` passes the context |
| `current_caller` | `_pctx_var` | `ContextVar.get` | `auth/context.py:33` |
| `PbacClearanceResolver` | `PolicyEvaluator.check_access` | call | `auth/dataset_guard.py:327` |
| `CatalogView.authorize_sql` | `physical_tables`, `inject_rls_sql` | call | `resolver.py:69`, `rls.py:72` |
| `SlugCatalog` gate | `QuerysourceToolkit._open` | constructor arguments | `querysource/toolkit.py:132` |
| `SQLToolkit._gate_sql` | `execute_query` | first statement | `sql.py:297` |
| `DatasetManager.load_catalog` | `replay_datasources` | call | `tool.py:2444` |
| `DataCatalogHandler` | router | `router.add_view` | `manager/manager.py:2783` |
| `data_catalog_set` | migration entry points | `pyproject.toml` entry | `ai-parrot-server/pyproject.toml:121` |

### Does NOT Exist (Anti-Hallucination)

- ~~`parrot.datacatalog`~~ and every symbol in it (`CatalogEntry`, `CatalogGrant`, `CallerScope`,
  `DataCatalog`, `CatalogView`, `CatalogStore`, `PgCatalogStore`, `TRUSTED_INTERNAL`, `bind_caller`) — new.
- ~~`parrot.catalog`~~ — not a package. `parrot.semantic.catalog` is the semantic layer's own catalog and is
  unrelated; do not import it.
- ~~`navigator.data_catalog`~~ table, ~~`DataCatalogHandler`~~, ~~`data_catalog_set`~~ — new.
- ~~a shared named-connection registry~~ — `handlers/connections.py` (per-user OAuth) and
  `handlers/credentials.py` (per-user vault) are not one.
- ~~`ResourceType.CATALOG`~~ — not a navigator-auth resource type; use `ResourceType.DATASOURCE`.
- ~~`DatabaseToolkit.data_catalog`~~, ~~`QuerysourceToolkit.data_catalog`~~, ~~`DatasetManager.load_catalog`~~
  — new in this feature.
- ~~a table gate in `SQLToolkit`~~ — `allowed_schemas` and `tables` do not restrict `execute_query`.
- `RequestScope.tenants` and `scope_grants_read` exist only after FEAT-989 merges.
- The action name `datasource:read` and the resource key format `datasource:catalog:<level>` follow the
  `dataset:read` / `dataset:<name>` convention (`auth/dataset_guard.py:327`) but are
  `(unverified — check before use)` against a loaded policy; the task that writes
  `policies/datasets/catalog-clearance.yaml` proves them with a test.
- The accessor used to read a replayed source's schema in `refresh_metadata` is
  `(unverified — check before use)`; only `DataSource.prefetch_schema` (`sources/base.py:54`) is verified.

### Edit Sites (Blueprint Anchors)

Verified against: `dc8a4dca6a` (origin/dev)

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/datacatalog/__init__.py` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/datacatalog/models.py` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/datacatalog/caller.py` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/datacatalog/store.py` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/datacatalog/pg.py` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/datacatalog/catalog.py` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/datacatalog/refresh.py` | CREATE | — | — | — |
| `packages/ai-parrot-tools/src/parrot_tools/querysource/toolkit.py` | MODIFY | `        multiquery_timeout: float = 600.0,` | `toolkit.py:99` | 1 |
| `packages/ai-parrot-tools/src/parrot_tools/querysource/toolkit.py` | MODIFY | `            self._catalog = SlugCatalog(self._dsn or _qs.default_dsn(), self.guard)` | `toolkit.py:132` | 1 |
| `packages/ai-parrot-tools/src/parrot_tools/querysource/toolkit.py` | MODIFY | `    async def _pre_execute(self, tool_name: str, /, **kwargs: Any) -> None:` | `toolkit.py:860` | 1 |
| `packages/ai-parrot-tools/src/parrot_tools/querysource/catalog.py` | MODIFY | `    def __init__(self, dsn: str, guard: TenantGuard) -> None:` | `catalog.py:156` | 1 |
| `packages/ai-parrot-tools/src/parrot_tools/querysource/catalog.py` | MODIFY | `    async def get_allowed(self, slug: str, *, tenant: str \| None = None) -> SlugRecord:` | `catalog.py:202` | 1 |
| `packages/ai-parrot-tools/src/parrot_tools/querysource/catalog.py` | MODIFY | `    async def list(` | `catalog.py:208` | 1 |
| `packages/ai-parrot-tools/src/parrot_tools/querysource/config.py` | MODIFY | `    multiquery_timeout: float = 600.0` | `config.py:22` | 1 |
| `packages/ai-parrot/src/parrot/mcp/_toolkit_templates/querysource.yaml` | MODIFY | `      allow_write: true       # exposes qs_save_multiquery (requires confirmation)` | `querysource.yaml:13` | 1 |
| `packages/ai-parrot/src/parrot/bots/database/toolkits/base.py` | MODIFY | `        self.tables = tables` | `base.py:137` | 1 |
| `packages/ai-parrot/src/parrot/bots/database/toolkits/sql.py` | MODIFY | `        safety_error = self._check_query_safety(query)` | `sql.py:327` | 1 |
| `packages/ai-parrot/src/parrot/bots/database/toolkits/sql.py` | MODIFY | `    async def generate_query(` | `sql.py:205` | 1 |
| `packages/ai-parrot/src/parrot/bots/database/toolkits/sql.py` | MODIFY | `    async def explain_query(self, query: str) -> str:` | `sql.py:384` | 1 |
| `packages/ai-parrot/src/parrot/bots/database/toolkits/sql.py` | MODIFY | `    async def validate_query(self, sql: str) -> Dict[str, Any]:` | `sql.py:520` | 1 |
| `packages/ai-parrot/src/parrot/bots/database/toolkits/sql.py` | MODIFY | `    async def search_schema(` | `sql.py:97` | 1 |
| `packages/ai-parrot/src/parrot/bots/database/toolkits/sql.py` | MODIFY | `    async def describe_table(` | `sql.py:172` | 1 |
| `packages/ai-parrot/src/parrot/bots/database/toolkits/postgres.py` | MODIFY | `    def _resolve_table(self, table: str) -> tuple[str, str, TableMetadata]:` | `postgres.py:343` | 1 |
| `packages/ai-parrot/src/parrot/bots/database/toolkits/postgres.py` | MODIFY | `    async def execute_sql(` | `postgres.py:895` | 1 |
| `packages/ai-parrot/src/parrot/bots/database/toolkits/influx.py` | MODIFY | `    async def execute_query(` | `influx.py:66` | 1 |
| `packages/ai-parrot/src/parrot/bots/database/toolkits/elastic.py` | MODIFY | `    async def execute_query(` | `elastic.py:45` | 1 |
| `packages/ai-parrot/src/parrot/bots/database/toolkits/documentdb.py` | MODIFY | `    async def execute_query(` | `documentdb.py:46` | 1 |
| `packages/ai-parrot/src/parrot/tools/databasequery/toolkit.py` | MODIFY | `        output_dir = kwargs.pop("output_dir", None)` | `toolkit.py:166` | 1 |
| `packages/ai-parrot/src/parrot/tools/databasequery/toolkit.py` | MODIFY | `    async def execute_database_query(` | `toolkit.py:355` | 1 |
| `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` | MODIFY | `        contexts: Optional[Dict[str, List[Any]]] = None,` | `tool.py:774` | 1 |
| `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` | MODIFY | `    async def replay_datasources(self, datasources: Sequence[Any]) -> list[str]:` | `tool.py:2444` | 1 |
| `packages/ai-parrot/src/parrot/tools/dataset_manager/config.py` | MODIFY | `    contexts: dict[str, list[DatasourceSpec]] = Field(default_factory=dict)` | `config.py:145` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/user_objects.py` | MODIFY | `    async def _register_context_datasources(` | `user_objects.py:556` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/datacatalog.py` | CREATE | — | — | — |
| `packages/ai-parrot-server/src/parrot/server/migrations/providers.py` | MODIFY | `def recipes_set() -> MigrationSet:` | `providers.py:36` | 1 |
| `packages/ai-parrot-server/src/parrot/server/migrations/sql/data_catalog/001_baseline.sql` | CREATE | — | — | — |
| `packages/ai-parrot-server/src/parrot/server/migrations/sql/data_catalog/001_baseline.check.sql` | CREATE | — | — | — |
| `packages/ai-parrot-server/pyproject.toml` | MODIFY | `metric_definitions = "parrot.server.migrations.providers:metric_definitions_set"` | `pyproject.toml:121` | 1 |
| `packages/ai-parrot-server/src/parrot/manager/manager.py` | MODIFY | `        router.add_view("/api/v1/metrics/{metric_id}", MetricDefinitionsHandler)` | `manager.py:2785` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_adapters.py` | MODIFY | `        self._toolkit = PostgresToolkit(` | `graph_adapters.py:275` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/wiki/schema/producers/live.py` | MODIFY | `def toolkit_for(cfg: SchemaSourceConfig, dsn: str) -> SQLToolkit:` | `live.py:18` | 1 |
| `packages/ai-parrot-tools/src/parrot_tools/navigator/toolkit.py` | MODIFY | `            tables=self._NAVIGATOR_TABLES,` | `toolkit.py:143` | 1 |
| `packages/ai-parrot-semantic/src/parrot/semantic/toolkit.py` | MODIFY | `        self._executor = Executor(database_toolkit or DatabaseQueryToolkit(), ConnectionResolver())` | `toolkit.py:96` | 1 |
| `packages/ai-parrot-semantic/src/parrot/semantic/accounting/toolkit.py` | MODIFY | `            Executor(database_toolkit or DatabaseQueryToolkit(), ConnectionResolver()), result_limit=result_limit` | `toolkit.py:173` | 1 |
| `packages/ai-parrot-tools/src/parrot_tools/metrics/toolkit.py` | MODIFY | `            self._querysource = QuerysourceToolkit(**self._querysource_kwargs)` | `toolkit.py:72` | 1 |
| `policies/datasets/catalog-clearance.yaml` | CREATE | — | — | — |
| `wiki/tools/data-catalog.md` | CREATE | — | — | — |

The first ten test files in the Validation Contract are CREATE. All remaining listed regression test
files already exist and are MODIFY: preserve their coverage. The additional regression paths were
enumerated from M12 constructor sites during task decomposition. The files touched by Module 12 are found at task time with
`grep -rlE "(PostgresToolkit|SQLToolkit|BigQueryToolkit|QuerysourceToolkit|DatabaseQueryToolkit)\(" packages/*/tests examples`.

---

## 7. Implementation Notes & Constraints

### Patterns to Follow

- The FEAT-756 registry shape: protocol and in-memory store in core, `BaseView` and `MigrationSet` in the
  server. The Postgres store is in core here because the gated toolkits and `parrot mcp-local` run without
  the server package (§8 Q4).
- A ContextVar-scoped caller, set in `_pre_execute` on every call including with `None`.
- `PbacGate` (`parrot/semantic/governance/pbac.py:24`): call the evaluator without ever reaching a fail-open
  branch.
- `DatabaseQueryTool._execute` (`databasequery/tool.py:591`): resolver → authorize → RLS for free SQL.
- `dsn_env` / `credentials_env`: store a reference to the secret, never the secret
  (`graph_adapters.py:269`).
- A tenant is never taken from tool arguments the model writes.
- Gated toolkits return a denial in each tool's existing error shape; the message never names an entry the
  caller cannot see.

### Known Risks / Gotchas

- **A gate only in `_pre_execute` is bypassed by in-process callers.** The gates sit in
  `SlugCatalog.get_allowed` / `list`, `_gate_sql` and `_gate`; `_pre_execute` only binds the caller. Test
  through `MetricsToolkit`.
- **A per-user view leaks through shared toolkit state.** `DatabaseAgent.configure` builds its router and
  cache partitions once (`bots/database/agent.py:340-382`). Nothing derived from a view is assigned to
  `self`; cached metadata is filtered after lookup.
- **A stale caller in the ContextVar.** `_pre_execute` rebinds on every tool call. A consumer that calls a
  gated toolkit outside the tool path and binds nothing gets the `_pctx_var` caller, else anonymous.
- **`session.tenant_id` is not always a tenant.** `build_principal_context` defaults it to the principal.
  `CallerScope.from_permission_context` therefore ignores it when it equals the user id.
- **Table names collide across databases.** `table` entries match on `(driver, connection_env, schema.table)`,
  never on the name alone.
- **A global template without `tenant_key` is visible to every tenant with clearance.** Only a superuser
  writes global entries; the wiki page says so.
- **Stale grants for up to the TTL** (30 s) after a revocation or a raised confidentiality level.
- **Two tenant axes in QuerySource.** `source_tenant` (which store holds the slug) is recorded separately
  from the catalog `tenant` (who may run it), so a template cannot resolve to a different slug per caller.
- **`allow_uncataloged` is an open door by design.** It is refused without `programs`, never applies to a
  catalogued slug, and logs every use so operators can catalogue what is still missing.
- **Hard cut blast radius.** Agents built with these toolkits and no catalog stop reaching data on upgrade.
  The release note and the wiki page give the migration: create entries, pass `data_catalog`, and use
  `allow_uncataloged` for QuerySource while migrating. There is no equivalent flag for the SQL toolkits.
- **FEAT-989 must merge first** for the REST handler and the session-catalog path. The core modules and the
  three gates do not depend on it.
- **Fresh code**: `tools/dataset_manager/tool.py` and `auth/permission.py` changed in the week before this
  spec (FEAT-949, FEAT-975). Tasks re-run every anchor.

### External Dependencies

None. `sqlglot`, `asyncdb`, `navigator-auth` and `pydantic` are already used by the cited modules.

### Known Shortcuts

| Module | Shortcut | Limit | Upgrade when |
|---|---|---|---|
| M4 | TTL cache instead of invalidation | a revocation takes up to 30 s per worker | revocation latency is reported as a problem |
| M5 | a global-template slug (entry tenant NULL with `tenant_key`) forces the tenant condition to the whole effective tenant set. Ordinary slugs are not affected: each belongs to one tenant through `program_slug` | a two-tenant caller gets both tenants' rows from one call of a template slug | callers need per-tenant calls of a template (then expose `<tenant>.<slug>` aliases) |
| M6 | no migration flag for the SQL toolkits | every table must be catalogued before upgrade | a deployment cannot catalogue in one step |

---

## Worktree Strategy

- **Isolation**: one feature worktree; the coder engine gives each task its own sub-worktree.
- **Module dependency graph**:
  - M2 → M1 (imports `Confidentiality`); M3 → M1 (`CatalogEntry`, `CatalogGrant`); M4 → M1, M2, M3.
  - M5, M6, M7, M8 → M4 (`DataCatalog`, `CatalogView`) and M2 (`bind_caller`, `current_caller`).
  - M9 → M3, M4 and FEAT-989 (`RequestScope.tenants`); M10 → M4; M9's refresh route → M10.
  - M11 → M5, M6, M7 (the new constructor arguments).
  - M12 → M5, M6, M7, M8. M13 → all.
  - No edge among M5, M6, M7, M8: they run concurrently.
- **Shared files**: `parrot_tools/querysource/toolkit.py` (M5 only), `tools/dataset_manager/tool.py` (M8
  only), `parrot_tools/metrics/toolkit.py` (M11 only). M12 touches test files of M5–M8 and runs after them.
- **Exclusive resources**: the migration set (M9: `pyproject.toml` entry point and SQL baseline).
- **Cross-feature dependencies**: FEAT-989 (`request-scope-tenants`) merges before M9 and before the
  `user_objects.py` part of M8.

---

## Consequences

<!-- decision-audit: input_digest=sha256:ab7c9b32be42aede7faf801f2fd18d48782c669697f341bc9823b648bac06b7c evaluation_digest=sha256:bfaf49a133011becb90062c3e7ad5e3c7bb4c839a73f381266004995ea18f005 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- `SPEC_BLOCK_MISSING`; path: /home/jesuslara/proyectos/ai-parrot/sdd/specs/data-catalog.spec.md; message: no fenced yaml block under '## Decisions'

Coverage:
- Subsystems: auth, bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, server, skills, tools
- Unmapped tags: data-catalog, database-toolkit, dataset-manager, multi-tenancy, pbac, querysource
- Targets resolved: 0/0
- Impact complete: true
- Inventory complete: true
- Omitted ids: not recorded

```json
{
  "coverage": {
    "impact_complete": true,
    "inventory_complete": true,
    "omitted_ids": [],
    "subsystems": [
      "auth",
      "bots",
      "clients",
      "config",
      "flows",
      "knowledge-graphindex",
      "knowledge-pageindex",
      "knowledge-wiki",
      "memory",
      "outputs",
      "server",
      "skills",
      "tools"
    ],
    "targets_resolved": 0,
    "targets_total": 0,
    "unmapped_tags": [
      "data-catalog",
      "database-toolkit",
      "dataset-manager",
      "multi-tenancy",
      "pbac",
      "querysource"
    ]
  },
  "diagnostics": [
    {
      "code": "SPEC_BLOCK_MISSING",
      "decision_id": null,
      "message": "no fenced yaml block under '## Decisions'",
      "path": "/home/jesuslara/proyectos/ai-parrot/sdd/specs/data-catalog.spec.md"
    }
  ],
  "evaluation_digest": "sha256:bfaf49a133011becb90062c3e7ad5e3c7bb4c839a73f381266004995ea18f005",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:ab7c9b32be42aede7faf801f2fd18d48782c669697f341bc9823b648bac06b7c",
  "snapshot": {
    "approvals_digest": "6e5b5a5fb07d04ec7e7cdbf3afac1a634711ea195aa4061a8261bcf61b19992f",
    "config_digest": "sha256:a6bce9c0800713c30eaa78146ad0c06399f6ec0e9b083129e494abb6fd073343",
    "inventory": {
      "adr:doc:171b17ccd26bdbd2d71040746b22371a335d364d": "b22c79daae2a187f2091ea23449825e8769e2c07",
      "adr:doc:34394c36f5bf140678b8e17d43c3628e3d2c1440": "3fa15352d0e9ed972bd5de7ac1fd60e06906e60b",
      "adr:doc:666d8f740c695673063f76777db7b7b0e9d95a2e": "47f1bebe56724843f6c0981f67bbba72917b4b0b",
      "adr:doc:87781d348dff80cbfb25c253989a8940badd08d1": "49458f64f4bb614a9ff42750b53d9caa806f81a0",
      "adr:doc:89e808b78adee5c727e047ac239817bfd29e5cfe": "9feeb90ec52cb53395d978a3b946323a7b9072ab",
      "adr:doc:96dabb33251cd210186d7ab5c456ded102a4b025": "b537050f62f77a85b651af8c2595f4dc7fd4cebe",
      "adr:doc:c3c29b415ba46e730ee37c6fc520914a1905d022": "0cd9cc9f082b9d988da023e3886d310f8eed8eae",
      "adr:doc:c6b0e17a26d4b1ae2be8569a33db9a3aeedc0fbd": "804496ec336c99570df5502580ff980a38f56bfc",
      "adr:doc:e7c5ae770b06db3b35cdd4cba93001a58bfa7bef": "394f4656c71618a256427d81350fdc32335fa791"
    },
    "rules_version": 1,
    "structural_revision": "sha256:b11fe8e33d80455017c18de7c66615b790b28eae29c88d3cc6defc398db393fb",
    "taxonomy_digest": "27e82ce95be2f39f18b60533117a3fe30f38b4a95c87fb24c1911ecf4d2e4bda"
  },
  "status": "pass"
}
```

## 8. Open Questions

- [x] Hard cut or opt-in? — *Resolved in proposal*: hard cut; both toolkits work only through a catalog and
  inherit the permission context.
- [x] Is the catalog security or discovery in the database toolkit? — *Resolved in proposal*: security; the
  SQL is validated against the allowed tables.
- [x] How are resources filtered by categorization? — *Resolved in proposal*: in the catalog, by tenant,
  category, data type and product.
- [x] Single or multiple tenants per caller? — *Resolved in proposal*: multi-tenancy; tenant is Navigator's
  `program_slug`.
- [x] Global or per-tenant entries? — *Resolved in proposal*: both, in one table; the tenant entry shadows
  the global one.
- [x] Confidentiality: levels or labels? — *Resolved in proposal*: ordered levels.
- [x] Callers without a session? — *Resolved in proposal*: `public` entries only, plus the
  `allow_uncataloged` migration flag, off by default.
- [x] U1 — Does the hard cut cover `DatabaseQueryToolkit` / `DatabaseQueryTool`? — *Resolved in proposal*: "si".
- [x] U2 — Non-SQL database toolkits? — *Resolved in proposal*: "correcto, un follow-up feat los cubrirá"
  (denied until then).
- [x] U3 — Connection reference? — *Resolved in proposal*: "si, por ahora una variable de entorno".
- [x] U4 — Tenant of a global template for a multi-program caller? — *Resolved in proposal*: one entry per
  tenant, and "podríamos tener un atributo 'tenant' que de no ser nulo, debería entregar solo ese tenant" —
  the active tenant narrows the set to one.
- [x] U5 — Exemption of trusted consumers, and DatasetManager without a context? — *Resolved in proposal*:
  "la denegación debe ser por defecto, desde código" — default deny; exemption is code-only.
- [x] Does `DatasetPolicyGuard` produce `dataset:dataset:<name>` in the engine? — *Resolved here*: no longer
  relevant. The catalog does not use the `dataset` resource type (the baseline `allow dataset:*` policy would
  grant every level); clearance uses `datasource:catalog:<level>`.
- [x] Cache TTL value for the resolved catalog — *Resolved here*: 30 s, `DATA_CATALOG_TTL`.
- [ ] Q1. Does `DatabaseAgent.create_system_prompt` inject table names outside `search_schema`? AC 29 requires
  the answer to be "none outside the view"; the M6 task reads `bots/database/agent.py:548` first and, if it
  does, filters that surface too. — *Owner: spec author (M6 task)*
- [x] Q2. Semantic layer executors — *Resolved by owner, 2026-12-08*: "por ahora la capa semántica con su
  propio pipeline de gobierno". Its two `Executor`s get `TRUSTED_INTERNAL`.
- [x] Q3. Tenant of a slug in QuerySource — *Resolved by owner, 2026-12-08, plus research*: a slug carries a
  tenant attribute, and the tenant prefix in slug names is "más convención que norma". The attribute is
  `SlugRecord.program_slug` (`querysource/catalog.py:65`); the gate authorizes on it and never on the name
  prefix (§3 M5, AC 19b). Ordinary slugs are therefore per tenant already; only global-template slugs use the
  forced tenant set (§7 Known Shortcuts).
- [x] Q4. Postgres store placement — *Resolved by owner, 2026-12-08*: "correcto, en core".
- [x] Q5. Clearance without a PBAC runtime — *Resolved by owner, 2026-12-08*: "fijar un nivel para usuario
  autenticado en cli local (sin pbac)". The level is `internal` by default, `DATA_CATALOG_DEFAULT_CLEARANCE`
  (§3 M2, AC 6). The default value `internal` is the spec author's choice.
- [x] Q6. `config_options("programs")` lists every program to Agent Studio authors — *Resolved by owner,
  2026-12-08*: "acepto" — not changed in this feature.

---

## 9. Design Research Cross-Check

> Independent design opinion from the `codex` seat over the **accepted exploration
> doc** (never over this spec). Model: `gpt-5.6-luna` · Status: completed
> · Transcript: `sdd/state/FEAT-988/design_research/`
> All cited paths passed the containment and existence checks.

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|
| S1 | Explicit resolution key and overlay contract (architecture) | CONFIRM | shadowing needed a stated key, order and collision rule | §3 M4 "Resolution key and order" |
| S2 | CallerScope rejects inconsistent tenant identities (api) | CONFIRM | one canonical tenant set; an active tenant outside it yields no access | §3 M2 `__post_init__`, `effective_tenants` |
| S3 | Fail closed at every catalog-attached choke point (risk) | CONFIRM (in part) | gates sit before source resolution and direct calls are tested; a missing caller is the anonymous caller (public only) by owner decision, not a denial | §2 Overview, §4 `test_direct_call_equals_tool_call` |
| S4 | One SQL authorization helper for free SQL and CRUD (architecture) | CONFIRM | already the design; CRUD and `execute_sql` listed explicitly | §3 M6 |
| S5 | Reuse sqlglot extraction, fail closed on ambiguous SQL (risk) | CONFIRM | empty extraction, three-part names and views were unspecified | §3 M4 `authorize_sql` |
| S6 | Filter schema discovery and prompts, not only execution (risk) | CONFIRM | `generate_query` was missing from the filtered surfaces | §3 M6, §6 Edit Sites, AC 29, §8 Q1 |
| S7 | Remove model-controlled tenant routing; `list_programs` leak (api) | CONFIRM / ESCALATE | the tenant argument is checked (AC 19); the Agent Studio `config_options` listing is a separate surface | AC 19, §8 Q6 |
| S8 | Catalog provenance through DatasetManager registration (architecture) | CONFIRM | one adapter path, provenance in metadata, no model-registered sources under a catalog | §3 M4 `datasources`, §3 M8 |
| S9 | Versions plus bounded freshness for revocation (risk) | REJECT (in part) | writes are already version-checked; a revision check on every read is deferred with push invalidation until latency is measured (proposal non-goal). TTL fixed at 30 s | §7 Known Shortcuts |
| S10 | REST namespace, delete and concurrency rules (api) | CONFIRM (in part) | namespace rules were already fixed; audit logging added. Version-checked DELETE rejected: delete is an idempotent administrator act | §3 M9 |
| S11 | Atomic refresh that keeps the last good snapshot (risk) | CONFIRM (in part) | a failed refresh writes nothing and replay's silent skip is detected; a persisted error-state column is rejected as not required by any goal | §3 M9, §3 M10 |
| S12 | Adversarial cross-path authorization matrix (testing) | CONFIRM | discovery and execution must be asserted together | §4 `test_cross_path_matrix`, Validation Contract |

Summary: **11** confirmed (4 in part) · **1** rejected in part (S9) · **1** escalated (S7, second half).

---

## 10. Documentation

- **Policy**: `required`
- **Pages**:
  - `wiki/tools/data-catalog.md` — create: entry model, tenancy and shadowing, the access formula,
    clearance policies, the REST surface, `TRUSTED_INTERNAL`, migration steps for the hard cut, and the three
    reversed rules (FEAT-228, FEAT-558 U4, FEAT-535).
  - `wiki/tools/querysource-toolkit.md` — update: `data_catalog`, `allow_uncataloged`, `programs=None` no
    longer unrestricted.
  - `wiki/tools/mcp-local-toolkits.md` — update: new template defaults, anonymous `public` access.
  - `wiki/tools/dataset-context-profiles.md` — update: a session catalog built from `data_catalog`.
- **API modules**:
  - `parrot.datacatalog`

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-08 | Jesus Lara | Initial draft from the FEAT-988 proposal |
| 0.2 | 2026-12-08 | Jesus Lara | Owner answers to Q2–Q6: semantic layer trusted, slug tenant = `program_slug`, Pg store in core, fixed clearance without PBAC |

| 0.3 | 2026-12-08 | Codex, owner-authorized | Reconcile M8/M13 ladder classifications with required new files; distinguish new validation tests from existing regression tests. No implementation scope change. |
| 0.4 | 2026-12-08 | Codex, owner-authorized | Include the 18 existing M12 regression files discovered during decomposition in the Validation Contract. |
