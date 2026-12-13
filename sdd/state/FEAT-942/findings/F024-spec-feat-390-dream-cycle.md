---
id: F024
query_id: Q010
type: read
intent: "Design intent and non-goals of the shipped dream cycle (what the gate must not break)."
executed_at: 2026-12-03T02:16:00Z
duration_ms: 0
parent_id: null
depth: 0
lane_ids: [FW-009]
---

# F024 — FEAT-390 spec (approved): cost control and idempotency invariants the gate must keep

## Summary

`sdd/specs/dream-cycle-brain-consolidation.spec.md` (FEAT-390, approved, 656 lines; read 51-122 + outline). Invariants: `enable_brain=False` is byte-identical to no brain; one LLM call per group; ≤ `dream_max_groups_per_cycle` (20) groups per cycle; cosine threshold 0.75 with a `(category, related_tools)` fallback when no embedding provider; deterministic page id `mem-<sha1(title::category)>` so a crashed cycle can be re-run; watermark = `created_at` of the newest CONSOLIDATED episode, never `now`. Non-goals: external cron as primary mechanism, changes to GraphIndex/LLMWiki internals, `CrossDomainRouter` changes. FEAT-889 later re-scoped the package (FW-013) but kept these rules.

## Citations

- path: `sdd/specs/dream-cycle-brain-consolidation.spec.md`
  lines: 62-76
  symbol: `goals-non-goals`
  excerpt: |
    - Zero breaking changes: with `enable_brain=False` (default) behavior is byte-identical to today.
    - External cron/CLI scheduling as the primary mechanism (rejected in brainstorm in favor of in-process scheduler; a CLI entry can come later).
    - Modifying `LLMWikiToolkit`, PageIndex, GraphIndex, or OKF internals.
    - Cross-agent episodic sharing changes (`CrossDomainRouter` untouched).

- path: `sdd/specs/dream-cycle-brain-consolidation.spec.md`
  lines: 92-110
  symbol: `pipeline`
  excerpt: |
    2. **cluster** — groups episodes by embedding cosine similarity (threshold 0.75) using `EpisodeEmbeddingProvider`;
       falls back to grouping by `(category, related_tools)` when no embedding provider is configured.
    3. **distill** — ONE LLM call per group (default model `gemini-3.1-flash-lite` ...)
    4. **archive** — ... deterministic `mem-<sha1(title::category)>` page id — idempotent, re-running a crashed cycle is safe

- path: `sdd/specs/dream-cycle-brain-consolidation.spec.md`
  lines: 118-120
  symbol: `cost-control`
  excerpt: |
    Cost control: max `dream_max_groups_per_cycle` (default 20) groups per cycle;
    the watermark advances to the `created_at` of the newest **consolidated** episode (not `now`), so the excess is picked up next cycle.

## Notes

- The source's gate stage 1 ("watermark/triage … con menos de `n_min_new`, para") must preserve the watermark rule: a gate that cuts a cycle must NOT advance the watermark past un-consolidated eligible episodes (the source says this only for `storage_unavailable`).
- Changing the cluster step changes which episodes group together, hence titles and deterministic page ids: re-clustering old-but-unconsolidated episodes differently is safe (they are unmarked), but the gate must stay idempotent across a crash between archive and mark.
- A group cap already exists; the source's "presupuesto por tenant/día" is additive, not a replacement. Note the cycle runs per `(tenant, agent)` scope with a JSON sidecar — a per-tenant/day call counter needs a home (sidecar vs. SQLite `GateReceipt` table).
- The 0.75 threshold and the default distill model are from the FEAT-390 text; FEAT-889 may have changed them — verify in code. [cross-lane: type=grep, intent=current cosine threshold constant and distill model default in memory/dream/models.py / runner.py]
