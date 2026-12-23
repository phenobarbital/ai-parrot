---
id: F003
query_id: Q003
type: read
intent: "Does the server validate the rows of an ARRAY?"
executed_at: 2026-12-23T02:50:00Z
duration_ms: 0
parent_id: null
depth: 0
---

# F003 — Does the server validate the rows of an ARRAY?

## Summary

No. Reproduced with the real FormValidator, 3.0.2 (installed) and 3.1.2 (dev), ARRAY of GROUP with a required text and a required number (min 0): [{}], a missing required child, "abc" in the number, -5, and an unknown key in a row are all valid=True. A count answer of 3 with one row is also valid. Only min_items / max_items are enforced. _coerce_value returns the list untouched.

## Citations

- repo: ai-parrot @ 9cb360c9a0
  path: `packages/parrot-formdesigner/src/parrot_formdesigner/services/validators.py`
  lines: 275
  symbol: `FormValidator.validate`

- repo: ai-parrot @ 9cb360c9a0
  path: `packages/parrot-formdesigner/src/parrot_formdesigner/services/validators.py`
  lines: 1089-1092
  symbol: `_coerce_value`

- repo: ai-parrot @ 9cb360c9a0
  path: `packages/parrot-formdesigner/src/parrot_formdesigner/services/validators.py`
  lines: 1703-1728
  symbol: `_collect_nested_fields`

- repo: ai-parrot @ 9cb360c9a0
  path: `packages/parrot-formdesigner/src/parrot_formdesigner/services/validators.py`
  lines: 211-231
  symbol: `ValidationResult`

## Notes

`duration_ms` was not measured. Line numbers are those of the commit cited with each repository.
