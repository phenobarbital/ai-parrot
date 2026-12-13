---
title: Graph Database Toolkit
summary: Discover SQL tables and evidenced joins, then validate and execute governed read queries.
---

# Graph Database Toolkit

## Purpose

The Graph Database Toolkit lets an agent answer database questions through a governed schema graph for
PostgreSQL or BigQuery. A host builds the graph explicitly into a SQLite catalog (`SchemaStore`). At run time
the agent discovers authorized tables and evidenced join paths, then validates and executes bounded read
queries. Identity, grants, credentials and limits always come from the host, never from the question.

It ships with the existing dependencies of `ai-parrot` (the runtime and service) and `ai-parrot-tools`
(the toolkit); engine access uses the drivers you already install for PostgreSQL or BigQuery.

## Public API

- [`GraphDatabaseToolkit`](ref:parrot_tools.graph_database) — the five agent tools.
- [`DatabaseAgent(graph_runtime=...)`](ref:parrot.bots.database.agent) — agent graph mode.
- [`GraphQueryRuntime`](ref:parrot.knowledge.wiki.schema.graph_runtime) — retrieval, validation and execution.
- [`DatabaseGraphService`](ref:parrot.knowledge.wiki.schema.graph_service) — host-only build and refresh.
- [`GraphEnricher`](ref:parrot.knowledge.wiki.schema.graph_enrichment) — categories, relation inference, communities.
- [`migrate_schema_graph`](ref:parrot.knowledge.wiki.schema.graph_migration) — host-only catalog migration.
- [Graph models](ref:parrot.knowledge.wiki.schema.graph_models) — connection, limit, grant and result models.
- [Engine adapters](ref:parrot.knowledge.wiki.schema.graph_adapters) — PostgreSQL and BigQuery scan and execution.

### The five tools

| Tool | Does |
|---|---|
| `graphdb_search_tables` | Finds authorized tables for a question; asks for clarification when the connection is ambiguous. |
| `graphdb_describe_table` | Describes the visible columns of one table, without per-column permission flags. It samples no rows. |
| `graphdb_plan_join` | Returns evidenced join paths between tables. Ambiguous paths are not presented as executable. |
| `graphdb_validate_query` | Validates SQL without executing it. The report never authorizes a later execution. |
| `graphdb_execute_query` | Revalidates, then runs one bounded read. |

## Configuration & Parameters

### Connection and identity (`ConnectionSpec`)

| Field | Meaning |
|---|---|
| `connection_id` | Stable name of the connection; part of every table identity. |
| `driver` | `"pg"` or `"bigquery"`. |
| `database` | Database name, or BigQuery project. |
| `schemas` | Non-empty tuple of schemas (BigQuery datasets). |
| `credentials_env` | Name of the environment variable holding the credentials. Never the secret itself. |
| `generation` | Host-managed generation; queries must carry the generation they were planned against. |
| `billing_project`, `location` | Required for BigQuery, together with `GraphLimits.max_bytes_billed`. |

### Budgets (`GraphLimits`)

Every limit is required and positive: `max_tables`, `max_columns_per_table`, `max_candidates_per_table`,
`max_context_tables`, `max_hops`, `max_context_chars`, `max_rows`, `max_result_bytes`, `timeout_seconds`,
`max_concurrency`, `max_llm_calls`, `max_llm_output_tokens`, and `max_bytes_billed` for BigQuery.
Retrieval can return `empty` with `truncated=True`, or fail with `catalog_limit_exceeded`, when the authorized
graph does not fit.

### Grants (`GraphAccess`, `ColumnGrant`)

`GraphAccess` carries `subject_id`, `policy_revision` (a string), `connection_ids`, `table_grants` and
`allowed_functions`. `table_grants` maps an encoded table id (`encode_table_id`) to encoded column ids
(`encode_column_id`) to a `ColumnGrant`:

- `project` — the column may appear in the result.
- `use` — the column may be used outside the result: joins, filters, grouping, ordering.
- `sample` — reserved. Graph builds do not sample in this version, so this grant has no effect yet.

Unknown means denied. `allowed_functions` uses the names the engine dialect renders (for PostgreSQL,
`current_timestamp`, not `now`). Retrieval filters by grants before applying caps, and shows stored
descriptions only when the caller can project every column involved.

