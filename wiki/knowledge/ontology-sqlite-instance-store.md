---
title: SQLite ontology instance store
summary: Backend de instancias SQLite, factory y contratos; distinto de snapshots RDF y GraphIndex.
---

# SQLite ontology instance store

## Purpose

`SQLiteOntologyGraphStore` is the **instance layer** of an ontology: concrete chapters,
policies, knowledge documents, sources, skills, employees and the typed relations between
them. It implements the backend-neutral `GraphDocumentStore` and
`OntologyTraversalStore` contracts with `dialect = "sqlite"`, one file per tenant, and
no connection at import or construction time.

Use it when an agent needs transactional graph instances and declared read-only
traversals on a local, tenant-isolated SQLite file. It is not the vocabulary plane and
it is not a general SQL execution service:

| Store | What it holds | What it is for |
|---|---|---|
| `SQLiteOntologyGraphStore` (this page) | Tenant instance documents and edges, JSON bodies, declared SQLite patterns | Governed operational knowledge, policies and graph traversals |
| [`SnapshotOntologyStore`](ontology-vocabulary-store.md) | Immutable, versioned RDF vocabularies: concept IRIs, labels and hierarchies | `resolve` / `expand` of vocabulary terms; read-only snapshots |
| [GraphIndex `SQLitePersistence`](graphindex.md) | `UniversalNode` / `UniversalEdge`, code/document/skill extraction, communities and optional embeddings | Structural code/document indexing and retrieval |

The vocabulary store answers “what does this concept mean?”. The instance store answers
“what does this tenant's graph say, and which declared operation may run?”. GraphIndex
indexes source material; it does not execute these ontology policies. These planes are
complementary and none of them replaces another.

The SQLite backend does not import or connect to ArangoDB. `TenantContext.arango_db`
remains mandatory for compatibility, but the store never reads it: `ctx.tenant_id` and
`ctx.ontology` are the only context values involved in I/O.

### Backend contracts and factory

`create_ontology_graph_store("sqlite", root=...)` returns a
`SQLiteOntologyGraphStore`. The lazy built-in branch is used only when no factory was
registered under `"sqlite"`, so an explicitly registered backend keeps precedence. The
global default backend is not changed.

The store implements every `GraphDocumentStore` and `OntologyTraversalStore` method:

- Tenant lifecycle: `initialize_tenant`, `ensure_collection`.
- Node writes/reads: `upsert_nodes`, `upsert_document`, `insert_document`,
  `soft_delete_nodes`, `remove_document`, `get_document`, `get_all_nodes`,
  `query_documents`.
- Edge administration: `create_edges`, `get_all_edges`, `edges_incident`,
  `remove_edge_by_triple`.
- Traversal: `is_reachable`, `get_document_by_id`, `find_by_field`, `search_by_name`,
  `execute_pattern`, `execute_query`.

`UpsertResult` lives in `parrot.knowledge.ontology.contracts`; `graph_store.py`
re-exports the same class, so the historical import path remains valid. Batch upserts
return inserted, updated and unchanged counts.

## Public API

- [API](ref:parrot.knowledge.ontology.sqlite_store) — `SQLiteOntologyGraphStore`, its
  SQLite dialect implementation, validation limits and query handling. The
  `GraphDocumentStore`, `OntologyTraversalStore`, `DynamicQuery` and `UpsertResult`
  types come from `parrot.knowledge.ontology.contracts`; tenant and traversal models
  come from `parrot.knowledge.ontology.schema`.

## Configuration & Parameters

### Constructor and factory

| Parameter | Meaning |
|---|---|
| `root` | Directory that holds tenant files. Accepted as `Path` or string. It is stored, not opened. |
| `backend="sqlite"` | Factory selector passed to `create_ontology_graph_store`; any extra keyword is forwarded to the constructor. |

There is no environment variable, DSN, credential, connection pool or `close()` method
for this store. Every public operation opens and closes its own `aiosqlite` connection.
Read-write connections enable `foreign_keys=ON`, `journal_mode=WAL` and
`busy_timeout=5000`; dynamic reads additionally open `mode=ro` and set `query_only=ON`.

