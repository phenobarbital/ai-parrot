---
id: F005
query_id: Q005
type: read
intent: "What can the web designer and the rep screen do today?"
executed_at: 2026-12-23T02:50:00Z
duration_ms: 0
parent_id: null
depth: 0
---

# F005 — What can the web designer and the rep screen do today?

## Summary

The palette has Group and Array. Array repeats ONE field; the designer deliberately leaves group and array out of its type list. array-field.svelte already adds, removes and numbers rows and keeps a stable key per row. Checklist is an existing example of a palette entry that is not a new field type.

## Citations

- repo: navigator-svelte @ 37ce3db5d
  path: `src/lib/formbuilder/components/designer/FieldRowArrayTemplate.svelte`
  lines: 43-50
  symbol: `FieldRowArrayTemplate`

- repo: navigator-svelte @ 37ce3db5d
  path: `src/lib/formbuilder/domain/designer/field-type-catalog.ts`
  lines: 36, 164-167
  symbol: `field type catalog`

- repo: navigator-svelte @ 37ce3db5d
  path: `src/lib/formbuilder/fields/array-field.svelte`
  lines: 90-105, 121
  symbol: `addItem / removeItem`

## Notes

`duration_ms` was not measured. Line numbers are those of the commit cited with each repository.
