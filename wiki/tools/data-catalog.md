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

Query-slug associations written through the agent-scoped PATCH (see [Add QuerySource slugs to an agent
catalog](#add-querysource-slugs-to-an-agent-catalog)) are the one exception to that grant intersection: an
authorized association supplements the grant's `names` allowlist for its own identity only. Every other grant
predicate and the clearance still apply.

The effective tenant set is the caller's memberships, narrowed by an active tenant or grant tenant. A
tenant-specific entry shadows a global entry with the same name for that tenant. With several effective
tenants, tenant-bound entries are exposed as `<tenant>.<name>`; tenant-agnostic global entries remain
`<name>`.

## Public API

- [`DataCatalog`](ref:parrot.datacatalog.catalog) — resolves an immutable catalog view for a caller.
- [`CatalogEntry`](ref:parrot.datacatalog.models) — validated persisted dataset descriptor.
- [`CatalogGrant`](ref:parrot.datacatalog.models) — agent-side category, type, product, name, and tenant filter.
- [`CallerScope`](ref:parrot.datacatalog.caller) — caller identity, tenant memberships, and active tenant.
- [`Confidentiality`](ref:parrot.datacatalog.models) — ordered `public`, `internal`, `confidential`, and `restricted` clearance.
- [`TRUSTED_INTERNAL`](ref:parrot.datacatalog.models) — code-only marker for the declared trusted in-process consumers.
- [`DatasetManager`](ref:parrot.tools.dataset_manager.tool) — owns each session's private frames; `seed_public_snapshot`
  adopts a published frame and `load_catalog` replays the caller's view.
- [`PandasAgent`](ref:parrot.bots.data) — owns or borrows (`borrow_catalog_snapshots`) the worker's snapshot cache.
- `CatalogSnapshotCache` and `DatasetCachePolicy` (`parrot.tools.dataset_manager.catalog_snapshots`) — the worker-local
  publisher and its trusted policy.
- `DatasetRefreshScheduler` (`parrot.scheduler.dataset_refresh`) — host-side polling adapter.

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

### Semantic model publications

A catalog entry can publish a semantic model by using a `semantic_model` payload. This binds a model name
to a set of physical table dependencies, each mapped to a catalog entry ID. The publication inherits the
entry's ownership, classification, and tenant scope; it does not grant table access automatically.

```yaml
kind: semantic_model
model: orders
tables:
  analytics.orders: "08d6b7ff-7300-4561-a51e-f2875b73f101"
  analytics.customers: "2a9c4e1b-8f3d-4e5a-9b1c-3d6e8f9a0b2c"
```

**Physical grants.** Every table in the model graph needs a visible catalog entry of payload kind `table`.
The resolved view holds only the mapped entries. The alias is not bound when a dependency is inactive, not
visible to the caller, or not a table entry. A curated `query_slug` entry cannot stand in for a table.

**Exact table mapping.** The keys of `tables` are the exact physical names declared in the loaded model graph,
including related tables. Saving an entry does **not** validate the mapping: it is checked each time a session
binds the alias, and a missing, extra or ambiguous name leaves the alias unbound.

**Tenant scope.** A tenant publication shadows a global one with the same name for that tenant. A caller with
several tenants must have a grant that pins one (`CatalogGrant(tenant=...)`); otherwise the alias is not bound.
For semantic RLS, each of the subject's programs counts as a tenant.

**Shared tables.** `tenant_key` is allowed only on global entries. A table entry with a `tenant_key` cannot
currently back a semantic alias: the catalog guard accepts only plain `SELECT *` reads of it, so every
governed query is denied before the driver is called.

### Shared public snapshots (opt-in)

By default every session loads its own catalog frames. With a `DatasetCachePolicy` that has `enabled=True`, one
worker-local `CatalogSnapshotCache` publishes verified frames of **public** `query_slug` entries, and each session
adopts them instead of fetching again. The default is `enabled=False`: nothing changes until you opt in, and setting
`enabled=False` (or removing the policy) is the full rollback.

| Field | Default | Meaning |
|---|---|---|
| `enabled` | `False` | Opt-in switch. |
| `scope` | `"application"` | Only value; the cache is process-local to one worker. |
| `preload` | `True` | Publish once when the owner agent is configured. |
| `refresh_interval` | `3600` | Seconds between refreshes of a published frame. |
| `retry_interval` | `300` | Seconds before retrying a failed load. |
| `copy_on_write` | `True` | Sessions adopt a copy, so private edits never reach the published frame. |
| `stale_if_error` | `True` | Keep serving the last good frame when a refresh fails. |
| `max_stale_seconds` | `3600` | Hard limit on that stale window; past it the frame is withdrawn. |
| `source_revisions` | `{}` | Trusted map of catalog `entry_id` to a revision string. |
| `exclude_entries` | `frozenset()` | Trusted set of catalog entry names excluded from shared snapshots. |

Extra fields and invalid intervals are rejected at construction. Set the policy on the agent's `DatasetManager`
(`dataset_cache_policy`) or as the `PandasAgent.dataset_cache_policy` default; an explicit manager policy, including
an explicit disable, takes precedence over the agent default.

**Trusted revision rotation.** Change the `source_revisions` value for an entry whenever its underlying query
changes. A frame is only published and adopted under the revision the trusted policy names, so rotating the revision
retires the old frame and fences any in-flight load of it. Revisions come from this trusted configuration, never from
catalog descriptor metadata or a session.

**Anonymous grant semantics.** The cache resolves the catalog as an anonymous caller, so only `public`,
tenant-agnostic `query_slug` entries without `tenant_key` or `connection_env` are ever published. Confidential,
tenant-bound, file and table entries stay on the per-session lazy path. Adoption is by exact match: a session takes a
frame only when the binding the server created for that entry recomputes to the published fingerprint.

**On-demand catalog entries.** Set `exclude_entries` on the trusted `DatasetCachePolicy` (for example,
`DatasetCachePolicy(enabled=True, exclude_entries={"visits"})`) to keep selected entries on the per-session lazy
path. Each session fetches an excluded entry when it first uses it. Use the catalog entry name as declared in the catalog definition. Excluded entries ignore `source_revisions` and do not count as cache hits or misses.
The owner and every borrower must declare equal exclusion sets to share the cache.

**Stale limits.** A published frame becomes stale at its due time (`refresh_interval` after it loaded). While
`stale_if_error` is true it is still served for up to `max_stale_seconds` past that time; without it, or past that
limit, `snapshot()` refuses it at once (before the next poll) and sessions fall back to loading it themselves. A
withdrawn entry or a rotated revision is evicted at the next resolution. A failed load is retried only after
`retry_interval`, never on every poll or turn. A zero `refresh_interval` disables polling: frames never become due.

**Per-turn checks and private edits.** Every turn re-checks the caller's current view and awaits
`seed_public_snapshot`, which reads each binding's stored row through the async `CatalogStore.get` (Postgres and
in-memory stores alike; a failed read fails closed): a revoked, changed or expired binding evicts an unchanged seeded
frame. A frame the session
replaced or edited is private and is preserved, never overwritten by a later publication. A superseded version is
adopted at the next turn.

**Scoped agents share only on an exact grant.** `PandasAgent.borrow_catalog_snapshots(owner)` hands the owner's cache
to another agent only when `DataCatalog.is_compatible_with` holds (same store, same TTL, exactly the same grant) and
the enabled policies are equal. A subset, broader, disjoint or tenant-pinned-differently grant is rejected and the
agent keeps loading privately, so a borrower's view is never widened. A compatible catalog also shares neutral
metadata via `DataCatalog.share_metadata_from`. A borrower never schedules or drains the cache.

**Host scheduling.** The cache has no timer of its own. The host hands `PandasAgent.catalog_snapshot_cache` to a
`DatasetRefreshScheduler(cache, scheduler, name="<unique>")`, calls `install(app)` after `scheduler.setup(app)`, and
the adapter polls `run_due()` every 5 seconds in its own job; `stop()` closes the cache. Each `run_due()`
re-resolves the owner's public view once `refresh_interval` has elapsed (new entries are published, withdrawn ones
dropped), right away after `DataCatalog.invalidate()` bumps `DataCatalog.generation`, and `retry_interval` after a
failed resolution. A host without a scheduler gets the same check from the due check on turn entry. The cache is per worker:
there is no cross-worker distribution, and each gunicorn worker publishes its own copy.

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
    "confidentiality": 0,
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

