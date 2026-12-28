---
id: F009
query_id: Q009
type: read
intent: "Do photos inside a row work?"
executed_at: 2026-12-23T02:50:00Z
duration_ms: 0
parent_id: null
depth: 0
---

# F009 — Do photos inside a row work?

## Summary

Partly. Reproduced with the real FieldSync functions: iter_attachment_envelopes finds 1 photo at the top level and 0 inside a row, so it is neither counted nor given a download link. The link itself only holds a field id and one list index, so it cannot name sales[1].photos[2]. On a revision, carry_over_blob_refs skips rows, but the storage step (resolve_occurrences) does walk them: it restores the file reference when the photo comes back with its photo_uuid, even if its entry moved, and does not when the UUID is missing. The response detail stamps that UUID inside rows. Revision locks never look inside item_template.

## Citations

- repo: fieldsync @ 21f9a9ea7
  path: `fieldsync/helpers/attachment_refs.py`
  lines: 101
  symbol: `iter_attachment_envelopes`

- repo: fieldsync @ 21f9a9ea7
  path: `fieldsync/helpers/media_envelope.py`
  lines: 94-137, 140
  symbol: `carry_over_blob_refs`

- repo: fieldsync @ 21f9a9ea7
  path: `fieldsync/helpers/attachment_refs.py`
  lines: 42-46, 64
  symbol: `attachment_url`

- repo: fieldsync @ 21f9a9ea7
  path: `fieldsync/domains/execution/photo_identity.py`
  lines: 65, 221, 443
  symbol: `resolve_occurrences`

- repo: fieldsync @ 21f9a9ea7
  path: `fieldsync/helpers/forms/revision_lock.py`
  lines: 41
  symbol: `revision lock`

## Notes

`duration_ms` was not measured. Line numbers are those of the commit cited with each repository.
