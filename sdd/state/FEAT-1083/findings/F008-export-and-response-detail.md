---
id: F008
query_id: Q008
type: read
intent: "How would a loop answer be exported and shown?"
executed_at: 2026-12-23T02:50:00Z
duration_ms: 0
parent_id: null
depth: 0
---

# F008 — How would a loop answer be exported and shown?

## Summary

A list or dict becomes compact JSON in one CSV/XLSX cell. The XLSX writer creates a single "submissions" sheet, and CSV has no sheets. In the web response detail a composite answer is flattened to "key: value" text, without entry numbers or question labels.

## Citations

- repo: fieldsync @ 21f9a9ea7
  path: `fieldsync/domains/reporting/services.py`
  lines: 726-767
  symbol: `_export_csv_from`

- repo: fieldsync @ 21f9a9ea7
  path: `fieldsync/domains/reporting/services.py`
  lines: 807-845
  symbol: `_export_xlsx_from`

- repo: fieldsync @ 21f9a9ea7
  path: `fieldsync/domains/reporting/field_map.py`
  lines: 135-160
  symbol: `answer_text`

- repo: navigator-svelte @ 37ce3db5d
  path: `src/lib/formbuilder/domain/answer-labels.ts`
  lines: 34-54
  symbol: `formatComposite`

## Notes

`duration_ms` was not measured. Line numbers are those of the commit cited with each repository.
