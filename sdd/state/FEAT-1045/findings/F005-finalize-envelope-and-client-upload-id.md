# F005 — _finalize_envelope is the only model construction; uploads already carry a client idempotency key
## Summary
`_finalize_envelope` builds the one `FileEnvelope(...)` in the package (667-675) for both the multipart path (`_process_file_part`) and the chunked path (`_handle_chunk`, final chunk). `X-Parrot-Client-Upload-Id` (CLIENT_UPLOAD_ID_HEADER) is an optional per-request idempotency key: `_client_blob_id` hashes it with tenant/form/field into a seed, and `_deterministic_blob_id(seed, sha256)` names the blob, so an offline replay returns the same blob_ref. One header covers every 'file' part of a multi-file request (seed is per request, blob id per file content). Without the header blob names are random. Chunked uploads are additionally keyed by `X-Parrot-Upload-Id`.
## Citations
- packages/parrot-formdesigner/src/parrot_formdesigner/api/file_upload.py:133-165 CLIENT_UPLOAD_ID_HEADER/_client_blob_id/_deterministic_blob_id
- packages/parrot-formdesigner/src/parrot_formdesigner/api/file_upload.py:250-330 handle_file_upload
- packages/parrot-formdesigner/src/parrot_formdesigner/api/file_upload.py:401-465 _process_file_part
- packages/parrot-formdesigner/src/parrot_formdesigner/api/file_upload.py:468-595 _handle_chunk
- packages/parrot-formdesigner/src/parrot_formdesigner/api/file_upload.py:597-675 _finalize_envelope
## Notes
Relevant to the open question: a server-generated uuid4 would differ between a request and its replay even though blob_ref is the same; a value derived from (seed, checksum) would be stable but would give two copies of the same file in one request the same id.
