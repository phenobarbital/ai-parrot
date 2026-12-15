---
id: F006
query_id: Q006
type: read
intent: "Do vectors reach Postgres through the builder?"
executed_at: 2026-12-14T17:00:00Z
parent_id: null
depth: 0
---

# F006 — The builder passes a dict, Postgres expects pairs, and the failure is only logged

## Summary

`GraphIndexEmbedder.vectors()` returns a dict and the `EmbeddingPersistence` protocol declares a dict, but `PostgresPersistence.upsert_embeddings` unpacks a list of pairs. Probe A reproduces the `ValueError`. `GraphIndexBuilder` catches it and appends it to `errors`, so a build finishes without vectors. The test double in the builder tests accepts a dict and the Postgres tests pass pairs, so no test crosses both sides. `HashingGraphEmbedder` has no `vectors()` at all (probe O).

## Citations

- path: `packages/ai-parrot/src/parrot/knowledge/graphindex/builder.py`
  lines: 252
  symbol: `GraphIndexBuilder.build`
  excerpt: |
    await self.persistence.upsert_embeddings(ctx, self.embedder.vectors())

- path: `packages/ai-parrot/src/parrot/knowledge/graphindex/protocols.py`
  lines: 172
  symbol: `EmbeddingPersistence`
  excerpt: |
    class EmbeddingPersistence(Protocol):

- path: `packages/ai-parrot/src/parrot/knowledge/graphindex/persist_postgres.py`
  lines: 1348
  symbol: `upsert_embeddings`
  excerpt: |
    async def upsert_embeddings(

- path: `packages/ai-parrot/src/parrot/embeddings/graphindex.py`
  lines: 178
  symbol: `vectors`
  excerpt: |
    def vectors(self) -> dict[str, np.ndarray]:

- path: `packages/ai-parrot/tests/knowledge/graphindex/test_builder_protocols.py`
  lines: 47
  symbol: `upsert_embeddings double`
  excerpt: |
    async def upsert_embeddings(self, ctx: TenantContext, vectors: dict[str, list[float]]) -> int:

- path: `packages/ai-parrot/src/parrot/knowledge/graphindex/factory.py`
  lines: 116
  symbol: `HashingGraphEmbedder`
  excerpt: |
    class HashingGraphEmbedder:

- path: `sdd/state/FEAT-1022/probe-output.txt`
  lines: 3
  symbol: `probe A`
  excerpt: |
    ### A. builder contract (dict)

## Notes

The builder call also omits `model`, so every row is stored with an empty model name.
