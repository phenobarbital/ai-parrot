---
id: F020
query_id: Q003
type: read
intent: "Operational model of the dream cycle / agent brain: eligibility, cost caps, lease, state, forget drain."
executed_at: 2026-12-03T02:06:00Z
duration_ms: 0
parent_id: FW-003
depth: 1
lane_ids: [FW-004]
---

# F020 — A deterministic pre-LLM filter, a per-cycle LLM cap, a lease and a forget drain already exist in the brain

## Summary

`wiki/memory/dream-cycle.md` and `wiki/memory/agent-brain.md` document the shipped FEAT-889 model. Before any LLM call the cycle already applies a deterministic eligibility rule (`is_eligible`: not consolidated/forgotten, category not in `excluded_categories` — default `["user_preference"]`, not an unverified turn, importance ≥ 5 or a lesson), caps LLM calls at `max_groups_per_cycle=20`, and advances the watermark only to the newest consolidated episode. What does NOT exist: persisted per-stage decisions (only a cycle report), a per-tenant/day budget, dedup, support/session/span admission, or "attach to an existing page without LLM". Scheduling is a single-host `fcntl.flock` lease with a JSON sidecar per tenant; brains are scoped `(tenant, agent)` and per-user brains are an explicit non-goal. The forget chain user-store → queue → episodes marked `forgotten` → `BrainService.drain_forgotten()` deletes derived pages is implemented and is the pattern a schema cascade must join.

## Citations

- path: `wiki/memory/dream-cycle.md`
  lines: 39-71
  symbol: `pipeline`
  excerpt: |
    1. **collect** — pulls the scope's episodes since its last watermark and keeps the eligible ones ...
    2. **cluster** — groups episodes by embedding cosine similarity when an embedding provider is configured; otherwise falls back to grouping by `(category, related_tools)`.
    3. **distill** — one LLM call per group ... A group the model flags `personal_data: true` is **not archived**.
    The watermark advances only to the `created_at` of the newest **consolidated** episode (never `datetime.now()`)

- path: `wiki/memory/dream-cycle.md`
  lines: 73-95
  symbol: `DreamScheduler`
  excerpt: |
    The holder of the `SchedulerLease` on `<brain_root>/dream.lock` runs cycles; other processes stay on standby and retry every `lease_retry_seconds` (default 300s).
    State (watermark, next due time, reinforcement counters) persists as a JSON sidecar (`dream_state.json`) in each tenant scope
    - **Lease protection**: The scheduler uses `fcntl.flock` ... Single-host and Linux-only by construction.

- path: `wiki/memory/dream-cycle.md`
  lines: 134-155
  symbol: `cost-and-limits`
  excerpt: |
    - One LLM call per **group**, never per episode, and capped at `max_groups_per_cycle` per run
    - **Collection is not paginated.** `_collect()` fetches the most recent `_COLLECT_LIMIT` (currently 5000) episodes since the watermark in a single call

- path: `wiki/memory/agent-brain.md`
  lines: 50-82
  symbol: `DreamConfig`
  excerpt: |
    | `importance_threshold` | `int` | 5 | Minimum episode importance for eligibility |
    | `excluded_categories` | `list[str]` | `["user_preference"]` | Episode categories never consolidated |
    | `max_groups_per_cycle` | `int` | 20 | Maximum groups distilled per cycle |
    ... `DreamConfig(heuristic_distill=False)` turns this path off: a runner without a client then consolidates nothing and leaves the watermark in place.

- path: `wiki/memory/agent-brain.md`
  lines: 154-198
  symbol: `forget-derived`
  excerpt: |
    `AgentMemoryToolkit.memory_forget` ... goes through `UnifiedMemoryManager.forget_user_knowledge`, which commits the forget.
    The forget queues its source episodes ... in `user_derivative_forgets`, keyed by the forgetting principal (tenant, agent, user) and the episode.
    `BrainService.drain_forgotten()` runs in the process holding the scheduler lease, under the cycle lock, after every cycle and on every scheduler wake
    - a derived page stays readable until the next drain, a few minutes, and only while the agent runs;

- path: `wiki/memory/agent-brain.md`
  lines: 200-210
  symbol: `gotchas`
  excerpt: |
    - **Personal data is self-reported**: detection relies on the model setting `personal_data`; it is not independently verified
    - **Forgetting deletes whole pages**: `forget_derived` and the drain delete a page even when other episodes contributed
    - **`flock` is single-host/Linux only**
    - **`redact_text` covers secrets, not personal data**

- path: `wiki/memory/agent-brain.md`
  lines: 25-29
  symbol: `public-api`
  excerpt: |
    - [`BrainService`](ref:parrot.memory.dream.service) — the single facade the memory mixin builds
    - [`BrainRegistry`](ref:parrot.memory.dream.scope) — one store per tenant scope
    - [`SchedulerLease`](ref:parrot.memory.dream.lease) — one scheduler per agent across processes
    - [`is_eligible`](ref:parrot.memory.dream.eligibility) — which episodes may be consolidated

## Notes

- Wiki ids: `file:wiki/memory/dream-cycle.md` (score 0.64), `dir:wiki/memory` (1.00, 12 entries).
- The brain is fed by the same brain-side process that holds the lease and is tied to `<brain_root>`; `enable_brain` requires `enable_episodic_memory`. New runners (`SchedulerLease` reuse for `IntentionExpiryRunner` / `SchemaInductionRunner`) would inherit: single host, runs only while the agent process lives, and today only when the brain is enabled. User memory, by contrast, must work with episodic and brain OFF (FW-011) — a lease living under `brain_root` is the wrong home for user-plane runners.
- Existing precedent for the source's guard test "ningún esquema de usuario llega al wiki": `excluded_categories=["user_preference"]`, the prompt's `personal_data` flag and `tests/memory/dream/test_runner_privacy.py`.
- Existing weak point the source should not copy: forgetting deletes the whole derived page (no partial re-derivation). The source's "recalcula soporte → stale → retracted" is stricter than anything shipped.