Publish a semantic model with physical table dependencies:

```bash
# First create the table entries (confidentiality is numeric: 0 public, 1 internal, 2 confidential, 3 restricted)
curl -X POST http://<host>/api/v1/datacatalog \
  -H "Content-Type: application/json" \
  -d '{
    "name": "orders_table",
    "tenant": "acme",
    "category": "finance",
    "confidentiality": 1,
    "payload": {"kind": "table", "name": "orders_table", "table": "analytics.orders", "driver": "duckdb"},
    "connection_env": "WAREHOUSE_DSN"
  }'

# Then create the publication (tables map to entry ids; the name is what agents reference as catalog_ref)
curl -X POST http://<host>/api/v1/datacatalog \
  -H "Content-Type: application/json" \
  -d '{
    "name": "sales_analytics",
    "tenant": "acme",
    "category": "finance",
    "confidentiality": 1,
    "payload": {
      "kind": "semantic_model",
      "model": "orders",
      "tables": {"analytics.orders": "<orders-table-entry-id>"}
    }
  }'
```

Enable shared public snapshots (omit the policy, or set `enabled=False`, to keep the default behavior):

```python
from parrot.tools.dataset_manager.catalog_snapshots import DatasetCachePolicy

agent.dataset_cache_policy = DatasetCachePolicy(
    enabled=True,
    refresh_interval=900,
    max_stale_seconds=1800,
    source_revisions={"<entry_id>": "2026-12-01"},  # rotate when the query changes
)
# After the agent is configured on the worker:
scheduler = DatasetRefreshScheduler(agent.catalog_snapshot_cache, scheduler_manager, name="catalog")
scheduler.install(app)  # after scheduler_manager.setup(app)
```