`TenantContext` still requires `tenant_id`, `arango_db`, `pgvector_schema` and
`ontology`, because it is shared with the Arango path. Only `tenant_id` and the declared
`ctx.ontology.traversal_patterns` are used by this backend.

### Tenant files and isolation

- A tenant file is `root/<sha256(tenant_id UTF-8)>.sqlite`. The metadata table preserves
  the original tenant id and `schema_version` (`"1"`).
- Empty or whitespace tenant ids, a symlink root, a symlink tenant file, a resolved path
  that escapes the root, and unknown schema versions are rejected with `ValueError`.
- Tenants may use the same collection names and document keys without seeing each
  other's data. Reopening the same root and tenant recovers committed state.
- `_metadata` records `schema_version` and `tenant_id`. Physical tables are private:
  `_collections`, `_documents`, `_edges` and `_metadata`.
- JSON documents retain `_key`, `_id = "collection/key"`, `_active`, and, for edges,
  `_from`, `_to` and `kind`. Caller payloads cannot override these reserved fields.
- Public reads use the `documents` and `edges` views. Both exclude soft-deleted rows
  and edges whose stored active flag is false. Physical edge administration methods
  exist for reconciliation and return stored `_active` values.

### Write and transaction semantics

- One write or batch is one transaction. Any exception or cancellation rolls the
  whole batch back, including node writes with their incident edges.
- `upsert_nodes` merges new properties into existing JSON, reactivates soft-deleted
  rows, and counts inserted/updated/unchanged rows. An identical active payload is
  unchanged.
- `upsert_document` follows the same merge/reactivation rules by `_key`.
  `insert_document` rejects a duplicate `_key`; it never overwrites.
- `soft_delete_nodes` only hides nodes. Reads and traversals ignore them until an
  upsert reactivates them.
- `remove_document` physically deletes the document and all incident edges in the
  same transaction.
- `create_edges` deduplicates by `(collection, _from, _to, kind)`, returns only the
  number inserted, and rejects endpoints that do not exist. `remove_edge_by_triple`
  deletes only the exact triple.

### Declared patterns and dynamic SQL

`execute_pattern` requires `pattern.query_templates["sqlite"]`. The legacy AQL
`query_template` is never executed by this backend. A missing SQLite template raises
`TraversalPatternUnavailable`. The SQL of a declared pattern is validated by the same
read-only validator as a dynamic query.

`execute_query` requires a `DynamicQuery` with `dialect="sqlite"`; another dialect
raises `QueryDialectMismatch`. The supported read surface is deliberately small:

| Admitted | Rejected |
|---|---|
| One `SELECT` or `UNION` | Any write or DDL statement, multiple statements |
| Non-recursive `WITH` and CTE aliases declared in scope | Recursive CTEs, including indirect cycles |
| `documents` / `edges` views and declared CTE aliases | Physical tables, system tables, qualified/computed tables |
| `json_extract`, `json_extract_scalar`, `lower`, `upper`, `length`, `coalesce`, `cast`, `count`, `sum`, `avg`, `min`, `max` | Any other function, `load_extension`, PRAGMA, ATTACH/DETACH, file references |
| Comparisons, booleans, `IN`, `BETWEEN`, `LIKE`, grouping, ordering, limits and placeholders | AQL and any statement or expression outside the allowed AST |

Validation walks the parsed AST; it is not a keyword or regular-expression filter.
The query runs on a read-only `query_only` connection and has hard limits:

- At most **1000 rows**. Exceeding the cap raises `QueryValidationError`; there is no
  silent truncation and no partial result.
- At most **2 seconds**. A SQLite progress handler interrupts the statement and surfaces
  `QueryValidationError`. The next query can run normally after either failure.
- Cancellation is propagated as `asyncio.CancelledError`; it is not converted into a
  business result.
- Internal recursive traversal (`is_reachable`) is the only recursive SQL path. It is
  parameterized, cycle-safe, directional (`outbound`, `inbound`, `any`) and accepts
  `max_depth` only in the range 1–10. Zero-hop matches do not count as a relation.

### Collection binds and result shapes

