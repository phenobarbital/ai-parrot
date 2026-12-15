---
id: F016
query_id: Q016
type: read
intent: "Where does the new retrieval method fit?"
executed_at: 2026-12-14T17:00:00Z
parent_id: null
depth: 0
---

# F016 — GraphIndexToolkit already hides tools by backend capability and encodes queries

## Summary

The toolkit excludes its temporal and hybrid tools when the bound persistence lacks them, so a new method can follow the same rule. `_encode_query` already turns text into a vector with the injected embedder, but when that fails it returns a placeholder hash, which must never reach the Postgres vector leg.

## Citations

- path: `packages/ai-parrot-tools/src/parrot_tools/graphindex/toolkit.py`
  lines: 109
  symbol: `GraphIndexToolkit`
  excerpt: |
    class GraphIndexToolkit(AbstractToolkit):

- path: `packages/ai-parrot-tools/src/parrot_tools/graphindex/toolkit.py`
  lines: 95
  symbol: `_TEMPORAL_TOOL_NAMES`
  excerpt: |
    _TEMPORAL_TOOL_NAMES = (

- path: `packages/ai-parrot-tools/src/parrot_tools/graphindex/toolkit.py`
  lines: 1807
  symbol: `_encode_query`
  excerpt: |
    async def _encode_query(self, query: str, dim: int) -> np.ndarray:
