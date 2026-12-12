---
id: F009
query_id: Q025,Q026
type: read
intent: "DuckDBEngine API and existing DuckDB users: fitness as a snapshot cache."
executed_at: 2026-12-11T21:40:00Z
duration_ms: 0
parent_id: null
depth: 1
merged_from: [FC-011, FW-006]
---

# F009 — `DuckDBEngine` is an Arrow-in / Arrow-out query engine with immutable registered tables; it is a snapshot reader, not a write-through cache

## Summary

**FC-011** — `parrot/interfaces/duckdb_engine.py` (202 lines, FEAT-713) exposes `to_arrow(frame, ...)`,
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

**FW-006** — `parrot/interfaces/duckdb_engine.py` (FEAT-713 M1) provides `to_arrow(frame)` and `DuckDBEngine(threads=4, database=":memory:")` with `register(name, table, replace=True)`, `unregister`, `registered()`, `execute(sql, frames=None, parameters=None) -> pa.Table` and `close()`. It guards the import with `require_extra("duckdb", "duckdb")`, runs every statement in `asyncio.to_thread` on a fresh cursor behind a semaphore, and returns Arrow. Long-lived tables are kept in a Python dict and **re-registered on the cursor of every call** (cursor registrations are connection-local views). Registration of an Arrow table is zero-copy, so this is cheap per table, but the cost is paid per call and per registered table. Its one production consumer is the accounting runtime in `ai-parrot-semantic`. For the brainstorm this means: (a) hydration (`to_arrow()` → `engine.register(...)`), read (`engine.execute`), and write-through (`register(..., replace=True)`) need no new engine code — only a generation/TTL check in front; (b) there are no persisted DuckDB tables or indexes (no FTS extension index, no HNSW) in this design, because tables are Arrow views, so "native `FLOAT[N]` + `array_cosine_similarity`" works but an FTS index via `PRAGMA create_fts_index` does not fit the engine as written; (c) `execute` takes positional parameters only.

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

- path: `packages/ai-parrot/src/parrot/interfaces/duckdb_engine.py`
  lines: 33-33
  symbol: `to_arrow`
  wiki_page_id: file:packages/ai-parrot/src/parrot/interfaces/duckdb_engine.py (score 0.36, query "DuckDBEngine duckdb_engine")
  excerpt: |
    def to_arrow(frame: Any, *, decimal_columns: tuple[str, ...] = (), allow_float: bool = False) -> "pa.Table":
        """Convert a pandas, polars-like or Arrow frame to a ``pa.Table``."""

- path: `packages/ai-parrot/src/parrot/interfaces/duckdb_engine.py`
  lines: 94-97
  symbol: `DuckDBEngine`
  excerpt: |
    class DuckDBEngine:
        """In-process DuckDB over Arrow: one root connection, per-thread cursors, never a shared cursor."""
        def __init__(self, *, threads: int = 4, database: str = ":memory:") -> None:
            require_extra("duckdb", "duckdb")

- path: `packages/ai-parrot/src/parrot/interfaces/duckdb_engine.py`
  symbol: `DuckDBEngine.register`
  excerpt: |
    async def register(self, name: str, table: "pa.Table", *, replace: bool = True) -> None:
        # Root registrations are invisible to cursors (Q1), so tables are re-registered per call.
        self._tables[name] = table

- path: `packages/ai-parrot/src/parrot/interfaces/duckdb_engine.py`
  symbol: `DuckDBEngine.execute`
  excerpt: |
    async def execute(self, sql: str, *, frames: Mapping[str, "pa.Table"] | None = None,
                      parameters: Sequence[Any] | None = None) -> "pa.Table":
        async with self._semaphore:
            return await asyncio.to_thread(self._execute_sync, sql, dict(frames or {}), parameters)

- path: `packages/ai-parrot/src/parrot/interfaces/duckdb_engine.py`
  symbol: `DuckDBEngine._execute_sync`
  excerpt: |
    cursor = self._root.cursor()
    for name, table in dict(self._tables).items():
        if name not in frames:
            cursor.register(name, table)
    ...
    fetch = getattr(cursor, "to_arrow_table", None) or cursor.fetch_arrow_table

- path: `packages/ai-parrot-semantic/src/parrot/semantic/accounting/runtime/duckdb.py`
  symbol: accounting DuckDB target
  wiki_page_id: file:packages/ai-parrot-semantic/src/parrot/semantic/accounting/runtime/duckdb.py (score 0.37)
  excerpt: |
    DuckDB target for accounting queries (FEAT-713 M6).

- path: `packages/ai-parrot/tests/interfaces/test_duckdb_engine.py`
  symbol: engine tests
  wiki_page_id: file:packages/ai-parrot/tests/interfaces/test_duckdb_engine.py (score 0.91)
  excerpt: |
    FEAT-713 M1 — in-process DuckDB engine over Arrow.

## Notes

*From FC-011:*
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

*From FW-006:*
- Line numbers 33 / 94 / 97 are the brainstorm's own and match the page's API outline order; method line numbers were not available from the wiki page.
- The brainstorm's "optional disk Parquet persistence" and "`database` path" exist as a constructor argument, but the engine never creates DuckDB tables — everything is an Arrow view held in process memory. RAM use equals the Arrow size of every hydrated table.
- The accounting runtime is the place to look for how a second consumer wraps the engine (lifecycle, per-tenant instances).
  [cross-lane: type=read, intent=packages/ai-parrot-semantic/src/parrot/semantic/accounting/runtime/duckdb.py — how it owns/shares a DuckDBEngine instance and whether any cache/refresh wrapper there can be lifted into a shared helper]
- `require_extra` (`parrot._imports`) is the existing lazy-extra guard; the BigQuery modules should use it for `google-cloud-bigquery` rather than a hand-rolled ImportError.
