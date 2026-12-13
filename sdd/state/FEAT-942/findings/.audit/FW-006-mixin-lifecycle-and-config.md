---
id: FW-006
query_id: Q009
type: wiki_page
intent: "prepare_memory / complete_memory symbol pages and AgentMemoryConfig: the lifecycle hooks and budgets where new blocks and candidates would land."
executed_at: 2026-12-03T02:10:00Z
duration_ms: 0
parent_id: null
depth: 0
---

# FW-006 — The mixin is a thin adapter; blocks and candidates are owned by UnifiedMemoryManager, and extraction is a background task

## Summary

`AgentMemoryMixin.prepare_memory` (mixin.py L83-103) only delegates to `manager.prepare_context(query, scope=scope)` and returns a `MemoryContext`; `complete_memory` (L105-127) returns `None` (no receipt to the caller) and, for `kind == "response"` with an extraction client, runs `_record_in_background` as an owned asyncio task. So (a) the source's new `pending_intentions` / `user_schemas` blocks belong in `UnifiedMemoryManager.prepare_context` + the context assembler, not in the mixin; (b) "el agente confirma el registro" in the same turn cannot rely on `complete_memory` — the write happens after the answer, in the background. `AgentMemoryConfig` has four per-source budgets (`episodic/user/brain/skills_context_tokens`), `max_context_tokens=2000` with 10% headroom, `user_memory_priority`, and flags `enable_episodic_memory`, `enable_user_memory`, `enable_brain`, `memory_dynamics`; no schema/intention flags or budgets exist.

## Citations

- path: `packages/ai-parrot/src/parrot/memory/agent_memory/mixin.py`
  lines: 83-103
  symbol: `AgentMemoryMixin.prepare_memory`
  excerpt: |
    async def prepare_memory(self, query: str, *, scope: MemoryRequestScope) -> MemoryContext:
        manager = self._memory_manager
        if manager is None:
            ...
            return MemoryContext(tokens_budget=budget)
        self._bind_skill_registry(manager)
        return await manager.prepare_context(query, scope=scope)

- path: `packages/ai-parrot/src/parrot/memory/agent_memory/mixin.py`
  lines: 105-127
  symbol: `AgentMemoryMixin.complete_memory`
  excerpt: |
    async def complete_memory(self, event: MemoryEvent) -> None:
        ...
        if event.kind == "response" and (... extraction_client_factory ... or ... extraction_client ...):
            # User extraction is a full provider round trip; it must not delay the answer. The task is
            # owned here and drained by cleanup()/_release_memory_resources().
            task = asyncio.ensure_future(self._record_in_background(manager, event))
            ...
            return
        await manager.record_event(event)

- path: `wiki/memory/agent-memory.md`
  lines: 47-67
  symbol: `AgentMemoryConfig`
  excerpt: |
    | `enable_user_memory` | `bool` | `False` | Enable user knowledge storage and retrieval |
    | `enable_brain` | `bool` | `False` | Enable BrainService integration (requires `enable_episodic_memory` ...) |
    | `max_context_tokens` | `int` | `2000` | Maximum tokens for memory context (ge=0) |
    | `user_context_tokens` | `int` | `600` | Relative allocation and hard token ceiling for user knowledge |
    | `user_memory_priority` | `Literal["high", "normal"]` | `"high"` | Priority for user memory in context |
    | `max_user_records` | `int` | `20` | Maximum profile result count (`0..100`) |

- path: `wiki/memory/agent-memory.md`
  lines: 97-108
  symbol: `packing`
  excerpt: |
    The shared generation budget is `int(max_context_tokens * 0.9)`, preserving 10% headroom. In `high` user-memory
    priority, the `user_context_tokens` ceiling is reserved first within that effective budget.
    The four per-source `*_context_tokens` values determine relative weights normalized across enabled sections.

- path: `wiki/memory/agent-memory.md`
  lines: 120-134
  symbol: `background-extraction`
  excerpt: |
    Completed response writes that extract user knowledge run as owned background tasks. ...
    Each extraction gets a fresh client constructed from the host's resolved LLM configuration ...
    Without that factory, automatic extraction is unavailable; episodic recording continues.
    ... Missing resolvers and tenant mismatches reject the knowledge write.

- path: `wiki/memory/agent-memory.md`
  lines: 31-33
  symbol: `AgentMemoryToolkit`
  excerpt: |
    - [`AgentMemoryToolkit`](ref:parrot.memory.agent_memory.toolkit) — Exposes scoped memory operations

## Notes

- Wiki ids: `sym:packages/ai-parrot/src/parrot/memory/agent_memory/mixin.py#AgentMemoryMixin.prepare_memory` (1.00), `...#AgentMemoryMixin.complete_memory` (0.95), `file:packages/ai-parrot/src/parrot/memory/agent_memory/__init__.py` (1.00).
- `MemoryEvent.kind` is a closed set (`tool`, `response`, `user_knowledge`) per FEAT-892 line 139. The source's `IntentionFilter` "evalúa triggers de evento sobre `MemoryEvent` recientes" has only these three kinds to match on — an `EventTrigger(kind, match)` such as "cuando llegue la factura de X" has no event source in the current contract.
- `MemoryRequestScope` documented fields: tenant, agent, optional user/session/room/crew/model, turn id, identity provenance. No timezone is documented; the source assumes "fechas en la zona horaria del scope".
- Explicit, same-turn user acts (list/confirm/reschedule/cancel/forget) fit the `AgentMemoryToolkit` surface (scope bound from runtime), which is where `memory_forget` already lives, rather than the extraction path.
- The 2000-token total with four weights is small: two more blocks (`pending_intentions`, `user_schemas`) compete with a `user_context_tokens` hard ceiling of 600.
- [cross-lane: type=read, intent=agent_memory/models.py — confirm MemoryRequestScope has no timezone field and the exact MemoryEvent.kind Literal; unified/context.py — section names/order in the assembler]
