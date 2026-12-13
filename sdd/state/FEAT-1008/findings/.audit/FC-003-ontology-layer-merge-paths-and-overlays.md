---
id: FC-003
query_id: Q003
type: read
intent: "Existing ontology layering: resolve_with_overlay, merge_with_overlay, concept_catalog and schema_overlay services (FEAT-159)."
executed_at: 2026-12-10T00:00:00Z
duration_ms: 0
parent_id: null
depth: 0
---

# FC-003 — Ontology *schema* is already layered three ways; ontology *data* is not

## Summary

Layering exists for the ontology definition, not for graph documents. `TenantOntologyManager.resolve`
builds a base → domain → client YAML chain and merges it; `resolve_with_overlay` adds two
Postgres-sourced overlay definitions (approved concepts, approved schema overlays) through
`OntologyMerger.merge_with_overlay`, which also enforces that the framework (first) layer cannot be
redefined (`FrameworkOverrideError`). The merger has THREE entry points (`merge`, `merge_definitions`,
`merge_with_overlay`); a new `planes` section must be carried by all three. Covers Q003 and Q017.

## Citations

- path: `packages/ai-parrot/src/parrot/knowledge/ontology/tenant.py`
  lines: 92-181
  symbol: `TenantOntologyManager.resolve`
  excerpt: |
    merged = self._merger.merge(chain)
    ctx = TenantContext(
        tenant_id=tenant_id,
        arango_db=self._db_template.format(tenant=tenant_id),
        pgvector_schema=self._pgvector_template.format(tenant=tenant_id),
        ontology=merged,
    )
    self._cache[tenant_id] = ctx

- path: `packages/ai-parrot/src/parrot/knowledge/ontology/tenant.py`
  lines: 208-278
  symbol: `TenantOntologyManager.resolve_with_overlay`
  excerpt: |
    """Resolve ontology composing YAML chain + PG overlay (async)."""
    cache_key = f"overlay:{tenant_id}"
    if not self._concept_service and not self._schema_service:
        return self.resolve(tenant_id, domain)

- path: `packages/ai-parrot/src/parrot/knowledge/ontology/tenant.py`
  lines: 280-310
  symbol: `TenantOntologyManager._build_yaml_chain`
  excerpt: |
    base_path = self._ontology_dir / self._base_file
    domain_path = self._ontology_dir / self._domains_dir / f"{domain}.ontology.yaml"
    client_path = self._ontology_dir / self._clients_dir / f"{tenant_id}.ontology.yaml"

- path: `packages/ai-parrot/src/parrot/knowledge/ontology/tenant.py`
  lines: 338-375
  symbol: `TenantOntologyManager._build_schema_overlay`
  excerpt: |
    return OntologyDefinition(name=f"pg_schema_{tenant_id}", entities=entities, traversal_patterns=patterns)

- path: `packages/ai-parrot/src/parrot/knowledge/ontology/merger.py`
  lines: 54-54
  symbol: `OntologyMerger.merge`
  excerpt: |
    def merge(self, yaml_paths: list[Path]) -> MergedOntology:

- path: `packages/ai-parrot/src/parrot/knowledge/ontology/merger.py`
  lines: 106-106
  symbol: `OntologyMerger.merge_definitions`
  excerpt: |
    def merge_definitions(self, definitions: list[OntologyDefinition]) -> MergedOntology:

- path: `packages/ai-parrot/src/parrot/knowledge/ontology/merger.py`
  lines: 150-276
  symbol: `OntologyMerger.merge_with_overlay`
  excerpt: |
    def merge_with_overlay(self, yaml_paths: list[Path], overlay_defs: list[OntologyDefinition]) -> MergedOntology:
        """... identifying the framework layer (first YAML path) whose entity/relation/pattern keys
        are immutable. Then merges each overlay definition on top, raising
        FrameworkOverrideError if any overlay attempts to redefine a framework item."""

- path: `packages/ai-parrot/src/parrot/knowledge/ontology/merger.py`
  lines: 403-416
  symbol: `OntologyMerger._merge_search_views`
  excerpt: |
    """Name-keyed union: a later layer's same-named view REPLACES the earlier one wholesale"""
    for name, view_def in source.items():
        target[name] = view_def.model_copy(deep=True)

## Notes

- Reuse verdict, M1: `_merge_planes` modelled on `_merge_search_views` is the right precedent
  (the spec cites it). What the spec does not say: `merge`, `merge_definitions` and
  `merge_with_overlay` each assemble the result — the M1 task must list all three as edit sites, or
  `planes` silently disappears on the overlay path (`resolve_with_overlay`).
- Policy precedent the spec does not use: `merge_with_overlay` makes the framework layer immutable.
  If a client layer may redeclare a base plane by name (repoint `shared` to another store), that is a
  privilege escalation path for a governed agent. The existing `FrameworkOverrideError` rule is the
  ready-made answer; the spec should state whether plane names from the first layer are locked.
- The Postgres overlays (`concept_catalog`, `schema_overlay`) layer *definitions*, sourced from PG
  rows. They are not a data plane and cannot serve graph documents — no reuse for M2.
- `TenantOntologyManager._cache` is keyed by tenant (and `overlay:<tenant>`); `invalidate(tenant_id)`
  at tenant.py:183 clears it. See FC-007 for the cross-process side.
