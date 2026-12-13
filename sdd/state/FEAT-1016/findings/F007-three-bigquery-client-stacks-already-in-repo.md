---
id: F007
query_id: Q023
type: grep
intent: "All non-test BigQuery client usage across packages: raw google.cloud.bigquery vs asyncdb 'bigquery' driver; existing load-job code."
executed_at: 2026-12-11T21:36:00Z
duration_ms: 0
parent_id: null
depth: 0
merged_from: [FC-009]
---

# F007 — The repo already has three BigQuery client stacks; the brainstorm's `BigQueryClientManager` would be a fourth

## Summary

Non-test BigQuery access exists in three independent forms. (1) Raw sync `google.cloud.bigquery.Client` +
`asyncio.to_thread`: only `BigQueryStore` (FC-008). (2) The `asyncdb` `"bigquery"` driver: `AsyncDB("bigquery",
params=...)` in `parrot/handlers/bots.py` (3 sites), `parrot/tools/databasequery/sources/bigquery.py`
(`BigQuerySource`, `sqlglot_dialect = "bigquery"`), `parrot/bots/database/toolkits/bigquery.py`, and
`parrot/interfaces/database.py` (BigQuery `insert` routed to the driver's `write()`; credentials resolved by
`get_default_credentials("bigquery")` from `BIGQUERY_CREDENTIALS[_PATH]` / `BIGQUERY_PROJECT_ID`). (3) A truly
async REST client: `BigQueryGraphAdapter` in `knowledge/wiki/schema/graph_adapters.py` drives BigQuery v2 through
`parrot.interfaces.google.GoogleClient` (aiogoogle) with per-call deadlines, host-generated job ids, job
cancellation on `close()`, `dryRun`, `queryParameters` and `maximumBytesBilled` — i.e. the cost guardrail,
parameterization and non-blocking execution the brainstorm lists as new kernel features already exist inside
the knowledge tree. No code in the repo calls `load_table_from_dataframe` directly (only via asyncdb `write`).

## Citations

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_adapters.py`
  lines: 667-706
  symbol: `BigQueryGraphAdapter`
  excerpt: |
    class BigQueryGraphAdapter:
        """Use GoogleClient BigQuery v2 calls with explicit job and result budgets."""
        if not connection.billing_project or not connection.location or limits.max_bytes_billed is None:
            raise GraphError("invalid_config", "BigQuery requires billing project, location, and byte budget.")
        ...
        from parrot.interfaces.google import GoogleClient
        self._client_instance = GoogleClient(credentials=credentials, scopes=[".../auth/bigquery"])

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_adapters.py`
  lines: 845-876
  symbol: `BigQueryGraphAdapter._call`
  excerpt: |
    call = self._client.execute_api_call("bigquery", api_name, method_chain, version="v2", **kwargs)
    return await asyncio.wait_for(call, timeout=self.limits.timeout_seconds)

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_adapters.py`
  lines: 1132-1138
  symbol: `BigQueryGraphAdapter`
  excerpt: |
    "dryRun": dry_run,
    ...
    "queryParameters": parameters,
    "maximumBytesBilled": str(self.limits.max_bytes_billed),

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_adapters.py`
  lines: 104-195
  symbol: `_normalize_sql`
  excerpt: |
    def _quote_identifier(value: str) -> str:                       # L104
    def _normalize_sql(request, dialect) -> tuple[exp.Select, ...]: # L132
    def _referenced_tables(...)                                      # L162

- path: `packages/ai-parrot/src/parrot/interfaces/database.py`
  lines: 301-309
  symbol: `insert`
  excerpt: |
    if driver == "bigquery":
        db = self.get_driver(driver, dsn=dsn)
        async with await db.connection() as conn:
            return await conn.write(table=f"{schema}.{table}" if schema else table, data=[data], **kwargs)

- path: `packages/ai-parrot/src/parrot/interfaces/database.py`
  lines: 560-572
  symbol: `get_default_credentials`
  excerpt: |
    if canonical == "bigquery":
        bigquery_creds_path = config.get("BIGQUERY_CREDENTIALS") or config.get("BIGQUERY_CREDENTIALS_PATH")
        creds = {"credentials": Path(bigquery_creds_path).resolve() if bigquery_creds_path else None,
                 "project_id": config.get("BIGQUERY_PROJECT_ID")}

- path: `packages/ai-parrot/src/parrot/tools/databasequery/sources/bigquery.py`
  lines: 55-110
  symbol: `BigQuerySource`
  excerpt: |
    @register_source("bigquery")
    class BigQuerySource(AbstractDatabaseSource):
        driver = "bigquery"
        sqlglot_dialect = "bigquery"
        ...
        project = _validate_bq_resource(project, "project")
        dataset = _validate_bq_resource(dataset, "dataset")
        db = self._get_db("bigquery", dsn, params or None)

- path: `packages/ai-parrot-server/src/parrot/handlers/bots.py`
  lines: 206-343
  symbol: `AsyncDB`
  excerpt: |
    L216 return AsyncDB("bigquery", params=params, force_closing=False)
    L288 return AsyncDB("bigquery", params=params)
    L343 return AsyncDB("bigquery", params=params, force_closing=False)

- path: `packages/ai-parrot/pyproject.toml`
  lines: 245-249
  symbol: `bigquery`
  excerpt: |
    bigquery = [
        "aiogoogle>=5.17,<6",
        "google-cloud-bigquery>=3.30.0",
    ]

## Notes

- `_validate_bq_resource` (project/dataset identifier validation) already exists in
  `tools/databasequery/sources/bigquery.py` — the brainstorm's tenant→dataset sanitizer should reuse or sit
  next to it, not introduce a second identifier rule.
- `interfaces/database.py` L305-309 calls `conn.write(table=..., data=[data])`, but the driver signature is
  `write(data, table_id=None, dataset_id=None, ...)` (FC-010): `table=` lands in `**kwargs` and `table_id` /
  `dataset_id` stay `None`. Looks like a latent bug on the existing BigQuery insert path; out of scope, noted
  for the ledger.
- The aiogoogle REST stack has no bulk-load (multipart/resumable upload) helper and no Arrow/Storage Read API,
  so it cannot serve load jobs or `to_arrow()` hydration; those two needs are the real gap. Queries, DDL,
  dry-run and cost limits are covered.
- The convention table (`.claude/rules/codebase-conventions.md`, "Reuse first") names `asyncdb` for "Database
  access and drivers"; the brainstorm never mentions asyncdb's BigQuery driver.
