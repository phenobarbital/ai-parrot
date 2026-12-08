---
id: FW-006
query_id: Q038
type: wiki_query
intent: "Overlap with FEAT-704 governance."
executed_at: 2026-12-08T01:39:30Z
duration_ms: 0
parent_id: null
depth: 1
---

# FW-006 — `parrot.semantic` already runs a mandatory, never-fail-open PBAC gate over `DataPlanePolicyGuard`, and owns a model `catalog` module

## Summary

A FEAT-713 research finding dated 2026-11-11 describes `parrot.semantic` on dev as a complete governed layer in the
`ai-parrot-semantic` distribution: a native sqlglot compiler, a fixed-order `GovernancePipeline` (pbac, lineage,
rls, masking, guard), an executor, a signed audit ledger and a guarded dataset hand-off. Its `PbacGate` is
documented as a "two-phase PBAC gate over DataPlanePolicyGuard — never reaches its fail-open branch".
`SemanticLayerToolkit` (prefix `sl`) takes `dataplane_guard`, `rls_registry`, `database_toolkit`, `allow_raw_sql`
and `dataset_manager_factory`. The package has modules named `catalog` and `policy`. An older FEAT-746 finding says
"0/26 tasks started"; the FEAT-713 finding is later and contradicts it.

## Citations

- wiki: `file:sdd/state/FEAT-713/findings/.audit/FW-001-semantic-package-module-map.md` (Q038 score=36.64), `file:sdd/state/FEAT-746/findings/F026-semantic-layer-overlap.md` (score=37.43), `dir:packages/ai-parrot-semantic/src/parrot/semantic/governance` (score=34.73), `file:packages/ai-parrot-semantic/src/parrot/semantic/governance/__init__.py` (score=34.12)

- path: `packages/ai-parrot-semantic/src/parrot/semantic/governance/pbac.py`
  lines: 24-63
  symbol: `PbacGate`
  excerpt: |
    class PbacGate:   # module doc: "Two-phase PBAC gate over DataPlanePolicyGuard — never reaches its fail-open branch."
        async def authorize(

- path: `packages/ai-parrot-semantic/src/parrot/semantic/toolkit.py`
  lines: 38-41
  symbol: `SemanticLayerToolkit`
  excerpt: |
    class SemanticLayerToolkit(AbstractToolkit):
        """Catalog, compile and metric query surface over one governance pipeline."""
        tool_prefix = "sl"

- path: `packages/ai-parrot-semantic/src/parrot/semantic/governance/pipeline.py`
  lines: 136-152
  symbol: `GovernancePipeline.govern`
  excerpt: |
    class GovernancePipeline:      # "Fixed-order request-local governance with exact provenance."

- path: `packages/ai-parrot-semantic/src/parrot/semantic/governance/__init__.py`
  symbol: `governance`
  excerpt: |
    Governance pipeline: PBAC, lineage, RLS push-down, masking, positive guard (spec §3 Module 6).

## Notes

- Line numbers are copied from the FEAT-713 finding (taken with `grep -n` on 2026-11-11); they were not re-read
  in this lane.
- **Meaning for the data catalog — overlap and a pattern.** `PbacGate` is in-repo precedent for decision 1: a
  caller of `DataPlanePolicyGuard` that refuses to reach the guard's `ctx is None` fail-open branch. The catalog
  adapters for `DatabaseToolkit` and `QuerysourceToolkit` can follow the same approach instead of changing the
  guard for every caller.
- **Blast radius addition.** `SemanticLayerToolkit` receives a `database_toolkit` and executes compiled SQL. It is
  a fifth production consumer of the database toolkits that the parent's list (MetricsToolkit, NavigatorToolkit,
  graph adapter, DatabaseAgent) does not name. Compiled SQL validated by the catalog would need the model's
  physical tables to be catalogued, or an explicit exemption.
- **Naming collision.** `parrot.semantic.catalog` exists; so do `querysource/catalog.py` (`SlugCatalog`) and
  `handlers/tools_catalog.py`. A core package named `parrot/catalog/` is ambiguous; `parrot/datacatalog/` or
  similar avoids it.
- **Not a competitor.** The semantic layer governs metric queries over declared models; it does not list or
  categorise datasets per tenant. The metric registry reserves `source.kind = "semantic_metric"` (FEAT-756 spec,
  read by the parent).
- [cross-lane: type=grep, intent=confirm how SemanticLayerToolkit uses `database_toolkit` (which class, which method) and what `parrot/semantic/catalog.py` holds]