Set the policy before configuration. Rotate the trusted entry revision whenever the underlying query changes.

The REST handler is available only after the FEAT-989 `RequestScope.tenants` prerequisite is deployed.
That scope supplies the server's complete tenant set; a single active tenant may narrow access but never
widen it.

### Add QuerySource slugs to an agent catalog

`PATCH /api/v1/agents/{agent_id}/data-catalog/query-slugs` persists QuerySource slugs as associations of one
canonical agent in the caller's single active tenant, so future sessions of that agent resolve them. It is
separate from the session-only chat PATCH (`PATCH /api/v1/agents/chat/{agent_id}`), which only affects the
HTTP session that sent it. Removal, global publication and a UI are outside this release.

#### Prerequisites and explicit editor grants

- **Catalog configured.** The agent's `DatasetManager` must declare a `data_catalog`; otherwise the PATCH returns
  409 `catalog_not_configured`. An uncataloged QuerySource definition also needs a `default_category` on that
  grant, or the PATCH returns 409 `category_required`. A `tenant` pin is optional. The descriptor built for an
  uncataloged definition has confidentiality INTERNAL (the floor), so the reader's clearance must be INTERNAL or
  higher and the grant's other predicates must match it; otherwise the response is the opaque 404
  `source_unavailable`.

  ```yaml
  dataset_manager:
    data_catalog:
      categories: [finance]
      data_types: [fact]
      default_category: finance
      tenant: verizon
  ```

- **Explicit policy match only.** The caller needs a session (401 `authentication_required` without one) and a
  positive explicit allow for `agent:catalog:write` on the canonical agent. A default-allow decision grants
  nothing. A caller who has only chat or configuration permission gets 403 `forbidden`. The server checks the
  policy before it probes any source, so the response does not reveal whether a slug exists.
- **Per-source grants.** For each candidate source the caller needs `source:read` on
  `source:query_slug:<origin>:<slug>` and `source:catalog:attach` on
  `source:query_slug:<origin>:<slug>:to:<tenant>:<agent>`. `<origin>` is `public` or the canonical tenant store,
  and each identifier is percent-encoded as one policy component. The attach grant is checked for each source
  that is otherwise visible: if it is missing the source is treated as unavailable (404), not as a 403.
- **Shipped example.** `policies/agent_catalog.yaml` grants the `verizon_catalog_editors` group the write on
  `agent:verizon_analyst`, `source:read` on the public `verizon_visits_analysis_html` (also for
  `verizon_catalog_readers`), and the attach on that source to `verizon:verizon_analyst`. Readers, who lack the
  write, get 403. A deployment that loads `policies/*.yaml` picks this file up. Before enabling it, the deployment
  owner must confirm the live `verizon_analyst` agent, its category, tenant, program and editor group (spec §8
  open item). Keep each grant limited to identifiers the owner has confirmed; a different agent, tenant, group or
  origin must not match.

#### PATCH examples, ordered outcomes and namespace disambiguation

The body is strict JSON (`Content-Type: application/json`) with one key, `query_slugs`. It takes 1 to 64 elements
before deduplication. A string element is a case-sensitive identifier matching `[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}`,
used as given. An object element needs both `slug` and `namespace`, where `namespace` is exactly `public` or
`tenant`. Extra fields, SQL, connection overrides and identity fields in the body are rejected with 400
`invalid_request`. The identity comes from the authenticated session, never from the body.

