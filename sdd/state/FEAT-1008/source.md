---
kind: file
jira_key: null
fetched_at: 2026-12-10T12:45:57Z
summary_oneline: Reuse research over the FEAT-1008 spec (ontology-knowledge-planes) — what already exists in the codebase for each module
---

Source file: `sdd/specs/ontology-knowledge-planes.spec.md` (FEAT-1008, status draft, on origin/dev).

Request (Jesus Lara, 2026-12-10): run the research over FEAT-1008 to determine which things in the
codebase do not need to be built and can be reused. FEAT-998 had exactly this problem: it ended up
creating things that already existed or were partially declared.

Scope of the research, per piece the spec proposes as new:

- (a) `PlaneDef` / the `planes` ontology section — existing plane, namespace or layer declarations.
- (b) `FederatedOntologyStore` — existing composition, overlay or tenant/layer routing over the graph store contracts.
- (c) availability rules — existing skip / stale-plane handling.
- (d) `PlanePageResolver` — an existing reader of wikitoolkit plane pages usable by an agent without a repository.
- (e) references from a graph node to an external document — an existing convention.
- (f) per-store tenant mapping and templates.
- (g) `OntologyCache` invalidation (spec Q4).
- (h) connection indirection per environment (spec Q2).
- The two facts the spec left unverified: the keys of a `BaseWikiStore.get_page` row, and whether `edges_incident` returns inbound edges.

Expected result: per module M1–M6, what is reused as is, what is extended and what is new, with the
Necessity Ladder rung corrected and the size estimate revised, plus concrete amendments to the spec.
The FEAT-ID is reused (FEAT-1008): this is research over an already reserved spec.
