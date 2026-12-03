---
id: F005
query_id: Q023
type: read
intent: "DreamCycleRunner: how it selects, clusters (cosine?) and calls the LLM; existing skip conditions."
executed_at: 2026-12-03T02:05:00Z
duration_ms: 0
parent_id: null
depth: 0
lane_ids: [FC-006]
---

# F005 — DreamCycleRunner consumes EPISODES per tenant and writes brain pages; it never touches user memory

## Summary

Source claim PARTLY FALSE. The dream cycle is `collect → cluster → distill → archive → mark → promote` over
`EpisodicMemory` rows of one `(tenant, agent)` namespace, producing `BrainStore` wiki pages. It has no
access to `UserMemoryStore`, runs per tenant (not per user), and its eligibility rules explicitly EXCLUDE
user preferences. So "`ConsolidationGate` delante de `DreamCycleRunner`" cannot be the entry point for user
schema induction: a `SchemaInductionRunner` over `UserKnowledge` atoms is a NEW per-user pipeline, and the
gate's stages (watermark over atoms, dedup by `normalized_key`+`value`, k/s/d support) operate on a different
record type than the episodic cycle. What the gate CAN replace in the dream cycle is `_cluster`, which is
greedy single-pass, first-member-as-centroid, and therefore order-dependent (the source's determinism
concern is real). Clustering is "cosine ≥ similarity_threshold (0.75)" in plain Python — no numpy — with a
`(category, related_tools)` fallback when no embedding provider exists. LLM: one `ask` per group, capped by
`max_groups_per_cycle` (20). Existing "do not call the LLM" conditions: no client + heuristic disabled →
cycle no-op; no client → lessonless groups skipped. The watermark never advances past a deferred group.

## Citations

- path: `packages/ai-parrot/src/parrot/memory/dream/runner.py`
  lines: 1-6
  symbol: `runner`
  excerpt: |
    """DreamCycleRunner — episodic -> wiki brain distillation pipeline (FEAT-390).
    collect -> cluster -> distill -> archive -> mark -> promote.

- path: `packages/ai-parrot/src/parrot/memory/dream/runner.py`
  lines: 99-114
  symbol: `DreamCycleRunner.__init__`
  excerpt: |
    episodic_store: EpisodicMemoryStore,
    brain: BrainStore,
    namespace: MemoryNamespace,
    llm_client: Any = None,
    org_brain: BrainStore | None = None,
    config: DreamConfig | None = None,

- path: `packages/ai-parrot/src/parrot/memory/dream/runner.py`
  lines: 116-276
  symbol: `DreamCycleRunner.run_cycle`
  excerpt: |
    if self._llm_client is None and not self._config.heuristic_distill:
        # Fail closed: nothing checks a lesson for personal data, so consume nothing and keep the watermark.
    episodes = await self._collect(state)
    groups = await self._cluster(episodes)
    groups_to_process = groups[: self._config.max_groups_per_cycle]
    deferred_groups = groups[self._config.max_groups_per_cycle :]

- path: `packages/ai-parrot/src/parrot/memory/dream/runner.py`
  lines: 278-303
  symbol: `DreamCycleRunner._collect`
  excerpt: |
    backend = self._episodic_store._backend
    episodes = await backend.get_recent(namespace_filter=namespace_filter, limit=_COLLECT_LIMIT, since=state.last_run)
    eligible = [ep for ep in episodes if is_eligible(ep, self._config)]
    eligible.sort(key=lambda ep: ep.created_at)

- path: `packages/ai-parrot/src/parrot/memory/dream/runner.py`
  lines: 336-367
  symbol: `DreamCycleRunner._cluster_by_embedding`
  excerpt: |
    """Greedy single-pass clustering by cosine similarity.
    The first episode of a cluster is its centroid — no re-centering.
    for i, centroid in enumerate(centroids):
        if _cosine_similarity(vector, centroid) >= self._config.similarity_threshold:
            groups[i].append(episode)

- path: `packages/ai-parrot/src/parrot/memory/dream/runner.py`
  lines: 63-78
  symbol: `_cosine_similarity`
  excerpt: |
    """Plain-Python cosine similarity between two equal-length vectors."""
    dot = sum(x * y for x, y in zip(a, b))

- path: `packages/ai-parrot/src/parrot/memory/dream/runner.py`
  lines: 414-437
  symbol: `DreamCycleRunner._llm_distill`
  excerpt: |
    response = await self._llm_client.ask(
        prompt=prompt, model=self._config.distill_model, max_tokens=512,
        temperature=0.3, structured_output=DistilledKnowledge)

- path: `packages/ai-parrot/src/parrot/memory/dream/runner.py`
  lines: 26-44
  symbol: `DISTILL_PROMPT`
  excerpt: |
    ## Privacy rules
    Never include names of people, user or account identifiers, email addresses, phone numbers,
    postal addresses, or anything about a specific person. Write operational knowledge that holds for
    any user of this agent. If that is impossible, set "personal_data" to true.

- path: `packages/ai-parrot/src/parrot/memory/dream/runner.py`
  lines: 52-60
  symbol: `_COLLECT_LIMIT`
  excerpt: |
    # AbstractEpisodeBackend has no offset/cursor pagination (get_recent only supports since + limit)
    _COLLECT_LIMIT = 5000

## Notes

"No personal data in the wiki" is confirmed (prompt + `personal_data` flag + `redact_text` on title/body).
A group of ONE episode is distilled today (no minimum support) — a size/sessions admission rule in the gate
would change shipped behaviour and needs a config default that preserves it. `temperature=0.3` on distill.
