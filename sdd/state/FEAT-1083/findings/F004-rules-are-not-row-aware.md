---
id: F004
query_id: Q004
type: read
intent: "Do conditions run inside a row?"
executed_at: 2026-12-23T02:50:00Z
duration_ms: 0
parent_id: null
depth: 0
---

# F004 — Do conditions run inside a row?

## Summary

No engine evaluates a rule per row. The server resolver iterates iter_all_fields(), which skips item_template. In the web app a conditional child of an array row was drawn although its condition was false (reproduced by mounting the real form-builder.svelte). The web calculation engine also skips itemTemplate explicitly.

## Citations

- repo: ai-parrot @ 9cb360c9a0
  path: `packages/parrot-formdesigner/src/parrot_formdesigner/services/rule_evaluator.py`
  lines: 617-637
  symbol: `RuleEvaluator.resolve`

- repo: ai-parrot @ 9cb360c9a0
  path: `packages/parrot-formdesigner/src/parrot_formdesigner/core/resolution.py`
  lines: 28
  symbol: `resolve_rule_references`

- repo: navigator-svelte @ 37ce3db5d
  path: `src/lib/formbuilder/domain/condition-engine.ts`
  lines: 303
  symbol: `evaluateCondition`

- repo: navigator-svelte @ 37ce3db5d
  path: `src/lib/formbuilder/domain/calc-engine.ts`
  lines: 27-42
  symbol: `flatten`

- repo: ai-parrot @ 9cb360c9a0
  path: `packages/parrot-formdesigner/src/parrot_formdesigner/core/constraints.py`
  lines: 229-241
  symbol: `DependencyRule effects`

## Notes

`duration_ms` was not measured. Line numbers are those of the commit cited with each repository.
