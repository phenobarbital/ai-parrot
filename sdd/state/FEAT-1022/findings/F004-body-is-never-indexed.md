---
id: F004
query_id: Q004
type: read
intent: "Is the node body searchable?"
executed_at: 2026-12-14T17:00:00Z
parent_id: null
depth: 0
---

# F004 — The graph plane always writes an empty body; only title and summary are searchable

## Summary

`_upsert_node` passes `None` for `body`, so the tsvector holds title and summary only. `_get_embed_text` embeds the summary, or the title when there is none. Probe G searched a word present only in the file behind `content_ref` and found nothing. The re-ranker reads `body_ref` as a local path, so a `pageindex://` reference degrades to the title.

## Citations

- path: `packages/ai-parrot/src/parrot/knowledge/graphindex/persist_postgres.py`
  lines: 378
  symbol: `_upsert_node body`
  excerpt: |
    None,  # body — graph plane stores content on disk via body_ref (wiki plane sets body, TASK-2768)

- path: `packages/ai-parrot/src/parrot/embeddings/graphindex.py`
  lines: 167
  symbol: `_get_embed_text`
  excerpt: |
    def _get_embed_text(self, node: UniversalNode) -> str:

- path: `packages/ai-parrot/src/parrot/knowledge/graphindex/persist_postgres.py`
  lines: 1417
  symbol: `_read_body_ref`
  excerpt: |
    async def _read_body_ref(self, body_ref: Optional[str]) -> str:

- path: `sdd/state/FEAT-1022/probe-output.txt`
  lines: 34
  symbol: `probe G`
  excerpt: |
    ### G. body text not searchable

## Notes

`_upsert_node` already concatenates `body` into the tsvector, so the SQL is ready.
