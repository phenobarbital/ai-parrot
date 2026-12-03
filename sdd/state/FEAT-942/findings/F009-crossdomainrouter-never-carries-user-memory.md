---
id: F009
query_id: Q036
type: read
intent: "CrossDomainRouter source: default sharing policy for user-scoped data."
executed_at: 2026-12-03T02:10:00Z
duration_ms: 0
parent_id: null
depth: 0
lane_ids: [FC-011]
---

# F009 — CrossDomainRouter only routes EPISODIC WARNINGS on the legacy path; user memory is never shared

## Summary

Source claim MISLEADING. `CrossDomainRouter` is an in-memory registry of agent expertise descriptions that
returns up to 2 same-tenant agents by cosine similarity. Its only consumer is
`UnifiedMemoryManager._get_episodic_warnings` — the legacy `get_context_for_query` path — and only when a
router is injected. The agent-owned `prepare_context` path does not use it at all, and user knowledge is
keyed by `(tenant_id, agent_id, user_id)` so it is already invisible to every other agent. Hence
"`CrossDomainRouter` no los comparte salvo opt-in / deny-by-default para esquemas" needs no router change:
schemas stored under the same triple are isolated by construction. The real open question is the opposite
one — whether a schema or intention should EVER be visible to a second agent of the same tenant (the
source's "sin `agent_id`, para el tenant si la política lo permite" has no existing mechanism: `agent_id`
is NOT NULL in every user table and in `_require_identity`).

## Citations

- path: `packages/ai-parrot/src/parrot/memory/unified/routing.py`
  lines: 39-61
  symbol: `CrossDomainRouter`
  excerpt: |
    """Routes memory queries to relevant agent namespaces for multi-agent sharing.
    Maintains an in-memory registry of agent expertise descriptions. ...
    similarity_threshold: float = Field(default=0.5, ge=0.0, le=1.0)
    cross_domain_decay: float = Field(default=0.6, ge=0.0, le=1.0)
    max_relevant_agents: int = Field(default=2, ge=1)

- path: `packages/ai-parrot/src/parrot/memory/unified/routing.py`
  lines: 135-202
  symbol: `CrossDomainRouter.find_relevant_agents`
  excerpt: |
    tenant_id: The calling agent's tenant (cross-tenant sharing is forbidden).
    ...
    # Enforce tenant boundary
    if expertise.tenant_id != tenant_id:

- path: `packages/ai-parrot/src/parrot/memory/unified/manager.py`
  lines: 663-699
  symbol: `UnifiedMemoryManager._get_episodic_warnings`
  excerpt: |
    When a ``cross_domain_router`` is configured, also retrieves warnings
    ...
    # Cross-domain routing (optional, never blocks main flow)
    if self._cross_domain_router is None:
        return local_warnings

- path: `packages/ai-parrot/src/parrot/memory/user/store.py`
  lines: 877-884
  symbol: `UserMemoryStore._require_identity`
  excerpt: |
    def _require_identity(scope: MemoryRequestScope) -> tuple[str, str, str]:

## Notes

Grep `CrossDomainRouter|find_relevant_agents` over `packages/ai-parrot/src/parrot`: hits only in
`unified/routing.py` and `unified/manager.py` (lines 44, 82, 97, 106, 119, 131, 666, 695). The Impact row
"`parrot/memory/unified` (`CrossDomainRouter`) — Modified" in the source can be dropped or reduced to a
guard test.
