---
title: Graph Database Toolkit
summary: Discover SQL tables and evidenced joins, then validate and execute governed read queries.
---

# Graph Database Toolkit

## Purpose

The Graph Database Toolkit enables agents to discover SQL tables and their relationships, validate queries, and execute governed read operations. It extends the existing `SchemaStore` with graph capabilities, providing a structured way to explore database schemas, infer relationships, and execute queries within defined access controls.

## Public API

- [`GraphDatabaseToolkit`](ref:parrot_tools.graph_database.GraphDatabaseToolkit) — Main toolkit exposing five governed tools for agents.
- [`GraphQueryRuntime`](ref:parrot.knowledge.wiki.schema.graph_runtime.GraphQueryRuntime) — Runtime for retrieval, validation, and execution.
- [`DatabaseGraphService`](ref:parrot.knowledge.wiki.schema.graph_service.DatabaseGraphService) — Host-only service for building and refreshing graph snapshots.
- [`GraphRetriever`](ref:parrot.knowledge.wiki.schema.graph_retrieval.GraphRetriever) — Authorized graph retrieval and context generation.
- [`GraphEnricher`](ref:parrot.knowledge.wiki.schema.graph_enrichment.GraphEnricher) — Ontology enrichment and relationship inference.
- [`PgGraphAdapter`](ref:parrot.knowledge.wiki.schema.graph_adapters.PgGraphAdapter) — PostgreSQL-specific adapter for scanning and execution.
- [`BigQueryGraphAdapter`](ref:parrot.knowledge.wiki.schema.graph_adapters.BigQueryGraphAdapter) — BigQuery-specific adapter for scanning and execution.

## Configuration & Parameters

### Host Configuration

The toolkit requires explicit host configuration for connections, limits, and access controls. Configuration is provided via a JSON policy file and environment variables.

#### Connection Specification (`ConnectionSpec`)

- `connection_id`: Unique identifier for the connection.
- `driver`: Either `"pg"` or `"bigquery"`.
- `database`: Name of the database (or project for BigQuery).
- `schema_name`: Schema name (or dataset for BigQuery).
- `credentials_env`: Environment variable name containing the database credentials.
- `generation`: Generation identifier for the connection.
- `billing_project`: (BigQuery only) Billing project identifier.
- `location`: (BigQuery only) Location identifier.

#### Graph Limits (`GraphLimits`)

- `max_tables`: Maximum number of tables to consider.
- `max_columns_per_table`: Maximum number of columns per table.
- `max_candidates_per_table`: Maximum number of candidate relationships per table.
- `max_context_tables`: Maximum number of tables in the context.
- `max_hops`: Maximum number of hops for relationship traversal.
- `max_context_chars`: Maximum number of characters in the context.
- `max_rows`: Maximum number of rows to return.
- `max_result_bytes`: Maximum number of bytes in the result.
- `timeout_seconds`: Maximum timeout for operations.
- `max_concurrency`: Maximum number of concurrent operations.
- `max_llm_calls`: Maximum number of LLM calls.
- `max_llm_output_tokens`: Maximum number of tokens in LLM output.
- `max_bytes_billed`: (BigQuery only) Maximum bytes billed.

#### Access Control (`GraphAccess`)

- `subject_id`: Subject identifier.
- `policy_revision`: Revision of the access policy.
- `connection_ids`: List of authorized connection identifiers.
- `table_grants`: Dictionary of table and column grants.
- `allowed_functions`: Set of allowed SQL functions.

### Environment Variables

- `POSTGRES_GRAPH_CONFIG`: Path to the host-owned JSON policy file for PostgreSQL.
- `NAVIGATOR_GRAPH_CONFIG`: Path to the host-owned JSON policy file for Navigator.
- `NAVIGATOR_GRAPH_MODULE_SLUG`: Module slug for the Navigator demo.

## Usage Examples

### Building a Graph Snapshot

