---
id: FW-005
query_id: Q027
type: wiki_page
intent: "Orient: wiki federation fixes spec and cross-plane edges (FEAT-532)."
executed_at: 2026-12-10T12:49:57Z
duration_ms: 0
parent_id: null
depth: 1
---

# FW-005 — Cross-plane page addressing is already defined: qualified ids and overlay-owned kinds

## Summary

FEAT-566 M13 and FEAT-945 (approved) define how a page in another plane is named and routed: a qualified id `<namespace>::<kind>:<rest>`, or a bare id whose kind belongs to a mounted overlay's `overlay_prefixes` (`_route_bare_overlay_id` → `_prefix_to_namespace`), with neighbours of overlay seeds re-qualified by `_overlay_requalify_neighbors`. The SQL schema plane is mounted this way with `overlay_prefixes=["source", "schema", "table"]`. A `page` value in a graph document should therefore be a wiki page id in this existing grammar, read through `FederatedWikiStore.get_page`, which already resolves the plane from the id — the graph side needs no plane-selection logic of its own for wiki pages.

## Citations

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/federation.py`
  lines: 927-927
  symbol: `FederatedWikiStore._route_bare_overlay_id`
  wiki_page_id: file:sdd/specs/wiki-federation-fixes.spec.md
  excerpt: |
    def _route_bare_overlay_id(self, page_id: str) -> str | None:
- path: `packages/ai-parrot/src/parrot/knowledge/wiki/federation.py`
  lines: 970-970
  symbol: `FederatedWikiStore.get_page`
  excerpt: |
    async def get_page(self, concept_id: str, include_body: bool = True) -> dict[str, Any] | None:
- path: `packages/ai-parrot/src/parrot/knowledge/wiki/federation.py`
  lines: 1102-1102
  symbol: `FederatedWikiStore.neighbors`
  excerpt: |
    async def neighbors(
- path: `sdd/specs/wiki-federation-fixes.spec.md`
  lines: -
  symbol: `FEAT-945 §1-§3`
  excerpt: |
    FederatedWikiStore routes an unqualified page id to an overlay namespace when the id's kind is one of that overlay's overlay_prefixes (FEAT-566 M13)
    mcp_server.py:286 mounts the SQL schema plane with overlay_prefixes=["source", "schema", "table"]
    _BARE_ID_KIND_RE = re.compile(r"^([A-Za-z][A-Za-z0-9_-]*):(?!:)")  # federation.py:77
- path: `packages/ai-parrot/tests/knowledge/wiki/test_federation_overlay.py`
  lines: -
  wiki_page_id: file:tests/knowledge/wiki/test_federation_overlay.py (score 1.00)
  excerpt: |
    Tests for FEAT-566 Module 13: Federation overlay namespace routing.

## Notes

- The wiki page id indexed is `file:tests/knowledge/wiki/test_federation_overlay.py` (repo-root `tests/`), while the related test listed elsewhere lives under `packages/ai-parrot/tests/`; the exact path was not verified in source.
- The spec id in the research plan (FEAT-532) was not found; the federation-fix spec in the wiki is FEAT-945, and overlay routing is FEAT-566 M13.
- A wiki-kind plane in FEAT-1008 maps one-to-one to a `WikiNamespaceConfig` entry; declaring it again as a `PlaneDef` with its own location fields duplicates the namespace declaration.
- [cross-lane: type=read, intent=read WikiNamespaceConfig (wiki/project.py:188-330) and compare its fields with the spec's PlaneDef for kind=wiki]