### Sampling

Graph builds and refreshes are metadata-only: they never read rows. `build` and `refresh` reject
`SamplePolicy(enabled=True, ...)` with `sampling_denied` before any database or LLM call, so pass
`SamplePolicy(enabled=False, ...)`. No agent tool can enable sampling, and both demos keep it off.

### Taxonomy, inference and communities

`Taxonomy` is versioned and lists the categories, with `fuzzy_threshold` (85.0), `relation_threshold` (0.80) and
`ambiguity_margin` (0.15). Relations come from declared keys, or are inferred from keys, names, types and
comments. Only declared relations and inferred relations in state `eligible` can back a join. Communities are a
deterministic projection of eligible relations. Without an LLM client (`client=None`) the build records
`failures["enrichment"] == "llm_unavailable"` and continues.

### Migrating a legacy schema catalog

`migrate_schema_graph(store, mapping, backup_path=...)` is host-only and never exposed as a tool. It needs:

- an existing catalog;
- `mapping` naming exactly the unowned legacy origins, each with its `ConnectionSpec`;
- a `backup_path` that does not exist yet.

It writes a consistent SQLite backup before changing anything, applies the migration in one transaction, and
removes stored samples. Rerunning a completed mapping with its original backup is idempotent. Migrated origins
reject legacy writes and have no graph until you run an explicit build; the report lists tables in
`rebuild_required` and `failures`. A first build over unmigrated legacy metadata of the same name fails with `migration_required`.
Nothing is repaired implicitly. To roll back, stop every writer and restore the
backup file over the catalog.

## Usage Examples

The host loads the policy values (`connection`, `limits`, `taxonomy`, `access`) from its own configuration.

### Build the graph (host only)

```python
from parrot.knowledge.wiki.schema.graph_enrichment import GraphEnricher
from parrot.knowledge.wiki.schema.graph_models import SamplePolicy
from parrot.knowledge.wiki.schema.graph_service import DatabaseGraphService
from parrot.knowledge.wiki.schema.store import SchemaStore

store = SchemaStore(store_path)
enricher = GraphEnricher(taxonomy, limits, client=None, model=None)
service = DatabaseGraphService(store, (connection,), limits, enricher)
sampling = SamplePolicy(enabled=False, max_rows=limits.max_rows, max_bytes=limits.max_result_bytes)

report = await service.build(connection.connection_id, sample_policy=sampling, access=access)
# After schema changes, refresh explicitly (optionally for some tables only):
report = await service.refresh(connection.connection_id, sample_policy=sampling, access=access)
await service.close()
```

`build` and `refresh` need a subject, a policy revision and the connection in `access.connection_ids`.
Check `report.failures` before relying on the result.

### Retrieve, validate and execute

```python
from parrot.knowledge.wiki.schema.graph_models import QueryParameter, QueryRequest, RetrievalRequest
from parrot.knowledge.wiki.schema.graph_runtime import GraphQueryRuntime


async def access_provider():
    return access  # resolved by the host for the current subject


runtime = GraphQueryRuntime(store, (connection,), limits, access_provider)
context = await runtime.context(RetrievalRequest(question="modules and their groups"))

if context.status == "ready":
    request = QueryRequest(
        connection_id=context.connection_id,
        sql="SELECT m.module_slug FROM navigator.modules AS m WHERE m.module_slug = :slug",
        parameters=(QueryParameter(name="slug", type="string", value="mso_jobs"),),
        revision=context.revision,
        generation=context.generation,
    )
    report = await runtime.validate(request)
    if report.valid:
        result = await runtime.execute(request)  # revalidates before running
await runtime.close()
```

### Use it from an agent

```python
from parrot.bots.database import DatabaseAgent

agent = DatabaseAgent(name="graph-agent", graph_runtime=runtime)  # add your usual llm settings
await agent.configure()
try:
    response = await agent.ask("Which tables are related to modules?")
finally:
    await agent.cleanup()  # also closes the runtime
```

In graph mode:

- `graph_runtime` cannot be combined with `toolkits` or `schema_plane`.
- Only the five `graphdb_*` tools are registered.
- `ask()` forwards only an allowlist of options; others, such as `system_prompt`, `llm` or `tool_type`, are
  ignored with a warning. Retrieval from vector stores is disabled.