The SDK's `listQuerySlugs()` output can be sent verbatim:

```bash
# Authenticated editor session: send the signed-in user's session credentials as your deployment requires.
curl -X PATCH "http://<host>/api/v1/agents/verizon_analyst/data-catalog/query-slugs" \
  -H "Content-Type: application/json" \
  -d '{"query_slugs":["verizon_visits_analysis_html",{"slug":"visits","namespace":"public"}]}'
```

The first successful write returns 200:

```json
{"added":["verizon_visits_analysis_html","visits"],"already_present":[]}
```

Sending the same body again is a retry. It runs the same checks and returns 200 with the sources in
`already_present`, in first-input order:

```json
{"added":[],"already_present":["verizon_visits_analysis_html","visits"]}
```

Each canonical source appears once in one of the two partitions. A duplicate input in the same batch is not
repeated. A batch is atomic: if any element is rejected, or if the transaction fails, nothing is written.

**Namespace disambiguation.** A bare string checks the tenant and public stores independently.

- If both stores resolve the slug, the response is 409 `ambiguous_namespace` and nothing is written. Retry with
  an explicit selector, which consults only that namespace and never falls back:

  ```json
  {"query_slugs":[{"slug":"visits","namespace":"tenant"}]}
  ```

- An explicit selector that finds nothing attachable returns 404 `source_unavailable`.
- A missing, hidden, inactive, unreadable or unattachable source returns the same 404 status and body, so
  the response reveals nothing about existence. Retries get the same answer.
- Several eligible shared catalog entries for one source return 409 `ambiguous_entry`. Choosing a namespace
  does not fix this; the catalog duplicates must be resolved by the operator.

**Other outcomes.**

| HTTP | Code | When |
|---|---|---|
| 400 | `invalid_request` | Empty or oversized list, schema violation, extra field |
| 401 | `authentication_required` | No authenticated session |
| 403 | `forbidden` | No `agent:catalog:write`, or no single destination tenant matching the grant pin |
| 409 | `catalog_not_configured` | The agent has no `data_catalog` |
| 409 | `category_required` | An uncataloged definition and no `default_category` |
| 409 | `invalid_dataset_name` | An uncataloged slug is not a valid dataset name |
| 409 | `dataset_name_conflict` | The name is already used for this agent and tenant by a different source |
| 415 | `unsupported_media_type` | Body is not `application/json` |
| 503 | `catalog_unavailable` | Evaluator, caller resolution, definition lookup or storage unavailable |

The 503 response covers a missing policy evaluator as well as an evaluator outage. Every outcome, success or
failure, is audit-logged with the actor, destination tenant, counts and request ID; the log does not contain
the slug text or the policy details.

**Chat PATCH is session-only.** `PATCH /api/v1/agents/chat/{agent_id}` with
`{"query_slugs":["verizon_visits_analysis_html"]}` adds the slugs to the HTTP session's dataset manager (bare
strings or `{"slug", "name", "description"}` objects, at most 20). A body with only dataset-context keys uses
the `agent:chat` action. Nothing is written to `navigator.agent_catalog_query_slugs`, so a new session does not
see these slugs. Use the data-catalog PATCH above for an agent-wide association.

#### Reader confinement, revocation and worker visibility

- **Fresh reads.** Associations are read on every catalog resolution (`DataCatalog.resolve_for_agent`), scoped to
  the canonical agent and the caller's active tenant. They are not cached and never join the shared snapshot or
  the guard inventory.
- **Checked on each resolution.** For each association the reader's view re-checks current `source:read` (no
  attach check at read time), the source's current tenant program, confinement of tenant-filtered or
  multi-query sources, and the reader's clearance and grant predicates. If any check fails or cannot run, that
  association is omitted and the base entries are unchanged. Storage or policy failure falls back to the base view;
  earlier association data is not reused.
- **Names only, by identity.** The association supplements the grant's `names` allowlist for its own identity only.
  Other grant predicates still intersect.
- **Revocation.** Removing `source:read` or changing the source takes effect on the next resolution, which drops
  the dataset and any frame already loaded from it out of the session's manager. Covered by
  `test_reader_revocation` in `packages/ai-parrot-server/tests/handlers/test_agent_catalog_query_slugs.py`.
- **Writer's worker.** After a commit the handler calls the local `DataCatalog.invalidate()`, so the writer sees
  the association on its next resolution.
