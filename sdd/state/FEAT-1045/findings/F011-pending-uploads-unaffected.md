# F011 — Pending-upload bookkeeping keys on blob_ref only
## Summary
`iter_blob_refs` walks submission data for `blob_ref` strings; `references_blob` uses a jsonpath on blob_ref. An extra photo_uuid key is invisible to both.
## Citations
- packages/parrot-formdesigner/src/parrot_formdesigner/services/pending_uploads.py:47-71 iter_blob_refs
- packages/parrot-formdesigner/src/parrot_formdesigner/services/submissions.py:486-493 references_blob
## Notes
No change.
