---
id: F011
query_id: Q011
type: read
intent: "Which other channels can fill an ARRAY?"
executed_at: 2026-12-23T02:50:00Z
duration_ms: 0
parent_id: null
depth: 0
---

# F011 — Which other channels can fill an ARRAY?

## Summary

None of those checked. HTML5 uses the no-input renderer, A2UI lowers ARRAY to a notice, Adaptive Card has no mapping, and PDF and Telegram list it as unsupported.

## Citations

- repo: ai-parrot @ 9cb360c9a0
  path: `packages/parrot-formdesigner/src/parrot_formdesigner/renderers/html5.py`
  lines: 381
  symbol: `ARRAY renderer`

- repo: ai-parrot @ 9cb360c9a0
  path: `packages/parrot-formdesigner/src/parrot_formdesigner/renderers/a2ui.py`
  lines: 238
  symbol: `ARRAY lowering`

## Notes

`duration_ms` was not measured. Line numbers are those of the commit cited with each repository.
