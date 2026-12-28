---
id: F008
query_id: Q008
type: grep
intent: "Trace QuerySource authorization and filters"
executed_at: 2026-12-18T23:30:12Z
duration_ms: 0
parent_id: null
depth: 0
---

# F008 — Trace QuerySource authorization and filters

## Summary

QuerySource and core consult shared slug keys. Preserve tenant-specific restrictions.

## Citations

- path: `packages/ai-parrot/tests/datacatalog/test_dataset_manager_catalog.py`
  lines: 583
  excerpt: |
    require_filterable=bool((descriptor.get("metadata") or {}).get("catalog_filtered")),
- path: `packages/ai-parrot-tools/src/parrot_tools/querysource/catalog.py`
  lines: 342
  excerpt: |
    for key in view.shared_slug_keys(record.slug, tenant):
- path: `packages/ai-parrot-tools/src/parrot_tools/querysource/catalog.py`
  lines: 354
  excerpt: |
    if view.is_catalogued_slug(record.slug, source_tenant=tenant):
- path: `packages/ai-parrot/src/parrot/datacatalog/catalog.py`
  lines: 545
  excerpt: |
    def shared_slug_keys(self, slug: str, source_tenant: str | None) -> set[str]:
- path: `packages/ai-parrot/src/parrot/datacatalog/catalog.py`
  lines: 674
  excerpt: |
    tenant_keys |= self.shared_slug_keys(entry.payload.slug, entry.source_tenant)

## Notes

Bounded search sample, up to 35 results.
