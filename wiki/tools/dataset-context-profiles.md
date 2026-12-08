---
title: Dataset Context Profiles
summary: Switch a PandasAgent's dataset catalog per dashboard with server-declared dataset contexts (FEAT-949).
---

# Dataset Context Profiles

## Purpose

A frontend dashboard (for example a Verizon dashboard) is built from a set of query slugs, datasets and
table references. When the user opens the agent from that dashboard, the agent must answer with that
dashboard's data; when the user moves to another dashboard (Pokémon), it must answer with that one's.

A dataset context is a named profile, declared on the server in the agent's `dataset_manager`
configuration, that lists the datasources of one dashboard. The frontend selects a context by its name
only. It never sends the dataset definitions of a context.

While a context is active, the agent sees only that context's datasets. The agent's base catalog is
replaced, not merged, and it stays the catalog whenever no context is active. Each context keeps its own
session `DatasetManager`, so query slugs added under one context do not leak into another.

## Public API

- [`DatasetManagerConfig`](ref:parrot.tools.dataset_manager.config.DatasetManagerConfig) — the `contexts` field, next to `datasources`
- [`UserObjectsHandler`](ref:parrot.handlers.user_objects.UserObjectsHandler) — builds and stores the per-context session `DatasetManager`
- [`UnknownDatasetContextError`](ref:parrot.handlers.user_objects.UnknownDatasetContextError) — raised when the agent declares no such context (HTTP 404)
- [`DatasetContextRequest`](ref:parrot.models.datasets.DatasetContextRequest) — validated body of the `PATCH` dataset-context branch
- [`ExtraQuerySlug`](ref:parrot.models.datasets.ExtraQuerySlug) — one client-supplied query slug added to the active catalog

## Configuration & Parameters

### Declaring contexts

Contexts are declared in the agent's `dataset_manager` configuration, in the `contexts` mapping next to
`datasources`. Each key is a context name and each value is a list of datasource descriptors, the same
shape as `datasources`:

```yaml
dataset_manager:
  datasources:
    - kind: query_slug
      name: base_orders
      slug: orders_daily
  contexts:
    verizon:
      - kind: query_slug
        name: vz_sales
        slug: vz_sales_daily
      - kind: query_slug
        name: vz_stores
        slug: vz_stores_daily
    pokemon:
      - kind: query_slug
        name: pk_sales
        slug: pk_sales_daily
```

The same mapping in JSON:

```json
{
  "dataset_manager": {
    "datasources": [{"kind": "query_slug", "name": "base_orders", "slug": "orders_daily"}],
    "contexts": {
      "verizon": [{"kind": "query_slug", "name": "vz_sales", "slug": "vz_sales_daily"}],
      "pokemon": [{"kind": "query_slug", "name": "pk_sales", "slug": "pk_sales_daily"}]
    }
  }
}
```

Rules enforced by `DatasetManagerConfig` at configuration time:

- **Context name**: must match `^[a-z][a-z0-9_-]{0,63}$` — lowercase, starts with a letter. A name that
  starts with a digit is rejected because vault paths read an all-digit segment as a list index.
- **Dataset names inside one context** must be unique. The same dataset name may appear in two contexts,
  and may repeat a name from the base `datasources`.

Contexts are validated and stored wherever the agent's `dataset_manager` toolkit spec already is, so they
can be edited from Agent Studio like `datasources`. Secret fields (`dsn`, `credentials`, `api_key`,
`access_token`) inside a context descriptor are vaulted and masked exactly like the same fields in
`datasources`.

### Activation request

`PATCH /api/v1/agents/chat/{agent_id}` takes two keys for dataset contexts:

| Key | Type | Meaning |
|---|---|---|
| `dataset_context` | string or `null` | Name of the context to activate. `null` clears the active context. |
| `query_slugs` | list, max 20 | Extra query slugs to add to the context catalog. Each item is an object `{"slug": ..., "name": ..., "description": ...}` or a bare string, which is read as `{"slug": <string>}`. |

A body with a tool key (`tools`, `mcp_servers`, `tool_config`) runs the tool branch as well (see Gotchas).
Each `query_slugs` item accepts `slug`, `name` and `description` only; an item with any other key is
rejected with `400`.

Validation of a `query_slugs` item:

- `slug`: 1 to 128 characters from `[\w.:-]`.
- `name` (optional): an identifier, `^[A-Za-z_][A-Za-z0-9_]{0,63}$`. When omitted, the dataset name is the
  slug with every character outside an identifier replaced by `_` (so `vz.extra` becomes `vz_extra`).
- `description` (optional): up to 500 characters.

### Session keys

The server keeps the state of each agent and user session under these keys:

| Key | Holds |
|---|---|
| `{agent}_dataset_manager` | default catalog (unchanged) |
| `{agent}_dataset_manager:{context}` | the `DatasetManager` of that context |
| `{agent}_dataset_context` | the name of the last activated context, or absent |
| `{agent}_dataset_manager_query_slugs`, `{agent}_dataset_manager:{context}_query_slugs` | the query slugs the user added to each catalog, as plain data |

