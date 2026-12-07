---
id: F021
query_id: Q006
type: wiki_page
intent: "CrossDomainRouter contract: what is shared between agents and how opt-in works."
executed_at: 2026-12-03T02:08:00Z
duration_ms: 0
parent_id: null
depth: 0
lane_ids: [FW-005]
---

# F021 — CrossDomainRouter only picks relevant AGENT NAMESPACES for episodic recall; it has no per-record-type policy to set "deny-by-default for schemas" on

## Summary

Wiki page `file:packages/ai-parrot/src/parrot/memory/unified/routing.py` (score 0.09 in the query, read in full): `CrossDomainRouter` is a Pydantic model holding an in-memory registry of `AgentExpertise(agent_id, tenant_id, domain_description, embedding)`; `find_relevant_agents(query_embedding, current_agent_id, embedding_provider, tenant_id)` returns agents whose expertise is semantically close, enforcing tenant boundaries. It routes episodic queries to other agents' namespaces; it never handles user knowledge. FEAT-892 already states "user knowledge is excluded from that routing and org-brain promotion by default" and user records are keyed `(tenant, agent, user)`. The source's "Modified: CrossDomainRouter deny-by-default para esquemas" therefore has no code to modify: isolation follows from keeping schemas in the user store's scope, and the only deliverable is a guard test. FEAT-390 also lists `CrossDomainRouter` as untouched.

## Citations

- path: `packages/ai-parrot/src/parrot/memory/unified/routing.py`
  lines: wiki outline + module docstring
  symbol: `CrossDomainRouter`
  excerpt: |
    class CrossDomainRouter: Routes memory queries to relevant agent namespaces for multi-agent sharing.
        def register_agent_expertise(self, agent_id, tenant_id, domain_description)
        def find_relevant_agents(self, query_embedding, current_agent_id, embedding_provider, tenant_id)
    Agent expertise embeddings are computed on-the-fly from domain descriptions
    and cached in-memory. Tenant boundaries are strictly enforced.

- path: `packages/ai-parrot/src/parrot/memory/unified/routing.py`
  lines: wiki outline
  symbol: `AgentExpertise`
  excerpt: |
    class AgentExpertise(BaseModel):
        agent_id: str
        tenant_id: str
        domain_description: str
        embedding: list[float] | None = None

- path: `sdd/specs/agent-memory-mixin.spec.md`
  lines: 130
  symbol: `scope-rule`
  excerpt: |
    ... user knowledge identity is `(tenant_id, agent_id, user_id)` across sessions and independent of model.
    Apply scope before top-k, in fallback retrieval and caches. Cross-agent episodic sharing keeps explicit
    routing policy; user knowledge is excluded from that routing and org-brain promotion by default.

- path: `sdd/specs/dream-cycle-brain-consolidation.spec.md`
  lines: 75
  symbol: `non-goal`
  excerpt: |
    - Cross-agent episodic sharing changes (`CrossDomainRouter` untouched).

## Notes

- Wiki ids: `file:packages/ai-parrot/src/parrot/memory/unified/routing.py`, `file:packages/ai-parrot/src/parrot/memory/unified/__init__.py` (1.00), `file:sdd/tasks/completed/TASK-514-cross-domain-router.md` (0.57).
- The source's scope "esquemas por `(tenant_id, user_id)`" would silently make schemas cross-agent within a tenant, which contradicts the shipped identity and the FEAT-892 non-goal "cross-agent profile sharing by default". The source's own edge case ("intenciones con `agent_id` solo visibles para ese agente; sin él, para el tenant si la política lo permite") needs "a policy amendment" per the spec (line 187).
- [cross-lane: type=grep, intent=does UnifiedMemoryManager still instantiate/call CrossDomainRouter on the AgentMemoryMixin path, or only for standalone callers?]
