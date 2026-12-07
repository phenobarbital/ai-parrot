---
id: FC-010
query_id: Q035
type: read
intent: "Context assembly: block names and token budgets (where pending_intentions / user_schemas blocks would go)."
executed_at: 2026-12-03T02:09:00Z
duration_ms: 0
parent_id: null
depth: 0
---

# FC-010 — prepare_memory → prepare_context → assemble_candidates: four hard-coded sections, all-or-nothing packing

## Summary

`AgentMemoryMixin.prepare_memory` delegates to `UnifiedMemoryManager.prepare_context`, which gathers four
candidate lists concurrently (episodic, skills, user, brain) and packs them in `ContextAssembler.
assemble_candidates`. Sections are a HARD-CODED dict (`episodic`, `skills`, `brain`, `user_knowledge`) with a
`candidate_type → section` map; a candidate is included whole or omitted; a candidate whose `scope` is not
equal to the request scope is dropped. User knowledge is served via `UserMemoryStore.profile` (lexical rank,
`limit=user_max_records`) and rendered as `"<kind>: <json value>"`. With `user_priority == "high"` the user
section is packed first under its own cap. New `pending_intentions` / `user_schemas` blocks therefore need:
new `MemoryCandidate.candidate_type` values (or reuse of `"user"` with a distinct `source`), new section keys
and weights, new fields on `MemoryContext`, and new `_get_*_candidates` tasks. Note `prepare_context` is
query-driven; a `due` intention must be injected regardless of lexical overlap with the query, which the
current profile ranking does not do.

## Citations

- path: `packages/ai-parrot/src/parrot/memory/agent_memory/mixin.py`
  lines: 83-103
  symbol: `AgentMemoryMixin.prepare_memory`
  excerpt: |
    manager = self._memory_manager
    if manager is None:
        ...
        return MemoryContext(tokens_budget=budget)
    self._bind_skill_registry(manager)
    return await manager.prepare_context(query, scope=scope)

- path: `packages/ai-parrot/src/parrot/memory/unified/manager.py`
  lines: 230-258
  symbol: `UnifiedMemoryManager.prepare_context`
  excerpt: |
    episodic_task = self._get_episodic_candidates(query, scope)
    skills_task = self._get_skill_candidates(query, scope)
    user_task = self._get_user_candidates(query, scope)
    brain_task = self._get_brain_candidates(query, scope)
    candidate_groups = await asyncio.gather(episodic_task, skills_task, user_task, brain_task)
    context = self._assembler.assemble_candidates(candidates, scope=scope)

- path: `packages/ai-parrot/src/parrot/memory/unified/manager.py`
  lines: 984-1000
  symbol: `UnifiedMemoryManager._get_user_candidates`
  excerpt: |
    if not self.config.enable_user_memory or self.user_memory_store is None or scope.user_id is None:
        return []
    knowledge = await self.user_memory_store.profile(scope=scope, query=query[:MAX_QUERY_CHARS],
        limit=self.config.user_max_records)

- path: `packages/ai-parrot/src/parrot/memory/unified/manager.py`
  lines: 1202-1213
  symbol: `UnifiedMemoryManager._user_candidate`
  excerpt: |
    return MemoryCandidate(scope=scope, memory_id=knowledge.knowledge_id,
        content_version=str(knowledge.revision), source="user_memory",
        text=f"{knowledge.kind}: {value}", relevance=relevance, candidate_type="user")

- path: `packages/ai-parrot/src/parrot/memory/unified/context.py`
  lines: 125-170
  symbol: `ContextAssembler.assemble_candidates`
  excerpt: |
    section_candidates: dict[str, list[MemoryCandidate]] = {"episodic": [], "skills": [], "brain": [], "user_knowledge": []}
    section_for_type = {"episodic": "episodic", "skill": "skills", "brain": "brain", "user": "user_knowledge"}
    for candidate in candidates:
        if candidate.scope != scope or not candidate.text:
            continue
        if section == "user_knowledge" and scope.user_id is None:
            continue

- path: `packages/ai-parrot/src/parrot/memory/unified/context.py`
  lines: 255-286
  symbol: `ContextAssembler.assemble_candidates`
  excerpt: |
    if self.config.user_priority == "high" and "user_knowledge" in weights:
        user_cap = self.config.user_context_tokens
        if user_cap is None:
            user_cap = int(budget * weights["user_knowledge"])
        user_budget = min(user_cap, budget)
    ...
    ordered_sections = ("episodic", "skills", "brain", "user_knowledge")

- path: `packages/ai-parrot/src/parrot/memory/unified/models.py`
  lines: 172-254
  symbol: `MemoryConfig`
  excerpt: |
    user_max_records: int = Field(default=20, ge=0, le=100)
    user_context_tokens: int | None = Field(default=None, ge=0)
    user_priority: Literal["high", "normal"] = "normal"
    brain_weight: float = Field(default=0.20, ...)
    user_weight: float = Field(default=0.20, ...)

- path: `packages/ai-parrot/src/parrot/memory/unified/manager.py`
  lines: 323-369
  symbol: `UnifiedMemoryManager.record_event`
  excerpt: |
    if event.kind == "tool":
        return await self._record_tool_event(event)
    if event.kind in {"response", "user_knowledge"}:
        user_statuses, user_ids, user_failures = await self._record_user_knowledge(event)

## Notes

`context.py` lines 200-390 were only partially read (packing helpers); `MemoryContext` / `MemoryCandidate`
field lists in `unified/models.py` were not read in full — verify their Literals before adding types.
`commit_memory_exposure` states user facts carry no dynamics attribution (see FC-012).
