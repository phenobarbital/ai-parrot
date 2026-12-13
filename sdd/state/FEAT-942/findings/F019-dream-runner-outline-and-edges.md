---
id: F019
query_id: Q004
type: wiki_page
intent: "API outline of the dream runner (clustering + LLM call sites) and its graph neighbours (Q003, Q004, Q005)."
executed_at: 2026-12-03T02:04:00Z
duration_ms: 0
parent_id: null
depth: 0
lane_ids: [FW-003]
---

# F019 — DreamCycleRunner works on EPISODES (not UserKnowledge): collect → cluster → distill → archive → mark → promote

## Summary

Wiki page `file:packages/ai-parrot/src/parrot/memory/dream/runner.py` shows the runner is "episodic -> wiki brain distillation (FEAT-390)". Its constructor takes `episodic_store, brain, namespace, llm_client, org_brain, config`; it never sees `UserMemoryStore`. Clustering is a private greedy single-pass cosine (`_cluster_by_embedding`) with a category+tools fallback (`_cluster_by_category`); `_collect` already applies a watermark plus `is_eligible`; `_distill` does one LLM call per group or a deterministic `_heuristic_distill`. The distill prompt already carries the "no personal data" rule the source cites, with a `personal_data` flag. So the source's "el gate sustituye a su clustering" means replacing `_cluster*`/`_collect` inside a package owned by FEAT-889, and the user-schema induction needs a different input plane than this runner has.

## Citations

- path: `packages/ai-parrot/src/parrot/memory/dream/runner.py`
  lines: wiki outline
  symbol: `DreamCycleRunner`
  excerpt: |
    class DreamCycleRunner: Runs one dream-cycle: collect, cluster, distill, archive, mark, promote.
        def __init__(self, episodic_store, brain, namespace, llm_client, org_brain, config)
        def run_cycle(self, state): Run one dream cycle, mutating ``state`` in place.
        def _collect(self, state): Collect eligible, not-yet-consolidated episodes since the watermark.

- path: `packages/ai-parrot/src/parrot/memory/dream/runner.py`
  lines: wiki outline
  symbol: `DreamCycleRunner._cluster_by_embedding`
  excerpt: |
    def _cluster(self, episodes): Group episodes by embedding similarity, or by category+tools.
    def _cluster_by_embedding(self, episodes, vectors): Greedy single-pass clustering by cosine similarity.
    def _cluster_by_category(self, episodes): Fallback grouping by ``(category, sorted related_tools)``.
    def _cosine_similarity(a, b): Plain-Python cosine similarity between two equal-length vectors.

- path: `packages/ai-parrot/src/parrot/memory/dream/runner.py`
  lines: wiki outline
  symbol: `DreamCycleRunner._llm_distill`
  excerpt: |
    def _distill(self, group): Distill one group of episodes into a single piece of knowledge.
    def _llm_distill(self, group): One LLM call per group, following reflection.py's JSON-contract style.
    def _heuristic_distill(group): Deterministic distillation without an LLM using lessons only.

- path: `packages/ai-parrot/src/parrot/memory/dream/runner.py`
  lines: module head (page "Content")
  symbol: `DISTILL_PROMPT`
  excerpt: |
    - "personal_data": true when the knowledge cannot be written without personal data, otherwise false
    ## Privacy rules
    Never include names of people, user or account identifiers, email addresses, phone numbers,
    postal addresses, or anything about a specific person. Write operational knowledge that holds for
    any user of this agent. If that is impossible, set "personal_data" to true.

- path: `packages/ai-parrot/src/parrot/memory/dream/runner.py`
  lines: module head (imports)
  symbol: `imports`
  excerpt: |
    from parrot.security.redaction import redact_text
    from ..episodic.store import EpisodicMemoryStore
    from .brain import BrainStore
    from .eligibility import is_eligible
    from .models import DistilledKnowledge, DreamConfig, DreamCycleReport, DreamState

## Notes

- Wiki ids: `file:packages/ai-parrot/src/parrot/memory/dream/runner.py`; `wiki_related` returned only `defines` edges to its own symbols, one `references` edge to `file:packages/ai-parrot/src/parrot/security/redaction.py`, and `contains` from `dir:packages/ai-parrot/src/parrot/memory/dream`. No inbound `references` edges are indexed, so callers must be found by grep.
- Greedy single-pass clustering is order-dependent — this supports the source's point that a union-find/connected-components gate would add determinism.
- Cosine is plain Python (no numpy) and `_cosine_similarity` is duplicated in `unified/routing.py` (FW-005).
- [cross-lane: type=grep, intent=callers of DreamCycleRunner / DreamScheduler / BrainService outside memory/dream (wiki has no inbound reference edges)]
- [cross-lane: type=read, intent=runner.py _collect/_cluster line ranges, the 0.75 threshold constant location, and what DreamCycleReport already counts (groups_rejected_privacy etc.) to position GateReceipt]
