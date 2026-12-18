# F012 — Other envelope paths audited (codex findings 1, 5, 6, 10)
## Summary
Upload response: `handle_file_upload` returns `env.model_dump()` (Python mode) to `web.json_response` (344-346); a `uuid.UUID` field would make the default JSON encoder raise. Preserving paths: submission storage writes and reloads the whole data dict (submissions.py:397, :528); partial saves merge whole answer values and round-trip them through JSON (partial_saves.py:101, :259, :283); handlers dump in JSON mode (handlers.py:795, :837) and partial saves keep original values even when validation reports errors (handlers.py:763-770); Telegram passes answers through (renderers/telegram/router.py:421, :469); document sinks shallow-copy data (sinks/mapper.py:237). Pre-existing, key-independent gaps: postgres_table sink binds an upload dict to a TEXT column unencoded (postgres_table.py:69, 347-359), asyncdb_store rebuilds answers from doc['data'] only (asyncdb_store.py:292), csv_file and gsheet write composite values without JSON encoding (csv_file.py:99, gsheet.py:223).
## Citations
- packages/parrot-formdesigner/src/parrot_formdesigner/api/file_upload.py:344-346 handle_file_upload
- packages/parrot-formdesigner/src/parrot_formdesigner/services/submissions.py:397
- packages/parrot-formdesigner/src/parrot_formdesigner/services/partial_saves.py:101
- packages/parrot-formdesigner/src/parrot_formdesigner/api/handlers.py:763-770
- packages/parrot-formdesigner/src/parrot_formdesigner/services/sinks/postgres_table.py:347-359
- packages/parrot-formdesigner/src/parrot_formdesigner/services/sinks/asyncdb_store.py:292
## Notes
Cited from the codex review; file_upload.py:344-346, a2ui, sinks/mapper.py:215-219, postgres_table.py:345-360 and asyncdb_store.py:288-294 were re-read by Claude. The sink gaps fail or stringify any envelope with or without photo_uuid, so they are not P1 scope.