- **Other workers.** Associations are read fresh, so another worker sees a committed association on its next
  resolution, without cross-worker signalling. The catalog TTL (`DATA_CATALOG_TTL`, default 30 seconds) bounds
  only how soon a worker discovers changes to base catalog metadata.
- **Isolation.** Rows are keyed by destination tenant and agent. Another tenant or agent does not see them, and its
  base visibility is unchanged.

- **Analysis access.** A fetched associated frame is never returned by `get_active_dataframes`. In-process REPL
  mode never loads it. Infographic recipes read it
  inside a freshly authorized operation, and `python_repl_pandas` loads it for one run at a time and replaces the
  worker afterwards. While such a dataset is loaded, variables do not survive between runs, so code must compute
  and print or save its results in one call; derived frames cannot be charted or returned by a later step. Printed
  output and saved files from an authorized run cannot be withdrawn.
- **Prompt text and filters.** The DataFrame guide and the agent's prompt catalog never name an associated dataset;
  `list_datasets` enumerates it under a fresh authorization. `apply_filters`, `get_filter_values`, the filter schema
  and filter suggestions read it only while authorized: filter values that may come from it are not cached, and
  `persist=True` keeps no filtered copy of it.
- **Changed definition.** The per-read check also compares the dataset's current descriptor with the one the
  session registered. After a change (a tightened permanent filter, for example) the loaded frame is hidden until
  the next request reconciles the session.

#### Deployment verification and additive migration

1. **Migrate first.** Apply `002_agent_query_slugs.sql`. It only creates `navigator.agent_catalog_query_slugs`,
   which references `navigator.data_catalog`; existing tables are not changed. This migration has not yet been run
   against PostgreSQL, so rehearse it on a non-production database first. Then run its `002_agent_query_slugs.check.sql`
   postcondition to verify the columns, constraints and cascading foreign key.
2. **Readers, then grants.** Deploy workers that replay associations everywhere before enabling any
   `agent:catalog:write` or attach grant. A worker without the reader does not replay associations.
3. **Verify the live agent.** Confirm the agent name, category, tenant, program and editor group, then enable only
   the narrow grants for those confirmed identifiers, testing them with the real policy loader.
4. **Compare.** After one write, open a fresh session, fetch the dataset by name, and compare its rows,
   origin and permanent filters with the direct host path before widening.

To stop new writes, remove the `agent:catalog:write` grant. Stored associations are not deleted, but each one is
omitted at read unless its reader still passes the checks above.

## Deployment and rollback

**Readers first.** An older reader can reject the `semantic_model` payload, so deploy in this order:

1. Deploy readers that understand the new payload everywhere.
2. In one isolated tenant, create the table entries, then one publication.
3. Add the agent's reference to it, and compare the results (and restricted audit records) with the direct host
   path before widening.

**Rollback**, in this order:

1. Remove the semantic requirement from the agent configuration.
2. Deactivate the publication (`is_active: false`), then delete it, before downgrading any reader.
3. Drain in-flight calls and evict private session state.

Never replace a denied alias with an ungoverned registration of the same data. Resetting a session's Python
worker can discard unrelated derived variables; that is the cost of removing revoked rows.

**Denied dependency.** When the subject lacks access to any table in the graph, the alias is not bound and the
response names neither the table nor the reason:

```python
response = await session.fetch_dataset("regional_sales", conditions={"metrics": ["revenue"]})
# response["success"] is False and response["error_code"] == "dataset_unavailable"
```

**Curated slug datasets** need no semantic toolkit or connection mapping and keep working as before:

```yaml
kind: query_slug
name: sales-summary
slug: sales_summary
```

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
- **Migrating custom seeding.** Remove hand-written per-session frame seeding only after the host confirms the
  snapshot cache is equivalent: the entries are public, the revisions are set, the scheduler job runs and
  `borrow_catalog_snapshots` returns True for each scoped agent. Until then keep both paths; disabling the policy
  restores the previous behavior.
- **Shadowing and prefixes.** A fixed tenant entry wins over a global entry of the same name for that tenant.
  Multi-tenant callers must use the returned tenant-prefixed name to distinguish tenant-bound entries.

## Related

- [QuerySource Toolkit](querysource-toolkit.md) — QuerySource catalog gate and bounded migration fallback.
- [MCP-local Toolkits](mcp-local-toolkits.md) — local MCP template configuration and anonymous access.
- [Dataset Context Profiles](dataset-context-profiles.md) — session-owned DatasetManager catalog resolution.
- [Governed semantic layer](semantic-layer.md) — semantic model discovery, query governance, and agent-facing aliases.