Each context has its own catalog instance, and the agent's base datasets are not copied into it.

A `DatasetManager` is an in-memory object. A session storage that serializes sessions (Redis, for
example) does not persist it, so it is rebuilt from the profile on a later request, and the recorded
query slugs are added back. Uploaded files, non-`query_slug` datasources added through the dataset
endpoints, and activate/deactivate state are not recorded and do not survive that rebuild.

### Permissions

A `PATCH` whose body carries only `dataset_context` and/or `query_slugs` is authorized with the
`agent:chat` action. A body with a tool or MCP key (`tools`, `mcp_servers`, `tool_config`), an empty body
(the `refresh_data` branch), or a body with both dataset and tool keys is authorized with
`agent:configure`. The access check runs before the agent is resolved and before anything is written to the
session.

## Usage Examples

### Activate a context

```bash
curl -X PATCH http://<host>/api/v1/agents/chat/sales_agent \
  -H "Content-Type: application/json" \
  -d '{"dataset_context": "verizon"}'
```

Response (200):

```json
{
  "agent": "sales_agent",
  "dataset_context": "verizon",
  "datasets": ["vz_sales", "vz_stores"],
  "added_query_slugs": [],
  "skipped_query_slugs": [],
  "message": "Dataset context saved to session."
}
```

`datasets` lists the names registered in the context catalog. If a descriptor failed to register, it is
skipped and the others still activate, so compare `datasets` with what the dashboard expects.

### Activate a context and add query slugs

```bash
curl -X PATCH http://<host>/api/v1/agents/chat/sales_agent \
  -H "Content-Type: application/json" \
  -d '{"dataset_context": "verizon", "query_slugs": [{"slug": "vz.extra_kpi"}]}'
```

Response (200):

```json
{
  "agent": "sales_agent",
  "dataset_context": "verizon",
  "datasets": ["vz_sales", "vz_stores", "vz_extra_kpi"],
  "added_query_slugs": ["vz_extra_kpi"],
  "skipped_query_slugs": [],
  "message": "Dataset context saved to session."
}
```

### Add query slugs to the active context

Without `dataset_context`, the slugs go to the currently active context. With no active context they go to
the default catalog.

```bash
curl -X PATCH http://<host>/api/v1/agents/chat/sales_agent \
  -H "Content-Type: application/json" \
  -d '{"query_slugs": ["vz.extra_kpi"]}'
```

Re-sending a slug whose dataset name is already in the catalog is idempotent. The slug is reported under
`skipped_query_slugs` and nothing is overwritten:

```json
{
  "agent": "sales_agent",
  "dataset_context": "verizon",
  "datasets": ["vz_sales", "vz_stores", "vz_extra_kpi"],
  "added_query_slugs": [],
  "skipped_query_slugs": ["vz_extra_kpi"],
  "message": "Dataset context saved to session."
}
```

### Clear the active context

```bash
curl -X PATCH http://<host>/api/v1/agents/chat/sales_agent \
  -H "Content-Type: application/json" \
  -d '{"dataset_context": null}'
```

The session pointer is removed and the default catalog applies again. The context catalog stays in the
session, so re-activating the context keeps its extra slugs.

### Ask a question under a context

```bash
curl -X POST http://<host>/api/v1/agents/chat/sales_agent \
  -H "Content-Type: application/json" \
  -d '{"query": "Total sales by store last month", "session_id": "<dashboard-session-id>"}'
```

The turn answers from the active context. To name the context for one turn without changing the pointer,
send `dataset_context` in the `POST` body. The explicit value wins over the pointer. The key is consumed by
the server and is not forwarded to the agent:

```bash
curl -X POST http://<host>/api/v1/agents/chat/sales_agent \
  -H "Content-Type: application/json" \
  -d '{"query": "Total sales by store last month", "dataset_context": "pokemon", "session_id": "<dashboard-session-id>"}'
```

### Read the dataset endpoints for a context

```bash
curl "http://<host>/api/v1/agents/datasets/sales_agent?dataset_context=verizon"
```

With `?dataset_context=` the endpoint lists and mutates that context's catalog. Without the parameter it
uses the active context of the session, if there is one, and otherwise the default catalog.

## Data catalog authorization

`DatasetManagerConfig.data_catalog` is a declarative
[`CatalogGrant`](ref:parrot.datacatalog.models.CatalogGrant). When it is configured, the session-owned
[`DatasetManager`](ref:parrot.tools.dataset_manager.DatasetManager) builds its datasets by resolving the
current caller's catalog view and replaying those descriptors. The normal `datasources` and context profile
lists do not grant a path around that catalog view.

```yaml
dataset_manager:
  data_catalog:
    categories: [finance]
    products: [dashboard]
```

