---
id: F002
query_id: Q002
type: read
intent: "Is there already a repeating field type?"
executed_at: 2026-12-23T02:50:00Z
duration_ms: 0
parent_id: null
depth: 0
---

# F002 — Is there already a repeating field type?

## Summary

FieldType.ARRAY exists and repeats one item_template, which may be a GROUP with children. FormField forbids unknown keys. field_id is unique in the whole tree, item_template included, so a child id never collides with a top-level one. min_items and max_items already exist. DependencyRule effects are show, hide, require and disable: none of them multiplies a field.

## Citations

- repo: ai-parrot @ 9cb360c9a0
  path: `packages/parrot-formdesigner/src/parrot_formdesigner/core/schema.py`
  lines: 95-172
  symbol: `FormField`

- repo: ai-parrot @ 9cb360c9a0
  path: `packages/parrot-formdesigner/src/parrot_formdesigner/core/schema.py`
  lines: 305-335
  symbol: `walk_fields`

- repo: ai-parrot @ 9cb360c9a0
  path: `packages/parrot-formdesigner/src/parrot_formdesigner/core/schema.py`
  lines: 556
  symbol: `_validate_unique_identity`

- repo: ai-parrot @ 9cb360c9a0
  path: `packages/parrot-formdesigner/src/parrot_formdesigner/core/constraints.py`
  lines: 216-241
  symbol: `DependencyRule`

- repo: ai-parrot @ 9cb360c9a0
  path: `packages/parrot-formdesigner/src/parrot_formdesigner/core/constraints.py`
  lines: 51-52
  symbol: `FieldConstraints`

## Notes

`duration_ms` was not measured. Line numbers are those of the commit cited with each repository.
