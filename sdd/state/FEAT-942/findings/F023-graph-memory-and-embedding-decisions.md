---
id: F023
query_id: Q008
type: wiki_query
intent: "Find GraphIndex / ArangoDB coupling with memory (GraphMemoryMixin) and recorded decisions on embeddings, to judge the deferred projection and the gate's cosine steps."
executed_at: 2026-12-03T02:14:00Z
duration_ms: 0
parent_id: null
depth: 0
lane_ids: [FW-008]
---

# F023 — GraphMemoryMixin is a separate per-agent local graph plane; default memory has NO embeddings (lexical recall), semantic recall is opt-in for episodes only

## Summary

`wikitoolkit query "GraphMemoryMixin GraphIndex ArangoDB memory"` → `file:packages/ai-parrot/src/parrot/knowledge/graphindex/mixin.py` (0.95) and `.../graphindex/__init__.py` (0.90). `GraphMemoryMixin` is an opt-in mixin outside `parrot.memory`: a persistent per-agent graph under `AGENTS_DIR/{agent_id}/graph_memory`, with its own tools and `_build_graph_context`; it is not wired into `UnifiedMemoryManager` and the page shows no ArangoDB reference (a local plane). So Option B's premise ("unifica con GraphIndex") has no existing coupling to build on, and deferring the projection costs nothing today. Two saved wiki memories constrain the gate: `mem-d99bb68e3253` — the default agent-memory factory builds the episodic store with no embedding provider and recall is lexical by design; `mem-b149d12c63df` — an opt-in `episodic_embedding` config (pinned multilingual MiniLM in one shared spawned inference worker) exists for EPISODES only. FEAT-904 rejected embeddings for user knowledge (FW-012). Every cosine step in the source's gate (τ_dup, τ_link, τ_attach, novelty) therefore needs embeddings of user atoms that do not exist today.

## Citations

- path: `packages/ai-parrot/src/parrot/knowledge/graphindex/mixin.py`
  lines: wiki outline + module docstring
  symbol: `GraphMemoryMixin`
  excerpt: |
    class GraphMemoryMixin: Mixin that adds persistent graph memory to bots.
        def _configure_graph_memory(self): Open (or create) the persistent graph and register its tools.
        def _build_graph_context(self, query): Build pre-ask context from the agent's graph memory.
        def flush_graph_memory(self): Delete the persisted graph plane for this agent's tenant.
    The graph plane lives at ``AGENTS_DIR/{agent_id}/graph_memory`` by default

- path: `wiki/memory/dream-cycle.md`
  lines: 137-139
  symbol: `dependencies`
  excerpt: |
    - No new external dependencies: `aiosqlite`, `pydantic>=2`, `faiss-cpu`, and `redis`/`asyncpg`
      (for the corresponding episodic backends) were already project dependencies.

- path: `sdd/specs/agent-memory-mixin.spec.md`
  lines: 200
  symbol: `vector-gate`
  excerpt: |
    Oversampling alone does not fix exhaustive cosine cost. An ANN/vector extension needs explicit dependency acceptance.

## Notes

- Memory `mem-d99bb68e3253` [note] 2026-12-01: "The default agent_memory factory builds _OwnedEpisodicMemoryStore with super().__init__(backend) and no embedding provider; AgentMemoryConfig currently exposes no embedding configuration. The lexical fallback is intentional..."
- Memory `mem-b149d12c63df` [decision] 2026-12-01 (newer, supersedes the "no embedding configuration" part): "Agent memory now supports opt-in episodic_embedding configuration. The built-in multilingual MiniLM model is pinned, preloaded and shared via one reference-counted spawned inference worker per settings/application process ... SQLite search_semantic applies privacy/session/retraction/model-space filters before its 5000-candidate ceiling ... See docs/episodic-semantic-memory.md."
- Implication: the gate must have a deterministic NO-embedding path (exact hash on `normalized_key`+`value`, grouping by `kind`/`normalized_key`/`context`, lexical `query_terms` overlap) as the default, with cosine stages enabled only when the opt-in embedding worker is configured — mirroring the dream runner's embedding-or-category fallback. The source's dependency table lists `sentence-transformers (ya opt-in)`, consistent with this, but treats cosine as the baseline.
- New dependencies (`scikit-learn` DBSCAN, `hdbscan`, `datasketch`) fall under the FEAT-892 non-goal "selecting unapproved dependencies" — union-find over a threshold graph needs none.
- [cross-lane: type=grep, intent=`arango` under packages/ai-parrot/src/parrot/knowledge/graphindex and packages/*/pyproject.toml — which component actually requires an ArangoDB server (Open Question on BUSL-1.1)]
- [cross-lane: type=read, intent=docs/episodic-semantic-memory.md + the `episodic_embedding` field in agent_memory/models.py — can the shared MiniLM worker be reused to embed user atoms?]