Add the active catalog rows first, then configure this grant. The catalog supplies `connection_env` at
runtime and never persists the DSN inside a descriptor. A fixed tenant entry shadows a global entry of the
same name; a caller with several FEAT-989 tenants receives tenant-prefixed names for tenant-bound entries.

This reverses the FEAT-535 assumption that a session has one readable tenant: catalog reads use the caller's
entire tenant set, while writes still require one tenant. FEAT-989 `RequestScope.tenants` is therefore a
prerequisite for server and session hydration. A request without a resolvable caller is public-only
(FEAT-228). A revoked entry stays in an existing session until that session ends. Declared `contexts` are
not loaded while `data_catalog` is configured. See
[Data Catalog](data-catalog.md) for the REST workflow, clearance policy, hard-cut migration, and
`TRUSTED_INTERNAL` restriction.

## Gotchas

- **One `session_id` per dashboard.** Conversation history is keyed by `session_id`, and the server does
  not separate history per context. A frontend that uses one `session_id` for two dashboards mixes their
  conversations even though their catalogs stay separate. Send a different `session_id` for each dashboard.
- **The active context belongs to the HTTP session, not to `session_id`.** `PATCH` does not read
  `session_id`. Two dashboards that share one HTTP session share the active context, so the last activation
  wins. A frontend with several dashboards open should send `dataset_context` on every `POST`.
- **Lazy registration.** Query slugs (`kind: query_slug`) register without fetching. The agent loads a
  dataset during a turn, as it does for slugs added with `POST /api/v1/agents/datasets/{agent_id}`.
  Other kinds go through the standard replay, and a `table` descriptor opens a connection to read its
  schema. That cost is paid every time the catalog is built, which with a serializing session storage can
  be every request. A `sql` descriptor runs its query when the catalog is built, so prefer `query_slug` in
  dashboard profiles.
- **Extra slugs are not checked at `PATCH` time.** A wrong slug is accepted and fails when the agent
  fetches the dataset. Check the `datasets` list in the response.
- **Stale profile.** A context catalog held in memory by a session is not rebuilt when the agent's
  configuration changes. A rebuilt catalog picks up the edited profile.
- **Tolerant registration.** A descriptor that fails validation is logged by name and skipped. The
  activation still returns 200 with a partial catalog, and an empty catalog is also a 200. A valid
  descriptor that failed to register is retried on later requests that reuse the catalog; an invalid one
  is not retried.
- **Stale pointer.** A session pointer that names a context the agent no longer declares is cleared, and
  the default catalog is used. This is not an error.
- **Dataset PBAC.** Chat turns, the `PATCH` context summary and the dataset endpoints run the same filter:
  it checks every registered dataset, loaded or not, and sets the denied ones aside from the session
  catalog, together with any composite that joins one. They come back once the policy allows them. If a
  configured policy raises or cannot be evaluated, the request is refused with `503`. Without a `DATASET`
  resource type in navigator-auth there is no dataset policy to apply.
- **Composite datasets.** A session catalog holds its own copy of a composite, which reads its components
  from that catalog and shares no joined rows with the agent or other sessions. Removing a component
  releases the cached rows of every composite that joins it.
- **Session REPL.** The request's copy of the Python REPL is bound to the request only. The agent's tool
  registry is not modified, so other callers of the shared agent keep using the agent's own data. A client
  that runs tools outside the request's task would also get the agent's own tool.
- **Dataset tools follow the bound catalog.** During a turn, including a human-in-the-loop resume, the
  agent's `dataset_*` tools and the Python REPL read the session catalog, for the default catalog as well
  as for a context. A resume reads the context recorded with the suspended turn it answers, unless the
  body names `dataset_context`.
- **User tool manager.** A request that carries the user's own `ToolManager` binds it to the shared agent and
  its primary LLM client for that request only (`parrot.tools.context_bound.local_attributes`). Other callers
  keep the agent's own tools. Telegram's `singleton_agent` mode binds the user's manager the same way.
- **Default catalog.** It receives the agent's datasets, filter definitions and loaded files. A context
  catalog receives none of them.
- **Access to the dataset endpoints.** They apply the agent's access policy and answer `403` to a denied
  caller.
- **Tool keys in the same body.** A `PATCH` that carries both dataset keys and tool keys is authorized with
  `agent:configure`, and the tool branch runs as well as the dataset branch. The dataset part is applied
  only if the tool part succeeds. Such a body may carry the other keys the tool branch reads.
- **Errors.** An undeclared context returns `404`. An invalid context name or an invalid `query_slugs`
  payload, or an unknown top-level key in a dataset-only body, returns `400`. A `PATCH` on an agent that is not a `PandasAgent` returns `400`. On `POST` the
  `dataset_context` key is dropped silently for agents that are not `PandasAgent`. Errors do not echo the
  submitted slugs or any credentials.

## Related

- [DatasetManager walkthrough](datasetmanager_design.md) — the catalog this feature switches
- [API endpoints](../server/API_ENDPOINTS.md) — HTTP reference
