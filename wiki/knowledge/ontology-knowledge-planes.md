---
title: Ontology knowledge planes
summary: Layered graph planes per owner, plane references to wiki/procedure/schema pages, and fail-closed governance reads.
---

# Ontology knowledge planes

## Purpose

Ontology knowledge planes let an ontology-backed agent split its knowledge across independently owned stores instead of keeping every team's and tenant's documents in one database. A base layer can declare shared planes owned by platform, operations, or data teams, and a domain or client layer can add its own tenant-scoped planes on top without copying or mutating the shared graph.

Three plane kinds are supported in the ontology YAML under `planes`:

| Kind | Backing store | Access | Purpose |
|---|---|---|---|
| `graph` | Registered ontology graph backend (`sqlite` by default) | Read-only or single `writable` plane | Layered vertex documents and edges composed by `FederatedGraphStore` |
| `wiki` | Built wikitoolkit store (including procedure planes, whose backing store is `wiki.db`) | Read-only | Hydrates graph documents that declare a `plane_ref` property |
| `schema` | Built schema plane directory (`schema.db`, read via `SchemaPlaneService.from_dir`) | Read-only | Hydrates graph documents referencing canonical or shorthand schema pages |

Planes layer seamlessly beneath the existing `GraphDocumentStore` and `OntologyTraversalStore` contracts: neither contract changes its method signatures, `TenantContext` carries no plane field, and an agent whose ontology declares no `planes` behaves identically to the single-store path. For governed agents (`OntologyAgent`), `PolicyCatalog` reads policies and knowledge through the federated store without changing its authorization model, while gaining optional `PlanePageResolver` hydration.

## Public API

- [`FederatedGraphStore`](ref:parrot.knowledge.ontology.federated_store) — layered `GraphDocumentStore` and `OntologyTraversalStore` over `graph` planes, plus `PlaneSkip`, `PlaneUnavailableError` and `PlaneReadOnlyError`.
- [`PlanePageResolver`](ref:parrot.knowledge.ontology.pages) — read-only hydrator for `plane_ref` properties across `wiki`, procedure and `schema` planes, returning `HydrationResult`.
- [`ExternalEndpointEdgeStore`](ref:parrot.knowledge.ontology.contracts) — opt-in backend capability (`create_edges_with_external_endpoints`) for writing cross-plane edges, alongside `create_ontology_graph_store("federated", ...)`.

Schema models (`PlaneDef`, `PropertyDef(type="plane_ref")`, `TraversalPattern.plane`, `OntologyDefinition.planes`, `MergedOntology.planes`) live in `parrot.knowledge.ontology.schema`, and layer merge/integrity checks live in `parrot.knowledge.ontology.merger`.

## Configuration & Parameters

### `planes` YAML reference (`PlaneDef`)

Each entry under `planes:<name>` validates as a `PlaneDef` (`extra="forbid"`). Setting any field that belongs to a different `kind` to a non-default value raises a validation error.

#### Common fields (all kinds)

| Field | Type | Default | Description |
|---|---|---|---|
| `kind` | `"graph" \| "wiki" \| "schema"` | required | Plane kind. |
| `owner` | `str` | required | Team or tenant that maintains the plane; included in skip warnings and error messages. |
| `required` | `bool` | `True` | When `True`, an unavailable plane raises `PlaneUnavailableError`. When `False`, non-strict reads skip it and record a `PlaneSkip`. |

#### `kind: graph` fields

