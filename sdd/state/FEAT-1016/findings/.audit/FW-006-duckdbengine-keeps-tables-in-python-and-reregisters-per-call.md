---
id: FW-006
query_id: Q004
type: wiki_query
intent: "DuckDBEngine: what it offers and who uses it (FEAT-713)."
executed_at: 2026-12-11T21:38:30Z
duration_ms: 0
parent_id: null
depth: 1
---

# FW-006 — `DuckDBEngine` is a domain-free Arrow engine with one production consumer; it already is the "snapshot table registry" the brainstorm calls `DuckDBSnapshotCache`, minus invalidation

## Summary

`parrot/interfaces/duckdb_engine.py` (FEAT-713 M1) provides `to_arrow(frame)` and `DuckDBEngine(threads=4, database=":memory:")` with `register(name, table, replace=True)`, `unregister`, `registered()`, `execute(sql, frames=None, parameters=None) -> pa.Table` and `close()`. It guards the import with `require_extra("duckdb", "duckdb")`, runs every statement in `asyncio.to_thread` on a fresh cursor behind a semaphore, and returns Arrow. Long-lived tables are kept in a Python dict and **re-registered on the cursor of every call** (cursor registrations are connection-local views). Registration of an Arrow table is zero-copy, so this is cheap per table, but the cost is paid per call and per registered table. Its one production consumer is the accounting runtime in `ai-parrot-semantic`. For the brainstorm this means: (a) hydration (`to_arrow()` → `engine.register(...)`), read (`engine.execute`), and write-through (`register(..., replace=True)`) need no new engine code — only a generation/TTL check in front; (b) there are no persisted DuckDB tables or indexes (no FTS extension index, no HNSW) in this design, because tables are Arrow views, so "native `FLOAT[N]` + `array_cosine_similarity`" works but an FTS index via `PRAGMA create_fts_index` does not fit the engine as written; (c) `execute` takes positional parameters only.

## Citations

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

- Line numbers 33 / 94 / 97 are the brainstorm's own and match the page's API outline order; method line numbers were not available from the wiki page.
- The brainstorm's "optional disk Parquet persistence" and "`database` path" exist as a constructor argument, but the engine never creates DuckDB tables — everything is an Arrow view held in process memory. RAM use equals the Arrow size of every hydrated table.
- The accounting runtime is the place to look for how a second consumer wraps the engine (lifecycle, per-tenant instances).
  [cross-lane: type=read, intent=packages/ai-parrot-semantic/src/parrot/semantic/accounting/runtime/duckdb.py — how it owns/shares a DuckDBEngine instance and whether any cache/refresh wrapper there can be lifted into a shared helper]
- `require_extra` (`parrot._imports`) is the existing lazy-extra guard; the BigQuery modules should use it for `google-cloud-bigquery` rather than a hand-rolled ImportError.
