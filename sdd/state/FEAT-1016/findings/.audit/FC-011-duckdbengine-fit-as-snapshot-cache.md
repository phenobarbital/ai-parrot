---
id: FC-011
query_id: Q025,Q026
type: read
intent: "DuckDBEngine API and existing DuckDB users: fitness as a snapshot cache."
executed_at: 2026-12-11T21:40:00Z
duration_ms: 0
parent_id: null
depth: 0
---

# FC-011 — `DuckDBEngine` is an Arrow-in / Arrow-out query engine with immutable registered tables; it is a snapshot reader, not a write-through cache

## Summary

`parrot/interfaces/duckdb_engine.py` (202 lines, FEAT-713) exposes `to_arrow(frame, ...)`,
`DuckDBEngine(threads=4, database=":memory:")`, `register(name, pa.Table, replace=True)`, `unregister`,
`registered()`, `execute(sql, frames, parameters) -> pa.Table`, `close()`. Long-lived tables are kept as
Python-side Arrow tables and re-registered on a fresh cursor for every call (cursor registrations are
connection-local). So: hydration from `job.to_arrow()` is a dict assignment (fits the brainstorm), reads are
off-loop and concurrency-bounded by a semaphore, and results come back as Arrow. But there is no
INSERT/UPDATE path into a registered table — the brainstorm's "local mutations perform write-through updates
into the in-memory DuckDB tables" means replacing the whole `pa.Table` per write (`pa.concat_tables` +
`register(replace=True)`), and DuckDB indexes/FTS cannot be built on registered Arrow views. Its only current
consumer is the accounting semantic runtime (`ai-parrot-semantic`); `tools/databasequery/sources/duckdb.py`
imports `duckdb` directly and does not use the engine.

## Citations

- path: `packages/ai-parrot/src/parrot/interfaces/duckdb_engine.py`
  lines: 1-10
  symbol: `DuckDBEngine`
  excerpt: |
    A reusable engine with no domain concept: one root connection, Arrow-registered frames and a fresh cursor
    per call, run off the event loop. ``duckdb`` is an optional extra (``ai-parrot[duckdb]``).
    ... The engine therefore keeps long-lived tables in Python and re-registers them,
    together with the per-call frames, on the fresh cursor of every call.

- path: `packages/ai-parrot/src/parrot/interfaces/duckdb_engine.py`
  lines: 33
  symbol: `to_arrow`
  excerpt: |
    def to_arrow(frame: Any, *, decimal_columns: tuple[str, ...] = (), allow_float: bool = False) -> "pa.Table":

- path: `packages/ai-parrot/src/parrot/interfaces/duckdb_engine.py`
  lines: 94-138
  symbol: `DuckDBEngine.register`
  excerpt: |
    require_extra("duckdb", "duckdb")
    import duckdb
    self._root = duckdb.connect(database=database)
    self._semaphore = asyncio.Semaphore(threads)
    self._tables: dict[str, "pa.Table"] = {}
    ...
    # Root registrations are invisible to cursors (Q1), so tables are re-registered per call.
    self._tables[name] = table

- path: `packages/ai-parrot/src/parrot/interfaces/duckdb_engine.py`
  lines: 153-196
  symbol: `DuckDBEngine._execute_sync`
  excerpt: |
    async def execute(...)                       # L153
    def _execute_sync(self, sql, frames, parameters) -> "pa.Table":   # L177
        cursor = self._root.cursor()             # L179
        cursor.register(name, table)             # L184, L186

- path: `packages/ai-parrot-semantic/src/parrot/semantic/accounting/toolkit.py`
  lines: 568
  symbol: `DuckDBEngine`
  excerpt: |
    self._engine = DuckDBEngine(threads=self._duckdb_threads)

- path: `packages/ai-parrot/src/parrot/tools/databasequery/sources/duckdb.py`
  lines: 136
  symbol: `duckdb`
  excerpt: |
    import duckdb

- path: `packages/ai-parrot/pyproject.toml`
  lines: 269-270
  symbol: `duckdb`
  excerpt: |
    # In-process DuckDB engine (parrot.interfaces.duckdb_engine)
    duckdb = ["duckdb>=1.0"]

## Notes

- Reuse verdict: the engine is reusable unchanged for the read side (snapshot = one `register()` per table;
  invalidation = `register(replace=True)`). The brainstorm's `DuckDBSnapshotCache` reduces to a thin
  per-tenant wrapper: `{generation, {table: pa.Table}}` + TTL check + `engine.register`. No change to
  `duckdb_engine.py` is required.
- Not covered by the engine: SQL transpilation `bqsql → duckdb` (sqlglot; `SQLGLOT_DIALECT_MAP` in
  `knowledge/common/sql_dialects.py` already maps both names), and the row→dict conversion the ontology
  contract returns (`pa.Table.to_pylist()`).
- Existing local graph reader precedent: `graphindex/sqlite_reader.py` (`SQLiteGraphReader`) loads topology
  into a `rustworkx.PyDiGraph` once and serves sync O(degree) navigation (module docstring L1-12) — the
  brainstorm's deferred "Option D" already exists for the SQLite backend and takes a node/edge row stream,
  not SQL. [cross-lane: type=wiki_query, intent=who consumes SQLiteGraphReader and could it load from
  `GraphPersistence.load_graph()` instead of an aiosqlite connection?]
- `ontology/cache.py` is a Redis result cache for the ontology RAG pipeline (key build, TTL, pub/sub
  invalidation on `ontology:invalidate:*`) — a second existing cache layer with an invalidation channel; the
  brainstorm's `_plane_generations` polling does not mention it.
