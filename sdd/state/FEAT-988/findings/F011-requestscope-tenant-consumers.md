---
id: F011
query_id: Q024
type: grep
intent: "RequestScope.tenant consumers — size of the multi-tenant RequestScope change."
executed_at: 2026-12-08T00:45:00Z
duration_ms: 0
parent_id: null
depth: 0
lane_id: F011
---

# F011 — `scope.tenant` / `scope_grants(` appear in 24 source files; about half are the memory subsystem's own `scope` object, not `RequestScope`

## Summary

Grep for `scope\.tenant|scope_grants\(` over `packages/*/src` hits 24 files (61 lines). The HTTP-side consumers
of `RequestScope` are in `ai-parrot-server/handlers` (Agent Studio `studio/access.py` 7 hits, metric definitions
handler 6 + model 5, UI surfaces 3 + 2 + 2, `scope.py` 2, `agent_rate_limit.py` 2, `manager/scoped.py` 2,
`studio/_base` 3 + 1, `studio/meta_agent.py` 2, `studio/me.py`, `tools_catalog.py`, `stream.py` 1 each). The
hits under `ai-parrot/src/parrot/memory/**` (user store 5, unified manager 4, episodic 3 + 2 + 2 + 1, dynamics 3,
agent_memory 2, intentions 1) reference a different `scope` type of the memory subsystem. `RequestScope(` is
constructed in `handlers/scope.py` (4 places) and in four core files (`bots/base.py`, `memory/agent_memory/*`,
`memory/episodic/recall.py`).

## Citations

- path: `packages/ai-parrot-server/src/parrot/handlers/studio/access.py`
  lines: 1-1
  symbol: `scope.tenant`
  excerpt: |
    7 matches of scope\.tenant|scope_grants\(

- path: `packages/ai-parrot-server/src/parrot/handlers/metric_definitions.py`
  lines: 63-98
  symbol: `scope.tenant`
  excerpt: |
    if scope.tenant is None and not scope.is_superuser:
    payload = {**body.definition, "tenant": scope.tenant, "owner": user_id}
    return MetricView(global_defs, tenant_defs, tenant=scope.tenant, logger=self.logger).compose()
    existing = await self.store.get(metric_id, tenant=scope.tenant)

- path: `packages/ai-parrot-server/src/parrot/handlers/models/metric_definitions.py`
  lines: 16-16
  symbol: `scope_grants`
  excerpt: |
    from parrot.handlers.scope import RequestScope, scope_grants

- path: `packages/ai-parrot-server/src/parrot/handlers/ui_surfaces.py`
  lines: 1-1
  symbol: `scope.tenant`
  excerpt: |
    3 matches

- path: `packages/ai-parrot-server/src/parrot/handlers/agent_rate_limit.py`
  lines: 1-1
  symbol: `scope.tenant`
  excerpt: |
    2 matches

- path: `packages/ai-parrot-server/src/parrot/manager/scoped.py`
  lines: 1-1
  symbol: `scope.tenant`
  excerpt: |
    2 matches

- path: `packages/ai-parrot/src/parrot/bots/base.py`
  lines: 1-1
  symbol: `RequestScope`
  excerpt: |
    1 construction site of RequestScope(

## Notes

- Data-catalog meaning: **blast radius of the prerequisite feature** (decision 4). Every HTTP consumer uses
  `scope.tenant` as a single value for three different jobs: (a) the *write* target (`payload["tenant"] =
  scope.tenant`), (b) the *read* filter (`tenant = $1`, `MetricView(tenant=...)`), (c) a rate-limit / partition
  key. A set of tenants changes (b) only; (a) and (c) still need one "active" tenant. That argues for an
  additive field (`tenants: frozenset[str]`, with `tenant` kept as the active/default one) rather than changing
  the type of `tenant` — an additive field touches zero existing consumers, and each plane opts in.
- Per-file line numbers were not collected (count-only grep); the citations above with `lines: 1-1` are file-level
  pointers, not line-accurate. Only `handlers/metric_definitions.py` lines were read.
- Whether the `RequestScope(` constructions in core (`bots/base.py`, `memory/*`) are the same class as
  `handlers/scope.py:RequestScope` or a same-named core type was not checked: `handlers/scope.py` lives in
  `ai-parrot-server`, which core cannot import, so a second `RequestScope` in core is likely.
  [cross-lane: type=grep, intent=where is the RequestScope constructed in parrot/bots/base.py and parrot/memory defined — same class as handlers/scope.py or a core twin]
- [citation-check: missing] `packages/ai-parrot/src/parrot/bots/base.py` — no `def`/`class RequestScope` in that file; the citation is a usage site at most, see the synthesis note on the core twin.