- Caller `context` and `database` text is added as escaped, untrusted information and grants nothing.
- A closed agent, including one whose `configure()` failed, cannot be configured again.

To register the tools on another agent, pass the toolkit: `GraphDatabaseToolkit(runtime)`.

### Demos

```bash
POSTGRES_GRAPH_CONFIG=/path/policy.json python -m examples.database.postgres_agent "your question"
NAVIGATOR_GRAPH_CONFIG=/path/policy.json python -m examples.database.navigator_graph_agent <module-slug>
```

Run them from `packages/ai-parrot`. The module headers document the policy file. The question or slug can also
come from `POSTGRES_GRAPH_QUESTION` or `NAVIGATOR_GRAPH_MODULE_SLUG`. They exit 0 when unconfigured and 1 when a
configured run fails. Neither demo has a simulated-client mode.

The Navigator demo asks who has explicit access to a module (every link of the access chain active, one row per
internal user) and lists active superusers separately as implicit access, using the operator-confirmed
`superuser_group_id`. A slug that exists in several program or client contexts requires clarification. The answer
is reported as verified only when the rescan had no blocking failures and the operator's `expected_people` appear
in it; that check counts names and does not separate the two lists.

## Gotchas

### Supported SQL

- One `SELECT` over schema-qualified base tables with scalar columns.
- Non-recursive CTEs, derived tables in `FROM`/`JOIN`, and scalar subqueries in the root projection only.
- Only `INNER` and `LEFT` joins, with an `ON` condition backed by an eligible relation.
- Rejected: set operations, `USING`, `NATURAL`, comma or cross joins, `LATERAL`, `UNNEST`, set-returning
  functions, and subqueries in predicates or `ORDER BY`.
- Alias column lists (`AS t(a, b)`) and star modifiers (`EXCEPT`, `REPLACE`, `RENAME`) are rejected.
- Parameters are `:name` only and must match the declared list. Values are never interpolated.
- Array, enum or user-defined, `json`/`jsonb`, `interval` and `inet` columns are denied.
- Lineage that cannot be resolved is denied (`unresolved_lineage`).

### Freshness

The graph never refreshes by itself. A request carries `revision` and `generation`; stale evidence or a changed
schema is rejected (`stale_context`, `schema_changed`). Run `refresh` and retrieve a new context.

A table or column comment edit counts as a schema change: governed queries on that table get `schema_changed`
until you run `refresh`, which also describes the table again. Snapshots built by an earlier version need one
`refresh` per connection after upgrading, and that refresh treats every table as changed. A targeted refresh
(`refresh` with `table_ids`) keeps the declared keys of the tables it rescans and records new ones whose target
table is already in the graph.

### Engines

- PostgreSQL declares enforced keys. BigQuery foreign keys are recorded as not enforced.
- A PostgreSQL adapter holds one database session and runs one query at a time. A query that arrives while
  another runs gets `capacity_exceeded` at once instead of waiting for its time budget.
- A PostgreSQL role without the privilege to read a referenced table gets `access_denied`.
- BigQuery execution does a dry run against `max_bytes_billed` first.
- A cancelled or timed-out BigQuery job whose final state cannot be confirmed raises `cancel_unconfirmed`, and
  the adapter stays unreconciled for that job. Do not assume it stopped.

### Errors

Failures raise `GraphError` with a stable code, for example `access_denied`, `projection_denied`,
`usage_denied`, `join_unverified`, `function_denied`, `invalid_parameter`, `unsupported_sql`,
`unsupported_source`, `capacity_exceeded`, `execution_timeout` or `adapter_closed`.

### What has and has not been tested

- The Navigator acceptance tests use synthetic rows over the documented table shapes; they are not a production
  validation and grant no access.
- CI runs the real-PostgreSQL connector contracts with `GRAPH_DATABASE_TEST_PG_DSN` and
  `GRAPH_DATABASE_REQUIRE_PG`; without them those cases skip.
- A check against a live Navigator database is a separate, operator-gated step.

## Related

- [Database Agent](database-agent.md) — the legacy toolkit-based mode.
- `packages/ai-parrot/examples/database/postgres_agent.py`
- `packages/ai-parrot/examples/database/navigator_graph_agent.py`