`collection_binds` are **values, not table names to interpolate**. Keys may be written
`@Name` or `Name`; both normalize to the placeholder `:collection_Name`. Names must be
plain identifiers and the target must be a plain collection identifier. Different
spellings that normalize to the same bind with different targets are rejected. Only
the validated placeholder is replaced; `bind_vars` remain bound parameters and must not
collide with the generated names.

For a dynamic projection:

- A single column named `document` is JSON-decoded into a document mapping.
- Any other projection returns one mapping per row keyed by the selected column names.

`query_documents`, `find_by_field` and `search_by_name` always validate collection,
field, sort and limit names. Values are parameterized, filters are ANDed equality
filters, and results have stable ordering. In `search_by_name`, `%` and `_` in the
needle are literal characters, not wildcards.

### Error summary

| Error | Typical cause |
|---|---|
| `ValueError` | Empty tenant, symlink/path escape, unknown schema version, invalid identifier/limit/depth, unknown or wrongly typed collection, duplicate insert, missing edge endpoint, invalid document id |
| `TraversalPatternUnavailable` | The pattern has no `query_templates["sqlite"]` entry |
| `QueryDialectMismatch` | `DynamicQuery.dialect` differs from `"sqlite"` |
| `QueryValidationError` | Unsafe/unsupported SQL, more than 1000 rows, 2-second deadline exceeded |
| `asyncio.CancelledError` | Caller cancellation; propagate, do not swallow |

## Usage Examples

This example is runnable from the repository root with the packages on `PYTHONPATH`.
It uses the committed company ontology only to obtain a valid `TenantContext`; the
store itself is independent of that example and opens no Arango, PostgreSQL or
network connection.

```python
import asyncio
import sys
from pathlib import Path

# Capture cwd before importing parrot: navconfig's settings bootstrap may
# chdir() to the main checkout. Resolving paths first keeps the example in
# the checkout where it was started.
REPO_ROOT = Path.cwd()
sys.path.insert(0, str(REPO_ROOT / "packages/ai-parrot/src"))
sys.path.insert(0, str(REPO_ROOT / "packages/ai-parrot-tools/src"))
sys.path.insert(0, str(REPO_ROOT / "agents"))

from parrot.auth.permission import PermissionContext, UserSession
from parrot.knowledge.ontology.contracts import (
    DynamicQuery,
    create_ontology_graph_store,
)
from parrot.knowledge.ontology.tenant import TenantOntologyManager
from parrot.tools.ambient_context import (
    bind_ambient_permission_context,
    scoped_permission_context,
)

ROOT = REPO_ROOT / "artifacts/ontology-agent"
TENANT = "demo-company"


@scoped_permission_context
async def main() -> None:
    # The store does not authorize; this is the authenticated principal that an
    # agent/executor would carry into policy checks. Nothing comes from a prompt.
    bind_ambient_permission_context(
        PermissionContext(
            session=UserSession(
                user_id="user-e001",
                tenant_id=TENANT,
                roles=frozenset({"employee", "finance_reader"}),
            ),
            channel="api",
        )
    )

    manager = TenantOntologyManager(
        ontology_dir=REPO_ROOT / "agents/ontology_agent",
        base_file="company.ontology.yaml",
        domains_dir="__no_domains__",
        clients_dir="__no_clients__",
    )
    ctx = manager.resolve(TENANT)

    store = create_ontology_graph_store("sqlite", root=ROOT)
    await store.initialize_tenant(ctx)          # idempotent
    await store.ensure_collection(ctx, "people")
    await store.ensure_collection(ctx, "works_with", edge=True)

    result = await store.upsert_nodes(
        ctx,
        "people",
        [{"slug": "alex", "name": "Alex Demo"}, {"slug": "sam", "name": "Sam Demo"}],
        "slug",
    )
    assert (result.inserted, result.updated, result.unchanged) == (2, 0, 0)
    await store.create_edges(
        ctx,
        "works_with",
        [{"_from": "people/alex", "_to": "people/sam", "kind": "works_with"}],
    )

    assert await store.is_reachable(
        ctx, "people/alex", "people/sam", edge_collection="works_with", max_depth=2
    )
    alex = await store.get_document(ctx, "people", "alex")
    assert alex["_id"] == "people/alex" and alex["_active"] is True

    rows = await store.execute_query(
        ctx,
        DynamicQuery(
            dialect="sqlite",
            text=(
                "SELECT document FROM documents "
                "WHERE collection = :collection_people ORDER BY _id LIMIT 10"
            ),
            collection_binds={"people": "people"},
        ),
    )
    assert [row["name"] for row in rows] == ["Alex Demo", "Sam Demo"]

    # A pattern without a sqlite entry fails closed; AQL is never substituted.
    # await store.execute_pattern(ctx, aql_only_pattern, {})


asyncio.run(main())
```

