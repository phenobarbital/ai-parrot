---
title: Data Catalog
summary: Curated datasets with per-call tenant and confidentiality authorization.
---

# Data Catalog

## Purpose

The data catalog is the default-deny path from an agent or toolkit to a curated dataset. On every call,
the visible entries are the intersection of the agent's `CatalogGrant`, the caller's effective tenants,
the caller's PBAC clearance, and active entries. `DataCatalog` returns a caller-specific view; it does
not cache a caller's authorization result.

The effective tenant set is the caller's memberships, narrowed by an active tenant or grant tenant. A
tenant-specific entry shadows a global entry with the same name for that tenant. With several effective
tenants, tenant-bound entries are exposed as `<tenant>.<name>`; tenant-agnostic global entries remain
`<name>`.

## Public API

- [`DataCatalog`](ref:parrot.datacatalog.catalog.DataCatalog) — resolves an immutable catalog view for a caller.
- [`CatalogEntry`](ref:parrot.datacatalog.models.CatalogEntry) — validated persisted dataset descriptor.
- [`CatalogGrant`](ref:parrot.datacatalog.models.CatalogGrant) — agent-side category, type, product, name, and tenant filter.
- [`CallerScope`](ref:parrot.datacatalog.caller.CallerScope) — caller identity, tenant memberships, and active tenant.
- [`Confidentiality`](ref:parrot.datacatalog.models.Confidentiality) — ordered `public`, `internal`, `confidential`, and `restricted` clearance.
- [`TRUSTED_INTERNAL`](ref:parrot.datacatalog.models.TRUSTED_INTERNAL) — code-only marker for the declared trusted in-process consumers.

## Configuration & Parameters

Each catalog entry has a lowercase `name`, optional fixed `tenant`, `category`, optional `data_type` and
`product`, `confidentiality`, a typed datasource `payload`, and optional `connection_env`. `connection_env`
is the uppercase environment-variable name holding a DSN; catalog payloads must not contain `dsn`,
`credentials`, API keys, or access tokens. `tenant_key` is allowed only on global `query_slug` and `table`
entries and forces that slug condition or table column to the resolved tenant. `source_tenant` selects a
QuerySource tenant store only for `query_slug` entries.

Configure an agent-facing `DatasetManager` with a declarative grant, not with credentials:

```yaml
dataset_manager:
  data_catalog:
    categories: [finance]
    data_types: [fact]
```

The shipped [catalog clearance policy](../../policies/datasets/catalog-clearance.yaml) maps
`datasource:read` on `datasource:catalog:public`, `internal`, `confidential`, and `restricted` to sample
groups and roles. Adapt those subjects for the deployment. A missing permission context is an anonymous
caller and can see `public` entries only.

Each `DataCatalog` caches rows for up to 30 seconds (`DATA_CATALOG_TTL`). REST writes do not invalidate
that cache, so a revoke can take the full window, on the same worker too. A session `DatasetManager` is
checked against the caller's current view each time it is reused, so revoked or changed entries are dropped.
`data_catalog` cannot be combined with dataset `contexts`.

`DATA_CATALOG_TTL` and `DATA_CATALOG_DEFAULT_CLEARANCE` are defaults; explicit constructor arguments win.

## Usage Examples

Create a public QuerySource entry through the administrator REST surface. The payload contains a descriptor,
not a connection secret:

```bash
curl -X POST http://<host>/api/v1/datacatalog \
  -H "Content-Type: application/json" \
  -d '{
    "name": "sales-summary",
    "tenant": "acme",
    "category": "finance",
    "data_type": "fact",
    "confidentiality": "public",
    "payload": {
      "kind": "query_slug",
      "name": "sales-summary",
      "slug": "sales_summary"
    }
  }'
```

Administrators can list only the portion of the view they may read, update an entry with its current
`version`, delete it, or refresh its metadata:

```bash
curl "http://<host>/api/v1/datacatalog?category=finance&tenant=acme"
curl -X POST http://<host>/api/v1/datacatalog/<entry_id>/refresh
```

