---
id: FC-004
query_id: Q014
type: read
intent: "wiki/store.py and sibling stores: shared helpers, U1 shared-schema pattern, what a new wiki backend reuses."
executed_at: 2026-12-11T21:26:00Z
duration_ms: 0
parent_id: null
depth: 0
---

# FC-004 — Wiki backends already share `rank_by_cosine`/`estimate_tokens`; `_now_iso` and symbol-row mapping are copied per backend

## Summary

`wiki/store.py` (3383 lines) holds `BaseWikiStore` (L872), `SQLiteWikiStore` (L1267), `WikiPageRecord` (L608)
and the module-level helpers every backend may import: `rank_by_cosine` (L661, "Shared by every backend"),
`estimate_tokens` (L481), `_fts_query` (L505). `ArangoDBWikiStore` imports `estimate_tokens` and
`rank_by_cosine`; `PostgresWikiStore` imports `estimate_tokens` and uses native pgvector KNN. Each backend file
re-defines `_now_iso` and its own `_row_to_symbol_record`. `PostgresWikiStore` is the U1 precedent: it reads
and writes the SAME `graphindex.*` tables as `PostgresPersistence`, scoping by `nodes.namespace = wiki_name`,
and documents two gaps caused by that sharing: `orphan_sources()` always returns `[]` and `dump_edges()` is
not namespace-scoped.

## Citations

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/store.py`
  lines: 661-702
  symbol: `rank_by_cosine`
  excerpt: |
    def rank_by_cosine(embedding, candidates: list[tuple[dict, list[float]]], limit: int = 10):
        """... Shared by every backend — brute-force in-process scan, appropriate
        at wiki scale (10³–10⁴ pages)."""

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/store.py`
  lines: 872-893
  symbol: `BaseWikiStore`
  excerpt: |
    class BaseWikiStore(ABC):
        """Contract for wiki retrieval-plane backends. ..."""
        supports_attrs: bool = False

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/postgres_store.py`
  lines: 1-50
  symbol: `PostgresWikiStore`
  excerpt: |
    the SECOND contract implemented over the SAME ``graphindex.*`` schema as PostgresPersistence (spec U1)
    ...
    :meth:`orphan_sources` always returns ``[]`` ... and :meth:`dump_edges`
    is not namespace-scoped (``graphindex.edges`` has no ``namespace`` column

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/postgres_store.py`
  lines: 61-127
  symbol: `_row_to_symbol_record`
  excerpt: |
    from parrot.knowledge.graphindex.pg_schema import (...)
    from parrot.knowledge.wiki.store import (..., estimate_tokens,)
    def _row_to_symbol_record(row: asyncpg.Record) -> SymbolRecord:   # L77
    def _parse_updated_at(value) -> datetime:                         # L100
    def _fmt_ts(value) -> Optional[str]:                              # L118
    class PostgresWikiStore(BaseWikiStore):                           # L127

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/arango_store.py`
  lines: 36-137
  symbol: `ArangoDBWikiStore`
  excerpt: |
    from parrot.knowledge.wiki.store import (..., estimate_tokens, rank_by_cosine,)
    def _now_iso() -> str:              # L55
    def document_key(identity) -> str:  # L75
    def edge_key(src, dst, rel) -> str: # L119

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/store.py`
  lines: 455-560
  symbol: `_row_to_symbol_record`
  excerpt: |
    def _now_iso() -> str:                       # L455
    def estimate_tokens(text: str) -> int:       # L481
    def _fts_query(query: str) -> str:           # L505
    def _row_to_symbol_record(row) -> SymbolRecord:  # L539

## Notes

- Answer to the brainstorm's open question "shared U1 vs separate tables": the U1 precedent already paid a
  price for sharing (`orphan_sources` blind, `dump_edges` unscoped). The brainstorm itself proposes a
  dedicated `wiki_sources` table "so `orphan_sources()` works" — i.e. it already departs from pure U1.
- `_now_iso` now exists in 4 places (wiki/store.py, wiki/arango_store.py, graphindex/persist_sqlite.py,
  graphindex/persist_arango.py).
- `search_vector` fallback below the vector-index threshold can be `rank_by_cosine` over fetched vectors
  (the Arango pattern, arango_store.py L1170-1194) — already written.
- [cross-lane: type=wiki_query, intent=is there a wiki-store contract test suite a new backend plugs into?
  Only `tests/knowledge/wiki/test_sqlite_benchmark_contract.py` matched `*contract*`.]