For the company example, `bootstrap_company_graph(store, ctx, assets_dir)` performs the
equivalent `initialize_tenant` / `ensure_collection` / seed sequence and publishes its
own `ready` marker only after every asset validates and every write succeeds. Do not
seed a production tenant by hand unless you intend to own that lifecycle.

## Gotchas

- **Isolated SQLite is not a connected source fallback.** A missing or uninitialized
  tenant fails. The agent never substitutes demo data when PostgreSQL or Jira is
  unavailable in connected mode.
- **The store performs no authorization.** It executes the operations its caller
  already authorized. The policy executor must validate identity, policy, arguments
  and allowlist before any tool call, exactly as the company example does.
- **No free SQL from an LLM.** `execute_query` is a bounded administrative/read API,
  not a user prompt surface. The company example does not expose it to the model.
- **Writes need a new database for a different seed revision.** The company bootstrap
  checksum covers seed, finance fixture, ontology, skill texts and administrative
  schema. Replaying the same checksum is idempotent; changing revision or checksum
  while a `ready` state exists raises `ValueError`. Stop the agent and use a new
  tenant database rather than overwriting the existing one.
- **Soft delete and physical delete differ.** `soft_delete_nodes` hides documents and
  incident edges from views; `remove_document` removes rows. Reconciliation helpers
  can still see physical edge rows.
- **Limits are hard failures.** 1001 rows, a query past the 2-second deadline or a
  cancelled task must not be interpreted as a shorter answer.
- **No hot policy administration and no live-to-demo fallback.** These are explicit
  non-goals of this feature, as are a second PostgreSQL ontology graph backend and
  automatic multi-chapter execution.

## Related

- [Ontology company agent](../bots/agents/ontology-agent.md) — the four-chapter agent
  that seeds and executes policies on this store.
- [Ontology vocabulary store](ontology-vocabulary-store.md) — the RDF vocabulary
  plane, PostgreSQL publisher and read-only SQLite snapshots.
- [GraphIndex](graphindex.md) — structural code/document/skill indexing; a different
  SQLite schema and retrieval purpose.
- [Ontology backend programme](ontology-backend-programme.md) — the plane-to-destination
  map and the separation between vocabulary, instance and structural planes.
- [Ontologic RAG](../architecture/09-ontologic-rag.md) — the router/mixin pipeline
  consumed by the example agent.
- [FEAT-998 specification](https://github.com/phenobarbital/ai-parrot/blob/f06228e64074604ee925a1e74fba9efb24721a0e/sdd/specs/ontology-agent.spec.md)
  — approved scope, module contracts and acceptance criteria.
- [`sqlite_store.py`](https://github.com/phenobarbital/ai-parrot/blob/f06228e64074604ee925a1e74fba9efb24721a0e/packages/ai-parrot/src/parrot/knowledge/ontology/sqlite_store.py)
  and [`sqlite_validation.py`](https://github.com/phenobarbital/ai-parrot/blob/f06228e64074604ee925a1e74fba9efb24721a0e/packages/ai-parrot/src/parrot/knowledge/ontology/sqlite_validation.py)
  — implementation at the documented revision.
- [SQLite store tests](https://github.com/phenobarbital/ai-parrot/blob/f06228e64074604ee925a1e74fba9efb24721a0e/packages/ai-parrot/tests/knowledge/ontology/test_sqlite_store.py)
  — executable examples of limits, isolation, CRUD and failure behavior.