The REST handler is available only after the FEAT-989 `RequestScope.tenants` prerequisite is deployed.
That scope supplies the server's complete tenant set; a single active tenant may narrow access but never
widen it.

## Gotchas

- **Who may publish what.** A superuser may publish anything. A tenant administrator (`may_administer`) writes
  only to their own `scope.tenant`, and may publish only a `query_slug` entry whose `source_tenant` is that
  tenant, with no `connection_env`. On an entry they could not have published, they may edit only the description.
- **Filters must survive rendering.** When a tenant or operator filter applies, the slug's SQL is rendered with
  the QuerySource parser and refused unless the filter is on every row. Refused shapes include raw or non-SQL
  slugs (and `mysql`, `sqlserver`, `scylladb`), a filter column listed in `cond_definition`, a stored `WHERE`
  joined with `OR`, set operations, a `{where_cond}` placed only inside a subquery or CTE, and filter keys with
  operator suffixes. The check uses the stored conditions plus the request's, step by step for multiqueries.
  An operator `forced_conditions` value that fills a `{placeholder}` is accepted; a tenant column never is.
- **Deleting.** A tenant administrator can delete only entries they could have published.
- **File datasets.** Catalog Delta and Iceberg datasets accept column selection only, never `sql` or `filter`.
- **Shared tables stay filtered.** A table covered by a global entry with `tenant_key` is filtered by tenant
  for every entry over it, including a tenant-owned one that declares no `tenant_key`. The same holds for query
  slugs; a global entry without `tenant_key` over such data is not registered as a dataset.
- **Model input is restricted.** Under a catalog, SQL with comments, row locks or file-reading table functions
  is denied; QuerySource `fields`, `grouping` and `ordering` accept column names only, and `where_cond`,
  `filter_options` and `qry_options` are refused.
- **Raw SQL elsewhere.** The `database_query` tool is gated like the toolkit, so it needs `data_catalog=`.
  `NavigatorToolkit` bypasses the catalog; its raw SQL tool is exposed only with `allow_raw_sql=True`.
- **Who the caller is.** Chat, agent talk, A2UI, streaming (SSE, NDJSON, chunked, WebSocket), knowledge, voice
  note, crew and studio handlers bind the signed-in user for the request. Channels without a server-verified
  user see `public` entries only, by design: the OpenAI-compatible API (one shared bearer token), A2A (the
  identity is asserted by the client), MCP HTTP mounts and background services.
- **Hard-cut migration.** Catalog-gated QuerySource, SQL, DatabaseQuery, and DatasetManager paths deny data
  unless a matching active catalog entry exists. Provision entries before enabling an agent grant; there is
  no SQL migration bypass.
- **Code-only trust.** `TRUSTED_INTERNAL` is an object passed by approved Python construction sites. YAML and
  JSON configuration cannot create it, so do not put it in an agent or MCP configuration.
- **FEAT-228 reversed rule.** The old data-plane behavior could treat a missing permission context as
  fail-open. Under a catalog it becomes the anonymous, public-only caller.
- **FEAT-558 U4 reversed rule.** `programs=None` still means unrestricted for the legacy QuerySource tenant
  allowlist, but it does not bypass the catalog. `allow_uncataloged` is a temporary migration escape hatch
  and requires an explicit bounded `programs` list.
- **FEAT-535 reversed rule.** Catalog reads use every tenant in the FEAT-989 tenant set. Writes still require
  one tenant; do not assume the former one-tenant-per-session model for reads.
- **Shadowing and prefixes.** A fixed tenant entry wins over a global entry of the same name for that tenant.
  Multi-tenant callers must use the returned tenant-prefixed name to distinguish tenant-bound entries.

## Related

- [QuerySource Toolkit](querysource-toolkit.md) — QuerySource catalog gate and bounded migration fallback.
- [MCP-local Toolkits](mcp-local-toolkits.md) — local MCP template configuration and anonymous access.
- [Dataset Context Profiles](dataset-context-profiles.md) — session-owned DatasetManager catalog resolution.