```python
from parrot.knowledge.wiki.schema.graph_service import DatabaseGraphService
from parrot.knowledge.wiki.schema.graph_models import ConnectionSpec, GraphLimits, GraphAccess
from parrot.knowledge.wiki.schema.store import SchemaStore

# Initialize the store and service
store = SchemaStore("/path/to/schema.db")
connection = ConnectionSpec(
    connection_id="navigator",
    driver="pg",
    database="navigator",
    schema_name="public",
    credentials_env="NAVIGATOR_DSN",
    generation=1,
)
limits = GraphLimits(
    max_tables=100,
    max_columns_per_table=50,
    max_candidates_per_table=10,
    max_context_tables=20,
    max_hops=3,
    max_context_chars=10000,
    max_rows=1000,
    max_result_bytes=1000000,
    timeout_seconds=30,
    max_concurrency=5,
    max_llm_calls=3,
    max_llm_output_tokens=2000,
)
access = GraphAccess(
    subject_id="demo",
    policy_revision=1,
    connection_ids=["navigator"],
    table_grants={},
    allowed_functions=frozenset(["count", "sum", "avg"]),
)

# Build the graph snapshot
service = DatabaseGraphService(store, (connection,), limits, enricher)
report = await service.build("navigator", sample_policy=SamplePolicy(), access=access)
```

### Retrieving Authorized Context

```python
from parrot.knowledge.wiki.schema.graph_runtime import GraphQueryRuntime
from parrot.knowledge.wiki.schema.graph_models import RetrievalRequest

# Initialize the runtime
runtime = GraphQueryRuntime(store, (connection,), limits, access_provider)

# Retrieve context for a question
request = RetrievalRequest(question="Which tables are related to modules?")
context = await runtime.context(request)
```

### Validating and Executing a Query

```python
from parrot.knowledge.wiki.schema.graph_models import QueryRequest

# Validate a query
query = QueryRequest(
    connection_id="navigator",
    sql="SELECT * FROM modules WHERE slug = :slug",
    parameters=[QueryParameter(name="slug", type="string", value="mso_jobs")],
    revision=1,
    generation=1,
)
validation = await runtime.validate(query)

# Execute the query
result = await runtime.execute(query)
```

### Using the Toolkit in an Agent

```python
from parrot.bots.database import DatabaseAgent
from parrot_tools.graph_database import GraphDatabaseToolkit

# Initialize the agent with the graph runtime
agent = DatabaseAgent(
    name="GraphAgent",
    graph_runtime=runtime,
)

# Ask a question
response = await agent.ask("Which tables are related to modules?")
```

## Gotchas

### Drift and Freshness

- The graph snapshot is built explicitly and does not auto-refresh. Ensure you call `build` or `refresh` after schema changes.
- Validation and execution always check the current snapshot revision. Stale snapshots will cause validation failures.

### Unsupported SQL

- Only a subset of SQL is supported: single `SELECT` statements with explicit joins (`INNER`/`LEFT`), aggregates, and non-recursive CTEs.
- Predicate subqueries, set operations (`UNION`, `INTERSECT`, `EXCEPT`), and lateral joins are not supported.
- Functions outside the `allowed_functions` set are denied.

### Cancellation and Timeouts

- Query cancellation is not guaranteed to be immediate. Some operations may continue until the next checkpoint.
- Timeouts are enforced at the operation level, not per individual step.

### Sample Provenance

- Samples are metadata-only by default. Ensure you have the appropriate grants to project and sample columns.
- Sample data is not persisted and is generated on-demand.

### Live Test Limits

- The Navigator demo requires explicit configuration and credentials. It does not run in simulated mode.
- Live tests require the `GRAPH_DATABASE_TEST_PG_DSN` and `GRAPH_DATABASE_REQUIRE_PG` environment variables.

## Related

- [Database Agent](database-agent.md) — Overview of the Database Agent architecture.
- [PostgreSQL Agent Example](https://github.com/your-repo/ai-parrot/tree/main/packages/ai-parrot/examples/database/postgres_agent.py) — Example of using the PostgreSQL agent.
- [Navigator Graph Agent Example](https://github.com/your-repo/ai-parrot/tree/main/packages/ai-parrot/examples/database/navigator_graph_agent.py) — Example of using the Navigator graph agent.
