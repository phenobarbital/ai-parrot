---
id: F006
query_id: Q006
type: read
intent: "Does a GROUP work as an array row in the web app?"
executed_at: 2026-12-23T02:50:00Z
duration_ms: 0
parent_id: null
depth: 0
---

# F006 — Does a GROUP work as an array row in the web app?

## Summary

It renders, with three defects, all reproduced on the real components. (1) Typing "AAA" in row 1 also writes a root answer item="AAA", because handleChildChange calls formCtx.onchange with the bare child id. (2) validateForm returns no error for the children of a GROUP row. (3) For a plain ARRAY, validateForm does raise "names[0]: This field is required", but handleSubmit keeps only errors whose id is a visible field id, so "names[0]" is dropped and the form is submitted. Defect 3 affects Array fields today.

## Citations

- repo: navigator-svelte @ 37ce3db5d
  path: `src/lib/formbuilder/fields/group-field.svelte`
  lines: 78-86
  symbol: `handleChildChange`

- repo: navigator-svelte @ 37ce3db5d
  path: `src/lib/formbuilder/domain/validator.ts`
  lines: 313-345
  symbol: `collectFieldErrors`

- repo: navigator-svelte @ 37ce3db5d
  path: `src/lib/formbuilder/components/form-builder.svelte`
  lines: 417, 462-489
  symbol: `handleSubmit`

## Notes

`duration_ms` was not measured. Line numbers are those of the commit cited with each repository.
