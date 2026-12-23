---
id: F010
query_id: Q010
type: read
intent: "What does the Network Ninja importer do with survey blocks?"
executed_at: 2026-12-23T02:50:00Z
duration_ms: 0
parent_id: null
depth: 0
---

# F010 — What does the Network Ninja importer do with survey blocks?

## Summary

A block_type "survey" only sets FormType.SURVEY on the form; the block itself is imported as a normal, non-repeating section. How Network Ninja flattens repetitions in its answer table could not be established.

## Citations

- repo: ai-parrot @ 9cb360c9a0
  path: `packages/parrot-formdesigner/src/parrot_formdesigner/tools/services/networkninja.py`
  lines: 525-532, 922
  symbol: `_map_block_to_section`

- repo: ai-parrot @ 9cb360c9a0
  path: `packages/parrot-formdesigner/src/parrot_formdesigner/core/schema.py`
  lines: 50-65
  symbol: `FormType`

## Notes

`duration_ms` was not measured. Line numbers are those of the commit cited with each repository.
