---
id: F004
query_id: Q007
type: read
intent: "Row keys returned by get_page in the SQLite wiki store."
executed_at: 2026-12-10T00:00:00Z
duration_ms: 0
parent_id: null
depth: 0
---

# F004 — get_page row keys: title and body exist; summary and attrs too

## Summary

Settles the spec's other unverified fact. `SQLiteWikiStore.get_page` returns a dict with the keys
`concept_id, node_id, title, category, summary, source_id, token_count, created_at, updated_at,
origin, asserted_by, content_hash`, plus `body` when `include_body=True`, plus `attrs`. It accepts a
`concept_id` and falls back to a `node_id`. `get_page` is implemented by seven stores; only the SQLite
one was read, so key parity for the others is not confirmed here.

## Citations

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/store.py`
  lines: 940-940
  symbol: `BaseWikiStore.get_page`
  excerpt: |
    async def get_page(self, concept_id: str, include_body: bool = True) -> Optional[dict[str, Any]]: ...

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/store.py`
  lines: 2920-2949
  symbol: `SQLiteWikiStore.get_page`
  excerpt: |
    cols = (
        "concept_id, node_id, title, category, summary, source_id,"
        " token_count, created_at, updated_at, origin, asserted_by, content_hash"
    )
    if include_body:
        cols += ", body"
    ...
    for key_col in ("concept_id", "node_id"):
        ...
        page = dict(row)
        page["attrs"] = (await self._read_attrs_conn(conn, [page["concept_id"]]))[page["concept_id"]]
        return page

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/store.py`
  lines: 3339-3344
  symbol: `create_wiki_store`
  excerpt: |
    def create_wiki_store(storage_dir: str | Path, wiki_name: str = "", backend: str = "sqlite", **kwargs) -> BaseWikiStore:
    # backends: "sqlite", "memory", "arangodb", "postgres" (FEAT-520)

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/store.py`
  lines: 796-796
  symbol: `register_wiki_backend`
  excerpt: |
    def register_wiki_backend(

## Notes

- Merged from lanes: FC-006.
- Amendment: replace the spec §6 line "The key names of a `get_page` row (title, body) are
  (unverified…)" with the key list above. `PlanePageResolver.hydrate` can also fill `summary`, which
  the spec does not mention and which is the cheap field when `include_body=False`.
- Other `get_page` implementations, not read: `wiki/arango_store.py:1035`, `wiki/postgres_store.py:571`,
  `wiki/file_store.py:678`, `wiki/remote_cli.py:435`, `wiki/execution.py:725`. The M4 task should
  read `title`/`body` defensively (`row.get`) until parity is checked.
- The wiki plane side already supports a Postgres backend (`"postgres"`, FEAT-520). So "planes on
  SQLite or Postgres" is true today for `kind: wiki` planes with no new code; it is not true for
  `kind: graph` planes (see FC-004).
