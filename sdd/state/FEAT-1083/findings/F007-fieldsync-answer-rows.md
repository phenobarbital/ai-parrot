---
id: F007
query_id: Q007
type: read
intent: "How would a loop answer be stored today?"
executed_at: 2026-12-23T02:50:00Z
duration_ms: 0
parent_id: null
depth: 0
---

# F007 — How would a loop answer be stored today?

## Summary

project_answers writes one row per root key, so a loop would be ONE form_data row holding the whole list as JSON. The key of form_data and form_data_revisions in the shape FieldSync creates is (submission_id, column_name, column_id) and column_id is a rank, so several rows per question fit the key. form_information.data keeps the complete answer. helpers/nextstop/answers.py joins the answer rows by submission. Between projection and table, answer_records copies only the fields FsAnswerRecord declares.

## Citations

- repo: fieldsync @ 21f9a9ea7
  path: `fieldsync/domains/execution/submission_records.py`
  lines: 131-215
  symbol: `project_answers`

- repo: fieldsync @ 21f9a9ea7
  path: `fieldsync/domains/execution/submission_records.py`
  lines: 50-67
  symbol: `FormDataRow`

- repo: fieldsync @ 21f9a9ea7
  path: `fieldsync/domains/execution/form_tables/submit_source.py`
  lines: 107-110
  symbol: `answer_records`

- repo: fieldsync @ 21f9a9ea7
  path: `fieldsync/domains/execution/form_tables/mapper.py`
  lines: 417-436
  symbol: `_answer_rows`

- repo: fieldsync @ 21f9a9ea7
  path: `fieldsync/domains/execution/form_tables/revisions.py`
  lines: 24, 316, 385
  symbol: `NEW_COLUMNS`

- repo: fieldsync @ 21f9a9ea7
  path: `fieldsync/domains/execution/form_tables/copy.py`
  lines: 59
  symbol: `DATA_KEY`

- repo: fieldsync @ 21f9a9ea7
  path: `fieldsync/helpers/submission_reads.py`
  lines: 70
  symbol: `answer_rows_sql`

- repo: fieldsync @ 21f9a9ea7
  path: `fieldsync/helpers/nextstop/answers.py`
  lines: 90
  symbol: `answers join`

## Notes

`duration_ms` was not measured. Line numbers are those of the commit cited with each repository.
