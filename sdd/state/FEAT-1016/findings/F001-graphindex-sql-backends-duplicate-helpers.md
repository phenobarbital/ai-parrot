---
id: F001
query_id: Q010,Q011,Q012
type: read
intent: "PostgresPersistence vs SQLitePersistence: which helpers are backend-neutral or near-duplicates (candidates to factor out before a third SQL backend)."
executed_at: 2026-12-11T21:20:00Z
duration_ms: 0
parent_id: null
depth: 0
merged_from: [FC-001]
---

# F001 — GraphIndex SQL backends duplicate their backend-neutral helpers; nothing is factored out

## Summary

`persist_postgres.py` (1723 lines) and `persist_sqlite.py` (973 lines) each carry private copies of the same
backend-neutral logic: `_edge_key`, `_assertion_json`, `_now_iso`, row→model rehydration (`_row_to_node` /
`_row_to_edge`), and the commit protocol shape (`apply_update` / `get_commit` / `list_commits` /
`revert_commit`). `persist_arango.py` carries a third copy (`_now_iso`, `_doc_to_node`, `_doc_to_edge`).
No shared module exists (Q012 grep: the only shared symbol is `protocols.edge_key`). The return models of the
temporal/hybrid capabilities (`NodeVersionRow`, `TemporalDiff`, `HybridCandidate`) are defined inside
`persist_postgres.py`, which imports `asyncpg` at module top — a BigQuery backend cannot reuse them without
importing asyncpg. `_node_content_hash` (no-op detection) exists only in the Postgres file.

## Citations

- path: `packages/ai-parrot/src/parrot/knowledge/graphindex/persist_postgres.py`
  lines: 162-164
  symbol: `_edge_key`
  excerpt: |
    def _edge_key(source_id: str, target_id: str, kind: str) -> str:
        return f"{source_id}|{target_id}|{kind}"

- path: `packages/ai-parrot/src/parrot/knowledge/graphindex/persist_sqlite.py`
  lines: 134-136
  symbol: `_edge_key`
  excerpt: |
    def _edge_key(source_id: str, target_id: str, kind: str) -> str:
        return edge_key(source_id, target_id, kind)

- path: `packages/ai-parrot/src/parrot/knowledge/graphindex/persist_postgres.py`
  lines: 167-171
  symbol: `_assertion_json`
  excerpt: |
    if item.assertion is None:
        return None
    return orjson.dumps(item.assertion.model_dump(exclude_none=True)).decode()

- path: `packages/ai-parrot/src/parrot/knowledge/graphindex/persist_sqlite.py`
  lines: 127-131
  symbol: `_assertion_json`
  excerpt: |
    (byte-identical body to the Postgres copy)

- path: `packages/ai-parrot/src/parrot/knowledge/graphindex/persist_postgres.py`
  lines: 174-204
  symbol: `_node_content_hash`
  excerpt: |
    raw = "|".join([node.title, node.summary or "", node.content_ref or "", node.provenance.value, ...
    return hashlib.sha1(raw).hexdigest()

- path: `packages/ai-parrot/src/parrot/knowledge/graphindex/persist_postgres.py`
  lines: 456-511
  symbol: `PostgresPersistence._row_to_node`
  excerpt: |
    raw_tags = orjson.loads(row["domain_tags"]) if row["domain_tags"] else {}
    extra = raw_tags.pop(_PG_EXTRA_KEY, {}) ...
    return UniversalNode(node_id=row["concept_id"], kind=row["category"], ...)
    except Exception as exc:  # skip-and-warn on unknown kinds

- path: `packages/ai-parrot/src/parrot/knowledge/graphindex/persist_sqlite.py`
  lines: 527-586
  symbol: `SQLitePersistence._row_to_node`
  excerpt: |
    assertion = AssertionMeta(**orjson.loads(raw_assertion))
    return UniversalNode(node_id=row["node_id"], kind=row["kind"], ...)
    except Exception as exc:  # skip-and-warn on unknown kinds

- path: `packages/ai-parrot/src/parrot/knowledge/graphindex/persist_postgres.py`
  lines: 114-154
  symbol: `NodeVersionRow`
  excerpt: |
    class NodeVersionRow  (L114-127)  # history()/as_of() row
    class TemporalDiff    (L130-142)  # diff() output
    class HybridCandidate (L145-154)  # hybrid_retrieve() candidate

- path: `packages/ai-parrot/src/parrot/knowledge/graphindex/persist_postgres.py`
  lines: 851-1173
  symbol: `PostgresPersistence.apply_update`
  excerpt: |
    apply_update L851-991, get_commit L993-1020, list_commits L1022-1061, revert_commit L1063-1173
    _node_pre_image L747-759, _edge_pre_image L761-773, _restore_node L775-819, _restore_edge L821-849

- path: `packages/ai-parrot/src/parrot/knowledge/graphindex/persist_sqlite.py`
  lines: 622-973
  symbol: `SQLitePersistence.apply_update`
  excerpt: |
    apply_update L622-776, get_commit L778-805, list_commits L807-844, revert_commit L846-973

- path: `packages/ai-parrot/src/parrot/knowledge/graphindex/persist_arango.py`
  lines: 62-196
  symbol: `_doc_to_node`
  excerpt: |
    _now_iso L62, _node_to_doc L67, _edge_to_doc L92, _doc_to_node L135, _doc_to_edge L169

## Notes

- Column names differ per backend (`concept_id/category/body_ref/src/dst/rel` in Postgres U1 vs
  `node_id/kind/content_ref/source_id/target_id` in SQLite), so the rehydration helpers are near-duplicates,
  not identical: a shared `row_to_node(mapping, *, column_map)` would cover both.
- The commit protocol logic that is backend-neutral: commit-id/seq allocation shape, pre-image capture
  including incident edges of a removed node, the "later commit touches the same item key → refuse revert"
  conflict rule, and `CommitReceipt` assembly. Only the SQL statements differ.
- Postgres module docstring (L46-49): temporal methods are "Postgres-only in v1"; callers feature-detect.
- `revert_commit` signature in both SQL backends is `(self, ctx, commit_id)`; the protocol in the brainstorm
  lists `*, agent_id, run_id`. `NullPersistence.revert_commit` (backends.py) does take `agent_id`/`run_id`.
  [citation-check candidate for the brainstorm's protocol excerpt]
