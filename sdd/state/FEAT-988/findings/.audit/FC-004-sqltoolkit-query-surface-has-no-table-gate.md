---
id: FC-004
query_id: Q005, Q006
type: read
intent: "SQLToolkit / PostgresToolkit tool surface: where a catalog gate and SQL table validation would sit, and which paths bypass execute_query."
executed_at: 2026-12-08T00:45:00Z
duration_ms: 0
parent_id: null
depth: 0
lane_id: FC-004
---

# FC-004 — `SQLToolkit.execute_query` checks only statement safety; neither `allowed_schemas` nor `tables` restricts the SQL it runs

## Summary

`execute_query` calls `_check_query_safety` (sqlglot AST: read-only / DDL / multi-statement / WHERE rules) and then
runs the query. It never checks which schemas or tables the SQL touches: `allowed_schemas` only scopes
`search_schema` and name resolution in `generate_query`. `validate_query` extracts tables with a regex and only
reports whether they are in the cache. `PostgresToolkit` adds CRUD tools that go through `_resolve_table`, which
enforces the `self.tables` whitelist only when `tables` is set, and `execute_sql`, a parameterized escape hatch.
The LLM-reachable surface that needs a catalog gate is therefore: `search_schema`, `describe_table`,
`generate_query`, `execute_query`, `explain_query`, `validate_query`, and in Postgres `select_rows`,
`insert_row`, `upsert_row`, `update_row`, `delete_row`, `execute_sql`, `reload_metadata`.

## Citations

- path: `packages/ai-parrot/src/parrot/bots/database/toolkits/sql.py`
  lines: 297-341
  symbol: `SQLToolkit.execute_query`
  excerpt: |
    safety_error = self._check_query_safety(query)
    if safety_error is not None:
        ...
        return QueryExecutionResponse(success=False, ..., error_message=f"Query blocked by safety policy: {safety_error}")
    ...
    data = await self._run_query(query, limit=limit, timeout=timeout)

- path: `packages/ai-parrot/src/parrot/bots/database/toolkits/sql.py`
  lines: 578-599
  symbol: `SQLToolkit._check_query_safety`
  excerpt: |
    from ....security import QueryValidator
    dialect = _SQLGLOT_DIALECT_MAP.get(self.database_type)
    result = QueryValidator.validate_sql_ast(sql, dialect=dialect, read_only=self.read_only)
    if not result.get("is_safe", False):
        return result.get("message", "Query rejected by validator")
    return None

- path: `packages/ai-parrot/src/parrot/bots/database/toolkits/sql.py`
  lines: 97-170
  symbol: `SQLToolkit.search_schema`
  excerpt: |
    target_schemas = [schema_name] if schema_name else self.allowed_schemas
    ...
    cache_hits = await self.cache_partition.search(target_schemas, search_term, ...)
    db_hits = await self._search_in_database(search_term, schema_name, limit)

- path: `packages/ai-parrot/src/parrot/bots/database/toolkits/sql.py`
  lines: 520-555
  symbol: `SQLToolkit.validate_query`
  excerpt: |
    from_pattern = r'(?:FROM|JOIN)\s+(?:"?(\w+)"?\.)?"?(\w+)"?'
    matches = re.findall(from_pattern, sql, re.IGNORECASE)
    ...
    meta = await self.cache_partition.get_table_metadata(schema, table_part)

- path: `packages/ai-parrot/src/parrot/bots/database/toolkits/sql.py`
  lines: 172-205
  symbol: `SQLToolkit.describe_table`
  excerpt: |
    async def describe_table(
    ...
    async def generate_query(

- path: `packages/ai-parrot/src/parrot/bots/database/toolkits/sql.py`
  lines: 384-400
  symbol: `SQLToolkit.explain_query`
  excerpt: |
    async def explain_query(self, query: str) -> str:
        """Run EXPLAIN ANALYZE on the given query and return the execution plan.

- path: `packages/ai-parrot/src/parrot/bots/database/toolkits/postgres.py`
  lines: 343-380
  symbol: `PostgresToolkit._resolve_table`
  excerpt: |
    # Whitelist check
    if self.tables:
        whitelist = {entry.lower().replace('"', '').replace(' ', '') for entry in self.tables}
        if full not in whitelist:
            raise ValueError(f"Table {full!r} is not in the allowed table list. ...")

- path: `packages/ai-parrot/src/parrot/bots/database/toolkits/postgres.py`
  lines: 829-902
  symbol: `PostgresToolkit.select_rows`
  excerpt: |
    schema, table_name, meta = self._resolve_table(table)
    ...
    async def execute_sql(self, sql: str, params: tuple[Any, ...] = (), conn=None, returning=True, single_row=False)

## Notes

- Data-catalog meaning: **seam and scope**. Decision 2 needs a real table extractor in front of `_run_query`:
  `_check_query_safety` is the natural place (it already parses with sqlglot through `QueryValidator`), reusing
  `physical_tables()` from `dataset_manager/sources/resolver.py` (seen in the brainstorm; not re-read here).
  The regex in `validate_query` is not a security boundary (misses subqueries, CTE aliases, quoted/catalog names).
- `explain_query` runs `EXPLAIN ANALYZE`, which executes the statement: it needs the same gate as
  `execute_query`.
- `_resolve_table` is an existing per-table whitelist for the CRUD path; a catalog can feed it by turning the
  resolved entries into the effective `tables` set per request (today `self.tables` is instance state, shared by
  all callers of a shared toolkit — a per-request view is needed).
- `execute_sql` is described as an escape hatch for code; whether it is exposed to the LLM depends on
  `exclude_tools` computed in `PostgresToolkit.__init__` (lines 75-96, not read in full).
- Non-SQL toolkits (`InfluxDBToolkit`, `ElasticToolkit`, `DocumentDBToolkit`) implement their own
  `execute_query`; sqlglot table extraction does not apply to Flux / DSL / MQL. The hard cut needs a per-backend
  answer (catalog entry = measurement / index / collection) or an explicit exclusion.
