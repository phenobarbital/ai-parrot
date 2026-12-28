---
id: F014
query_id: Q014
type: read
intent: "Trace caller resolution, physical access and tenant constraints"
executed_at: 2026-12-18T23:30:22Z
duration_ms: 0
parent_id: null
depth: 0
---

# F014 — Trace caller resolution, physical access and tenant constraints

## Summary

Resolution filters entries by grant. SQL checks require matching physical tables and reject unsafe tenant rewrites.

## Citations

- path: `packages/ai-parrot/src/parrot/datacatalog/catalog.py`
  lines: 450-476
  symbol: `resolve`
  excerpt: |
    async def resolve(self, caller: CallerScope) -> CatalogView:
- path: `packages/ai-parrot/src/parrot/datacatalog/catalog.py`
  lines: 508-524
  excerpt: |
    def generation(self) -> int:
- path: `packages/ai-parrot/src/parrot/datacatalog/catalog.py`
  lines: 602-649
  symbol: `authorize_sql`
  excerpt: |
    def authorize_sql(
- path: `packages/ai-parrot/src/parrot/datacatalog/catalog.py`
  lines: 651-694
  symbol: `datasources`
  excerpt: |
    def datasources(self) -> list[BaseModel]:

## Notes

Repository snapshot during research.