| Field | Type | Default | Description |
|---|---|---|---|
| `backend` | `str` | `"sqlite"` | Backend name passed to `create_ontology_graph_store`. All graph planes of one agent must share the same `dialect`. |
| `options` | `dict[str, Any]` | `{}` | Static backend constructor kwargs. Never store secrets here; use absolute paths (relative paths resolve against the process working directory, which `import parrot` may change). |
| `options_env` | `dict[str, str]` | `{}` | Mapping of `<backend_option>: <ENV_VAR_NAME>`. Resolved at store construction via `resolve_setting`; a missing variable raises `ValueError` naming the variable. Keys may not appear in both `options` and `options_env`. |
| `tenant` | `str` | `"{tenant}"` | Tenant id template used to query this plane. `{tenant}` is the only allowed placeholder; shared planes use a literal such as `"shared"`. |
| `precedence` | `int` | `0` | Layer priority. Higher values shadow lower values; every graph plane in a merged ontology must have a distinct precedence. |
| `collections` | `list[str] \| None` | `None` | Vertex and edge collections owned by this plane. `None` means the plane owns **every** collection (see [Partial planes and `collections: None`](#partial-planes-and-collections-none)). |
| `writable` | `bool` | `False` | Whether write operations target this plane. At most one graph plane per merged ontology may set `writable: true`. |

#### `kind: wiki` fields

| Field | Type | Default | Description |
|---|---|---|---|
| `wiki` | `dict[str, Any]` | required | `WikiNamespaceConfig`-shaped mapping (`store`, `path`, `backend`, `database`, `credentials_env`, `vault`, `description`, `weight`, `overlay_prefixes`). Validated as `WikiNamespaceConfig` when `PlanePageResolver` is constructed; relative paths resolve against `base_dir`. Procedure planes are declared with `kind: wiki` pointing at the directory containing `wiki.db`. |

#### `kind: schema` fields

| Field | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Directory of the built schema plane (containing `schema.db`). Relative paths resolve against `base_dir`. |

### `TraversalPattern.plane` and `plane_ref` properties

- **`TraversalPattern.plane`** (`str | None = None`): pins a declared traversal pattern to one named `graph` plane. When `None`, `FederatedGraphStore.execute_pattern` tries graph planes from highest to lowest precedence and returns the first non-empty result. A later YAML layer may override `plane` on an existing pattern.
- **`PropertyDef.type: "plane_ref"`**: declares an entity property whose string value is `"<plane>::<reference>"`, pointing to a page in a declared `wiki` or `schema` plane.

### YAML merge and integrity rules

`OntologyMerger` carries `planes` across all three entry points (`merge`, `merge_definitions`, `merge_with_overlay`):

- **Add-only across layers**: a later layer may add new plane names, but redeclaring a plane name defined by an earlier layer raises `OntologyMergeError`. A client layer cannot repoint a base plane to another store.
- **Integrity checks** (`OntologyIntegrityError`):
  1. More than one graph plane has `writable: true`.
  2. Two graph planes declare the same `precedence`.
  3. An entity declares a `plane_ref` property when no `wiki` or `schema` plane exists.
  4. A `TraversalPattern.plane` names a plane that is not a declared `graph` plane.
  5. Any entry in a plane's `collections` is not a declared entity collection or relation `edge_collection`.

### Factory and constructor parameters

`create_ontology_graph_store("federated", ...)` lazily imports and constructs `FederatedGraphStore`:

| Parameter | Type | Default | Description |
|---|---|---|---|
| `planes` | `Mapping[str, PlaneDef]` | required | Merged plane definitions; only `kind == "graph"` entries are used. Raises `ValueError` if empty or if backends do not share one `dialect`. |
| `strict_collections` | `Collection[str]` | `()` | Collection names that always fail closed across every owning plane, even on optional planes. |
| `database_template` | `str \| None` | `None` | Optional template (e.g. `"{tenant}_ontology"`) used to derive the plane's database name from its mapped tenant. |
| `stores` | `Mapping[str, GraphDocumentStore] \| None` | `None` | Pre-built store instances keyed by plane name (primarily for tests); every store must implement both `GraphDocumentStore` and `OntologyTraversalStore`. |

When `OntologyAgent.configure()` loads a merged ontology:

- If any `graph` plane is declared, it builds `create_ontology_graph_store("federated", planes=merged.planes, strict_collections=strict_collections, database_template=manager._db_template)`. Passing `graph_options` to `OntologyAgent` alongside declared graph planes raises `ValueError`.
- `strict_collections` is derived from `merged.entities[governance.policy_entity].collection` plus `merged.entities[governance.principal.entity].collection` when `governance.principal` is configured — never hardcoded collection names.
- If any `wiki` or `schema` plane is declared, `OntologyAgent` constructs `PlanePageResolver(merged, base_dir=self.assets_dir)`, stores it on `self._ont_pages`, passes `pages=self._ont_pages` to `PolicyCatalog`, and closes it in `shutdown()`.

## Usage Examples

### Base and client layer YAML

```yaml
# base.ontology.yaml
name: company-base
version: "1.0"
planes:
  shared:
    kind: graph
    owner: platform
    options_env:
      root: PLANES_SHARED_ROOT
    tenant: shared
  handbook:
    kind: wiki
    owner: people-team
    wiki:
      store: /var/parrot/planes/handbook
  runbooks:
    kind: wiki
    owner: ops
    wiki:
      store: /var/parrot/planes/procedure
  catalog:
    kind: schema
    owner: data
    path: /var/parrot/planes/schema
entities:
  Knowledge:
    collection: knowledge
    key_field: id
    properties:
      - id: {type: string, required: true}
      - title: {type: string}
      - body: {type: string}
      - page: {type: plane_ref}    # graph value: "handbook::page:vacation-policy"
```

```yaml
# clients/acme.ontology.yaml
name: acme
version: "1.0"
extends: company-base
planes:
  acme:
    kind: graph
    owner: acme
    options:
      root: /var/parrot/planes/tenants
    precedence: 10
    writable: true
```

In a graph document of collection `knowledge`, leaving `body` absent or empty triggers hydration from the referenced plane:

```json
{
  "_id": "knowledge/vacation",
  "id": "vacation",
  "page": "handbook::page:vacation-policy"
}
```

References to procedure planes use the same `<plane>::<reference>` format (for example `"runbooks::proc:deploy-rollback"`). References to schema planes may use either the canonical page id (preferred, no extra lookup) or a schema shorthand (for example `"catalog::public.orders"`).

### Constructing a federated store and hydrating pages in Python

```python
from pathlib import Path

from parrot.knowledge.ontology.contracts import create_ontology_graph_store
from parrot.knowledge.ontology.merger import OntologyMerger
from parrot.knowledge.ontology.pages import PlanePageResolver
from parrot.knowledge.ontology.schema import TenantContext

merged = OntologyMerger().merge(
    [Path("base.ontology.yaml"), Path("clients/acme.ontology.yaml")]
)

# Governed ontologies make the policy and principal collections strict.
# The layers above declare no `governance` section, so this set stays empty for them.
strict_collections: set[str] = set()
governance = merged.governance
if governance is not None:
    strict_collections.add(merged.entities[governance.policy_entity].collection)
    if governance.principal is not None:
        strict_collections.add(merged.entities[governance.principal.entity].collection)

store = create_ontology_graph_store(
    "federated",
    planes=merged.planes,
    strict_collections=strict_collections,
    database_template="{tenant}_ontology",
)

ctx = TenantContext(
    tenant_id="acme",
    arango_db="acme_ontology",
    pgvector_schema="acme",
    ontology=merged,
)

# Layered reads: acme (precedence 10) shadows shared (precedence 0) by _id.
documents = await store.get_all_nodes(ctx, "knowledge")
skipped = store.last_skipped  # task-local list[PlaneSkip] for optional outages

# Scope a store handle to a single declared graph plane if needed.
shared_only = store.scoped("shared")

# Hydrate plane_ref documents across wiki, procedure, and schema planes.
resolver = PlanePageResolver(merged, base_dir=Path("/var/parrot/ontologies"))
try:
    knowledge_rows = await store.get_all_nodes(ctx, "knowledge")
    result = await resolver.hydrate(knowledge_rows)
    if result.degraded:
        # Handle incomplete page hydration explicitly (e.g. do not cache).
        ...
finally:
    await resolver.close()
```

## Layering, availability and hydration

### Precedence, shadowing, writes and edges

- **Whole-document shadowing by `_id`**: every vertex document is identified by its `_id` (`<collection>/<key>`) across all planes. When the same `_id` exists in multiple planes owning that collection, the highest-precedence plane wins whole — fields are never merged across planes.
- **Point reads (`get_document`, `get_document_by_id`)**: owning planes are consulted from highest to lowest precedence. Non-strict reads short-circuit on the first hit; strict reads query every owner first so an upper-layer hit cannot mask an outage on another owner.
- **Edges (`get_all_edges`, `edges_incident`)**: owning planes are unioned and deduplicated by `(_from, _to, kind)`, keeping the higher-precedence copy on conflict and ordering by `_id`.
- **Single writable plane**: `initialize_tenant`, `ensure_collection`, `upsert_nodes`, `upsert_document`, `insert_document`, `soft_delete_nodes`, `remove_document`, `create_edges` and `remove_edge_by_triple` route to the sole `writable: true` graph plane. If no plane is writable, or if the target collection is outside the writable plane's `collections`, the store raises `PlaneReadOnlyError`.
- **Patterns and dynamic queries (`execute_pattern`, `execute_query`)**: a single query never mixes rows from two planes. If `pattern.plane` is set, only that plane runs (unknown names raise `KeyError`); otherwise planes are tried top-down and the first non-empty result wins. Deterministic query errors (`TraversalPatternUnavailable`, `QueryValidationError`, `QueryDialectMismatch`) propagate unchanged rather than being treated as plane outages.

### Winner → filter → order → limit and two-pass read cost

Filtering or truncating per plane before resolving `_id` precedence would expose shadowed documents (if a higher-precedence replacement no longer matches the predicate) or drop true global top-N rows (if a higher-precedence plane lowers a document's sort score). To guarantee exact layered semantics without reimplementing backend SQL/JSON predicates in Python, `query_documents`, `find_by_field` and `search_by_name` run a **two-pass read**:

1. **Pass 1 (winner map)**: fetch each owning plane's complete active collection via `get_all_nodes`, with no filter and no limit.
2. **Pass 2 (backend predicates)**: run the backend's own predicate method on each surviving plane without the caller's `limit` — `limit=None` for `query_documents`, and `limit=max(1, active_row_count_for_that_plane)` for `find_by_field` and `search_by_name`.
3. **Winner filter, global order, final limit**: if an optional plane fails during pass 2, both its pass-1 rows and pass-2 candidates are discarded and the `_id -> (plane, document)` winner map is rebuilt from the remaining successful planes. Keep a candidate only when its `_id` is owned by that plane in the winner map, apply global ordering (`_id` by default, descending sort key with `_id` tie-breaker for `sort_desc`, or `(len(field), _id)` for `search_by_name`), and apply the caller's `limit` once at the end.

**Cost and consistency trade-off**: each filtered list call issues two reads per owning plane (`get_all_nodes` plus the predicate query) and is **not** a distributed snapshot across planes. This is deliberate for small-to-medium ontology collections so backend predicate parity and global top-N correctness are preserved.

### Tenant mapping per plane

Before invoking any plane's store, `FederatedGraphStore` derives a plane-specific `TenantContext`:

- `plane_tenant = plane.tenant.format(tenant=ctx.tenant_id)` (a shared plane with `tenant: shared` always queries `"shared"` regardless of the caller's tenant).
- When `database_template` is provided, the database field is set to `database_template.format(tenant=plane_tenant)`. Otherwise, the caller's `arango_db` is kept only when `plane_tenant == ctx.tenant_id` and cleared to `""` when the tenant differs — a caller's database name is never leaked to another tenant's plane.

| Backend | Physical isolation per plane |
|---|---|
| `sqlite` | `(plane.options["root"], <sha256(plane_tenant)>.sqlite)` |
| Server backend (e.g. future server graph store) | `(database derived from plane_tenant, graph for plane_tenant)` with credentials via `options_env` |

### Partial planes and `collections: None`

Leaving `collections` unset (`None`, the default) declares that the plane owns **every** collection in the ontology. If that plane does not actually contain a collection being queried, the backend error is treated as an **outage** — raising `PlaneUnavailableError` for a required plane or strict collection, or logging a skip for an optional plane.

Always declare an explicit `collections: [...]` list on partial planes (for example, a tenant overlay that only overrides `policies` and `knowledge`) so reads of other collections skip that plane cleanly without hitting missing-collection errors.

### Availability, strict collections and `last_skipped`

| Plane `required` | Collection in `strict_collections` | Failure behaviour |
|---|---|---|
| `True` | `False` | Raises `PlaneUnavailableError` (chained from the underlying exception) |
| `False` | `False` | Skips the plane, logs a warning with plane name and `owner` (never document contents), and appends a `PlaneSkip(name, owner, reason, detail, hint)` |
| `True` or `False` | `True` | **Always** raises `PlaneUnavailableError`; every owning plane is checked, including on point reads (`get_document`, `get_document_by_id`) |

- `PlaneSkip.reason` classifies the error as `"unbuilt"` (`FileNotFoundError`), `"invalid"` (`ValueError`), or `"unreachable"` (all other non-cancellation errors). `asyncio.CancelledError` always propagates.
- `store.last_skipped` reads a task-local `ContextVar`. A top-level read resets the list; nested reads within the same top-level call (such as `is_reachable` BFS) accumulate skip notes without erasing earlier ones; concurrent requests on a shared store never observe each other's skips.
- **Strict governance collections**: `OntologyAgent` derives `strict_collections` from `governance.policy_entity` and (when configured) `governance.principal.entity`. If a tenant plane that tightens a policy or updates a principal binding is down, falling back to the base plane would widen access, so the read fails closed. Session roles remain authoritative from the authenticated session; planes do not introduce graph roles or principal aliases.

### Cross-plane edge writes (`ExternalEndpointEdgeStore`) and federated BFS

An edge in the writable plane may connect endpoints living in another (read-only) plane:

- **Writes (`create_edges`)**: `FederatedGraphStore` validates every `_from` and `_to` id against the layered active-document view before any mutation (missing endpoints raise `ValueError`; unavailable endpoint owners follow the required/strict availability rule). Endpoints absent from the writable plane (including collections it does not own) are collected into `external_endpoint_ids`.
  - If `external_endpoint_ids` is empty, the writable store's ordinary `create_edges` is called.
  - Otherwise, the writable store must implement `ExternalEndpointEdgeStore` (otherwise `NotImplementedError` is raised before mutation), and `create_edges_with_external_endpoints(..., external_endpoint_ids=...)` is called once for the batch.
  - `SQLiteOntologyGraphStore` implements `ExternalEndpointEdgeStore` on top of the exact same single atomic transaction (`_create_edges_tx`) as `create_edges`, bypassing the local-existence check only for the explicitly verified `external_endpoint_ids` — no placeholder vertices are inserted and ordinary local writes keep full endpoint validation.
- **Traversal (`is_reachable`)**: always executes one federated breadth-first search over `edges_incident` combined with `get_document_by_id` to verify active nodes — even when only one plane owns the edge collection, because endpoints may live in another plane. It validates `direction` (`"outbound"`, `"inbound"`, `"any"`) and `max_depth` (`1..10`), tracks visited ids to terminate cycles, never counts zero-hop self-matches, and never lets a missing or soft-deleted node bridge a path.

### `plane_ref` hydration (wiki, procedure and schema)

`PlanePageResolver.hydrate(rows)` inspects copies of the input rows (never mutating caller dicts):

1. A row qualifies when its `_id` (`<collection>/<key>`) belongs to a collection whose entity declares at least one `plane_ref` property, that property holds a string value, and `row.get("body")` is absent or empty. Rows that already carry a non-empty `body` are left untouched.
2. The value is split on the first `::` via `split_namespaced_id`. A missing plane prefix or unknown plane name raises `PlaneUnavailableError`.
3. Backing stores are opened lazily (once per plane, protected by an `asyncio.Lock`) in read-only mode:
   - **`wiki` (including procedure planes)**: `open_namespace_store(name, cfg, base_dir=..., read_only=True)` → `store.get_page(ref, include_body=True)`.
   - **`schema`**: `SchemaPlaneService.from_dir(plane_dir, read_only=True)` → `service.store.get_page(ref, include_body=True)`. Canonical schema page ids are read directly without calling `lookup`. If `get_page` returns `None`, `service.lookup(ref)` is called solely to resolve a shorthand reference to `found.page_id`, and `service.store.get_page(found.page_id, include_body=True)` reads the existing stored rendered page (which already includes DDL, columns and relations; `LookupResult` is never re-rendered). An ambiguous list from `lookup` or a missing page is an error.
4. **Field projection and non-overwrite policy**: sets `title` (from `page.get("title")`), `body` (from `page.get("body") or page.get("summary")`), and `source` (set to the original `"<plane>::<reference>"` string). Any field that is already non-empty on the graph document is preserved. `Document.pageindex_tree_id` is independent and is neither read nor modified by hydration.
5. **Failure outcome (`HydrationResult`)**:
   - Required plane failure (including `FileNotFoundError`, `StalePlaneError`, missing page, or ambiguous schema lookup) raises `PlaneUnavailableError`.
   - Optional plane failure leaves content fields unchanged, sets `row["page_unavailable"] = True`, and returns `HydrationResult(rows=..., degraded=True)`.
   - A fully healthy batch returns `HydrationResult(rows=..., degraded=False)`.

### Optional-page behaviour: governed vs ungoverned paths

| Path | Consumer | Behaviour on unavailable page (including optional page plane) | Cache behaviour |
|---|---|---|---|
| **Governed turns** | `PolicyCatalog.knowledge` → `OntologyAgent.ontology_process` | `PlaneUnavailableError`, `result.degraded == True`, or any row with `page_unavailable=True` raises `PolicyGraphError` before field reduction and before tools are materialized; `OntologyAgent` returns `ContextEnvelope(state="tool_failed")`. | Governed turns do not use `OntologyCache`. |
| **Ungoverned RAG pipeline** | `OntologyRAGMixin._build_and_dispatch` | Optional page failure shows the unhydrated row with `page_unavailable=True`; a caught `PlaneUnavailableError` is logged and converted to `HydrationResult(rows=..., degraded=True)` so rows can still be rendered. | `OntologyCache.set` is **skipped** whenever `graph_degraded or hydration.degraded or page_unavailable`; a subsequent healthy turn caches normally. |

### Tenant policy override by `policy_id`

Because graph layers shadow whole documents by `_id`, a tenant plane overrides a shared base policy by reusing the same `policy_id` (and therefore the same `_id` in the policy collection). The tenant's policy replaces the base policy completely — including if it widens scope or rules — because the tenant plane owner is trusted. There is no base-policy lock in this release.

If a tenant plane instead writes a second policy for the same `operation_id` under a **different** `policy_id`, both documents remain active in the merged collection and `PolicyCatalog.authorized` raises `PolicyGraphError` for the duplicate operation, which denies the turn.

### Publication and cache invalidation

Each plane owner continues to build and publish its own store with its existing workflow. For the ungoverned RAG pipeline, `OntologyCache.build_key(tenant_id, user_id, pattern, resolved_entities)` carries **no plane component**, so cached `EnrichedContext` entries remain until TTL expiry or explicit invalidation:

1. After republishing a plane, publish to the existing Redis pub/sub channel `ontology:invalidate:<tenant>` (as the existing workers in `concept_catalog/worker.py` and `schema_overlay/worker.py` do).
   - For a tenant-specific plane, publish once for that tenant.
   - For a shared plane, publish **one `ontology:invalidate:<tenant>` message per affected tenant**.
2. **Host application obligation**: `OntologyCache.subscribe_invalidation(manager)` clears both `manager.invalidate(tenant_id)` and the tenant's Redis cache keys on each message, but **no non-test code starts it automatically**. The host application must launch `asyncio.create_task(cache.subscribe_invalidation(manager))` during startup if it uses `OntologyCache` with republished planes.

Governed `OntologyAgent` turns read policies and pages fresh per turn and do not read or write `OntologyCache`.

## Limits

- **Single dialect, `sqlite` today**: all `graph` planes of an agent must share one `dialect`; mixed-dialect federations are rejected at construction. Today graph planes run on `sqlite` — there is no PostgreSQL or SurrealDB ontology graph backend yet. When a server-side graph store is added later, it must allow one agent to hold a separate tenant context per plane (e.g. its own tenant plus `shared`) with per-plane credentials supplied through `options_env`.
- **No base-policy lock (deferred)**: a tenant plane reusing a `policy_id` can replace or loosen a base policy; a `global_only`-style lock is deferred to a future feature.
- **No per-plane invalidation channel (deferred)**: cache invalidation uses `ontology:invalidate:<tenant>` per tenant rather than a plane-scoped channel.
- **No tombstones (deferred)**: an upper graph plane can replace a lower-plane document by `_id`, but cannot hide or delete a lower-plane document without replacing it.
- **Single writable plane (deferred)**: at most one graph plane per agent may set `writable: true`; sharded writes across multiple planes are not supported.
- **No `FederatedWikiStore` composition for wiki planes (deferred)**: `PlanePageResolver` opens each wiki/procedure/schema plane read-only for lookup by id; cross-plane wiki search is not provided here.
- **No cross-plane pattern joins or distributed snapshots**: `execute_pattern` and `execute_query` execute on one plane at a time; the two-pass filtered read and cross-plane edge endpoint verification/insertion are ordinary sequential/concurrent reads, not a cross-plane transaction.
- **No per-plane authorization or layered vector stores**: plane visibility is determined by which YAML layers declare the plane (authorization stays in policies), and `pgvector_schema` remains a single schema per tenant.

## Related

- [Ontology governed operations](ontology-governed-operations.md) — declarative `governance`, `operations`, `PolicyCatalog` and per-turn tool grants that run on top of layered planes.
- [SQLite ontology instance store](ontology-sqlite-instance-store.md) — the `sqlite` backend, tenant file isolation, and validation limits used by graph planes today.
- [Ontology vocabulary store](ontology-vocabulary-store.md) — immutable RDF vocabulary snapshots (a separate store contract and registry from `FederatedGraphStore`).
- [Ontology backend programme](ontology-backend-programme.md) — plane-to-destination architecture and separation between vocabulary, instance and structural planes.
- [Ontology company agent](../bots/agents/ontology-agent.md) — reference governed agent setup.
