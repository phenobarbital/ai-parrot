---
id: FW-002
query_id: Q024
type: wiki_query
intent: "Orient: tenant ontology overlay, concept catalog and schema overlay."
executed_at: 2026-12-10T12:49:57Z
duration_ms: 0
parent_id: null
depth: 1
---

# FW-002 — Ontology layering by owner already exists at the schema level: YAML chain plus per-tenant PG overlay (FEAT-159)

## Summary

`TenantOntologyManager` already composes ontology *definitions* in layers per tenant: the YAML chain (base → domain → client) and, through the async `resolve_with_overlay()`, approved concept rows and approved schema-overlay rows, merged by `OntologyMerger.merge_with_overlay()`. Two services with reader interfaces feed it (`ConceptCatalogService`, `SchemaOverlayService`). This is the place where a `planes` section merges per layer for free — a plane declared in a client YAML or in a schema overlay reaches `MergedOntology` through the existing merge. It layers the **schema**, not graph instance data: nothing here shadows a graph document by `_id`.

## Citations

- path: `packages/ai-parrot/src/parrot/knowledge/ontology/tenant.py`
  lines: 48-58
  symbol: `TenantOntologyManager.__init__`
  wiki_page_id: sym:packages/ai-parrot/src/parrot/knowledge/ontology/tenant.py#TenantOntologyManager.__init__ (score 0.84)
  excerpt: |
    # FEAT-159 (TASK-1098): optional PG overlay services
    schema_overlay_service: "SchemaOverlayService | None" = None,
- path: `packages/ai-parrot/src/parrot/knowledge/ontology/tenant.py`
  lines: 92-172
  symbol: `TenantOntologyManager.resolve`
  excerpt: |
    if tenant_id in self._cache:
        return self._cache[tenant_id]
- path: `packages/ai-parrot/src/parrot/knowledge/ontology/tenant.py`
  lines: 208-268
  symbol: `TenantOntologyManager.resolve_with_overlay`
  excerpt: |
    cache_key = f"overlay:{tenant_id}"
    overlay_defs: list[OntologyDefinition] = []
    merged = self._merger.merge_with_overlay(yaml_paths, overlay_defs)
- path: `packages/ai-parrot/src/parrot/knowledge/ontology/tenant.py`
  lines: 183-195
  symbol: `TenantOntologyManager.invalidate`
  excerpt: |
    def invalidate(self, tenant_id: str | None = None) -> None:
- path: `sdd/tasks/completed/TASK-1098-tenant-ontology-manager-extension.md`
  lines: -
  wiki_page_id: file:sdd/tasks/completed/TASK-1098-tenant-ontology-manager-extension.md (score 1.00)
  excerpt: |
    Call merger.merge_with_overlay(yaml_paths, [pg_overlay_concepts, pg_overlay_schema]) instead of merger.merge(yaml_paths).
- path: `sdd/specs/topic-authority-ontology.spec.md`
  lines: -
  wiki_page_id: file:sdd/specs/topic-authority-ontology.spec.md
  excerpt: |
    Existing YAML layering preserved: PG overlay is composed as an additional layer in the merger
    Non-goal: Cross-tenant concept/overlay sharing. Each tenant's catalog and overlay are isolated.

## Notes

- `resolve()` (sync, YAML only) and `resolve_with_overlay()` (async, + PG) are two entry points with two cache keys (`<tenant>` and `overlay:<tenant>`). FEAT-1008 must say which one carries `planes`; if only one does, the other silently serves an ontology without planes.
- FEAT-159 lists cross-tenant sharing as a non-goal. A shared base plane read by every tenant is the opposite stance at the instance level; the spec should state that it does not reopen FEAT-159's isolation for concept/overlay rows.
- [cross-lane: type=read, intent=confirm merge_with_overlay / merge_definitions merge an unknown top-level section such as planes, or whether the merger needs a per-section rule (merger.py:150-280)]
