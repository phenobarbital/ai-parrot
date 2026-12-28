---
id: F029
query_id: Q029
type: read
intent: "Check cataloged slug denial and tenant disambiguation"
executed_at: 2026-12-18T23:30:53Z
duration_ms: 0
parent_id: F008
depth: 1
---

# F029 — Check cataloged slug denial and tenant disambiguation

## Summary

Slug authorization distinguishes tenant matches and cataloged denials before any uncataloged fallback. A semantic binding must preserve that distinction.

## Citations

- path: `packages/ai-parrot-tools/src/parrot_tools/querysource/catalog.py`
  lines: 317-358
  symbol: `_record_authorization`
  excerpt: |
    def _record_authorization(

## Notes

Repository snapshot during research.
