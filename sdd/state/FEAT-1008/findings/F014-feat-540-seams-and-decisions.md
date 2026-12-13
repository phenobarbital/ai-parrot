---
id: F014
query_id: Q030
type: wiki_query
intent: "Recorded decisions that govern the ontology store contracts and wiki federation."
executed_at: 2026-12-10T12:49:57Z
duration_ms: 0
parent_id: null
depth: 1
---

# F014 — FEAT-540 owns the graph-store seams and left TenantContext naming unresolved; no decision-plane record surfaced for federation of graph stores

## Summary

`graphindex-core-seams.spec.md` (FEAT-540, approved, 34/34 tasks done per FEAT-824's research) is the owner of the ontology graph-store contract: typed traversals, declared patterns keyed by query dialect, and a dialect-explicit dynamic query path that fails closed. Two of its recorded positions bind FEAT-1008: a store is dialect-bound (so a federated store over mixed backends must route a pattern to a member whose dialect has it, and cannot run one dynamic query across members), and renaming `TenantContext.arango_db` / `pgvector_schema` was escalated and not done (so per-plane tenant mapping cannot assume a neutral field exists). The query for recorded decisions returned research findings and specs only — no ADR or decision-plane page about composing or federating graph stores.

## Citations

- path: `sdd/specs/graphindex-core-seams.spec.md`
  lines: -
  symbol: `FEAT-540 §1 Goals G7-G8, Non-Goals`
  wiki_page_id: file:sdd/state/FEAT-824/findings/F030-feat-540-graph-store-seams-are-the-plug-in-point.md (score 1.00, query "knowledge plane contracts registries backend neutral FEAT-540")
  excerpt: |
    G8 — The ontology graph store has a backend-neutral contract: typed operations for every traversal core code performs,
         ... declared traversal patterns keyed by query dialect, and a dialect-explicit dynamic query path that fails closed.
    Non-goal: Renaming TenantContext.arango_db / pgvector_schema (escalated, §8 Q1).

- path: `packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py`
  lines: 165-171
  symbol: `OntologyTraversalStore.execute_query`
  excerpt: |
    """Run a traversal pattern declared for this store dialect."""
    async def execute_query(self, ctx: TenantContext, query: DynamicQuery) -> list[dict[str, Any]]:
        """Execute a dialect-bound dynamic query."""

- path: `sdd/specs/helixdb-provider.spec.md`
  lines: -
  wiki_page_id: file:sdd/specs/helixdb-provider.spec.md (score 0.68)
  excerpt: |
    Feature Specification: HelixDB graph provider (FEAT-670 — plugs into the FEAT-540 seams)

## Notes

- Merged from lanes: FW-008.
- This finding rests on FEAT-824's research digest of the FEAT-540 spec, not on a direct read of `graphindex-core-seams.spec.md`; the 34/34 figure is as of 2026-11-06.
- Absence claim is weak: one lexical query. `wikitoolkit spec` / `adr` commands exist and were not run against FEAT-540 or FEAT-824.
- [cross-lane: type=read, intent=read contracts.py:106-171 for the dialect attribute and pattern-lookup signature a federated store must honour per member]
- [cross-lane: type=grep, intent=TenantContext fields used by each store (ctx.arango_db, ctx.tenant_id) to settle per-plane tenant mapping]
