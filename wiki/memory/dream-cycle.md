# Dream Cycle — episodic → wiki brain consolidation

> **Scoped model (FEAT-889).** Brains are now scoped by `(tenant, agent)` under
> `<brain_root>/tenants/<tenant_id>/`, only verified episodes are consolidated, and exactly one
> process per agent runs cycles. See [Agent Brain](./agent-brain.md) for the operational model.

> An offline, periodic "dream cycle" that distills an agent's episodic
> memories into durable semantic knowledge on its personal LLM wiki (its
> **brain**), then retro-feeds that knowledge back into `ask()`.

## The idea

`EpisodicMemoryStore` ([Episodic memory](https://phenobarbital.github.io/ai-parrot/docs/chapters/memory-knowledge/))
accumulates raw evidence of what an agent did and what happened — but that
evidence is eventually pruned by TTL/compaction, and nothing turns recurring
experience into durable, reusable knowledge. The **LLM Wiki**
(`parrot.knowledge.wiki`, see [LLM Wiki](../wiki/llm-wiki.md)) can hold durable
pages, but it only grows when an agent explicitly calls `wiki_remember`.

The dream cycle is the missing consolidation stage — working → episodic →
**semantic** — modeled on how sleep consolidates memory in biological
systems: periodically, offline, an agent "dreams" over its recent episodes,
distills the recurring patterns into wiki pages, and wakes up with a
slightly better brain.

## How the pieces map

| Concept | AI-Parrot subsystem | Module |
| --- | --- | --- |
| raw evidence | `EpisodicMemoryStore` | `parrot.memory.episodic` |
| the agent's brain | `BrainStore` (lean LLM-wiki wrapper) | `parrot.memory.dream.brain` |
| one consolidation pass | `DreamCycleRunner` | `parrot.memory.dream.runner` |
| periodic execution + catch-up | `DreamScheduler` | `parrot.memory.dream.scheduler` |
| retro-feed into `ask()` | `UnifiedMemoryManager` fourth section | `parrot.memory.unified.manager` |
| opt-in wiring | `AgentMemoryMixin` with `enable_brain` | `parrot.memory.agent_memory` |

## The pipeline (one cycle)

`DreamCycleRunner.run_cycle()` runs six steps:

1. **collect** — pulls the scope's episodes since its last watermark and keeps
   the eligible ones: not already consolidated, not an excluded category, not an
   unverified conversation turn, and either `importance >= threshold` or carrying
   a `lesson_learned` (see [Agent Brain](./agent-brain.md#what-is-consolidated)).
2. **cluster** — groups episodes by embedding cosine similarity when an
   embedding provider is configured; otherwise falls back to grouping by
   `(category, related_tools)`.
3. **distill** — one LLM call per group (JSON-only contract, same pattern
   as `ReflectionEngine`) produces a title/body/category/confidence; with
   no LLM client configured, a deterministic heuristic (concatenated
   lessons) is used instead, and a group with no lesson is skipped. A group the
   model flags `personal_data: true` is **not archived**. A reply without an explicit `personal_data` is refused and its group retried later. An unknown category becomes `note`. Low-confidence output
   (`< 0.3`) is archived as `category="note"` rather than a `"lesson"`, so it
   never masquerades as a learned rule.
4. **archive** — passes title and body through `redact_text`, then upserts the
   page into the scope's brain via `BrainStore.remember()` — a deterministic page id
   (`mem-<sha1(title::category)>`) makes re-running a crashed cycle safe
   (idempotent, no duplicate pages).
5. **mark** — patches the consolidated episodes with
   `metadata["consolidated_into"] = <page_id>` via
   `AbstractEpisodeBackend.update_metadata()`. Episodes are **never
   deleted** by the dream cycle — existing TTL/compaction keeps pruning
   them on its own schedule.
6. **promote** — a page reinforced across `org_promotion_cycles` distinct
   cycles is copied into an org-level wiki (`BrainStore.copy_page_to()`)
   with `asserted_by` attribution preserved. This step does not run in Phase 1:
   `BrainService` never passes an organisation brain to the runner.

The watermark advances only to the `created_at` of the newest **consolidated**
episode (never `datetime.now()`), so anything deferred by the per-cycle group
cap is picked up on the next run.

### Deterministic clustering (FEAT 942)

This amends the cluster step of the scoped model of FEAT 889. `DreamConfig.deterministic_clustering` defaults to
`False`, which keeps the greedy single pass over centroids; its result depends on the order of the episodes.

With `True`, embedding clustering uses the connected components of the pairs whose cosine reaches
`similarity_threshold`, so the grouping does not depend on order. Linking is transitive: two dissimilar episodes can
share a group through a third. The cycle report then carries one `cluster` / `clustered` receipt in `gate_receipts`
with the counts `items` and `clusters`. The fallback grouping by `(category, related_tools)` is unchanged, and no
other step changes. Brain receipts live only in the report. See [Consolidation Gate](./consolidation-gate.md).

```python
from parrot.memory.dream.models import DreamConfig

config = DreamConfig(deterministic_clustering=True)
```

## Scheduling — one lease-guarded loop per agent

`DreamScheduler` runs exactly one dream cycle loop per agent across all processes.
The holder of the `SchedulerLease` on `<brain_root>/dream.lock` runs cycles;
other processes stay on standby and retry every `lease_retry_seconds` (default 300s).

State (watermark, next due time, reinforcement counters) persists as a JSON sidecar
(`dream_state.json`) in each tenant scope (`tenants/<tenant_id>/dream_state.json`),
written atomically (temp file + `os.replace`).

- **Lease protection**: The scheduler uses `fcntl.flock` for exclusive locking.
  The kernel releases the lock when the holder exits, so no stale-lock heuristics
  are needed. Single-host and Linux-only by construction.
- **Catch-up**: if `next_due` is already in the past at `start()` (the
  server was down when a cycle should have run), one cycle fires
  immediately, after a small random jitter (configurable via `startup_jitter_seconds`).
  `start()` no longer runs a cycle inline — it only starts the background loop.
- **Running flags as crash evidence only**: The `running` / `running_since` flags
  in `dream_state.json` record whether a cycle is in progress; they are not used
  for stale-lock detection (the lease handles that).
- **Backoff**: an aborted cycle (e.g. the wiki store was unreachable)
  reschedules at `interval / failure_backoff_divisor` instead of the full
  interval (default divisor is 4).

## Retrieval — retro-feeding `ask()`

`UnifiedMemoryManager` reads the brain through
`BrainService.search(query, tenant_id, max_tokens)` with the server-resolved
tenant of the request; it holds no `BrainStore`. The service runs an FTS search
(budgeted with `pack_results`) over that tenant's scope only. A brain failure
degrades to an empty result (WARNING logged) — it never breaks `ask()`.

*Note: Organisation-level brain promotion is gated for Phase 2 (FEAT-571).*

## Turning it on

The brain is enabled through the FEAT-892 `AgentMemoryMixin`. `enable_brain`
implies episodic storage, so no second flag is needed:

```python
from parrot.bots import BasicAgent

class MyAgent(BasicAgent):
    enable_brain = True  # brain_service is available after configure()
```

The `BrainService` is built lazily on `configure()` and started as part of the
agent lifecycle. It is reachable via `agent.brain_service`. See
[Agent Memory](./agent-memory.md) for the full integration details and
[Agent Brain](./agent-brain.md) for the operational model.

**No `LongTermMemoryMixin`**: The old FEAT-390 mixin has been removed. Use
`AgentMemoryMixin` with `enable_brain=True` instead.

## Notes

- The brain's `wiki.db` uses the exact same SQLite format as
  `LLMWikiToolkit` / the `wikitoolkit` CLI — `BrainStore` is a lean
  wrapper over `create_wiki_store()`, not a new storage format, so a
  brain-enabled agent's pages are fully inspectable with
  `wikitoolkit page <id>` or `wikitoolkit query`.
- One LLM call per **group**, never per episode, and capped at
  `max_groups_per_cycle` per run — cost stays bounded regardless of
  episode volume.
- No new external dependencies: `aiosqlite`, `pydantic>=2`, `faiss-cpu`, and
  `redis`/`asyncpg` (for the corresponding episodic backends) were already
  project dependencies.
- Importing `parrot.memory` never touches the wiki plane / `aiosqlite`
  unless a brain symbol is actually used — the dream package's exports
  are resolved lazily (PEP 562), the same pattern `parrot.knowledge.wiki`
  uses for its own exports.

### Known limitations

- **Collection is not paginated.** `_collect()` fetches the most recent
  `_COLLECT_LIMIT` (currently 5000) episodes since the watermark in a
  single call — `AbstractEpisodeBackend.get_recent()` has no
  offset/cursor. If more than that many *ineligible* episodes accumulate
  between dream cycles for one agent, older eligible episodes further
  back in that backlog can be starved until the backlog shrinks. This is
  a known, accepted boundary of the current read-path contract (not a bug
  fixed in this feature) — worth tracking for very high-volume agents or
  long brain-disabled periods before re-enabling.

## Read next

- [LLM Wiki](../wiki/llm-wiki.md) — the underlying wiki architecture the brain
  wiki reuses.
- [Memory & Knowledge](https://phenobarbital.github.io/ai-parrot/docs/chapters/memory-knowledge/) — episodic memory
  and the unified long-term memory layer this feature extends.
