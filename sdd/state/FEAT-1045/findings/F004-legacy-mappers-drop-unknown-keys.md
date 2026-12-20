# F004 — Legacy-shape mappers build fresh dicts and drop unknown keys
## Summary
`_map_legacy_dropzone` ({name,type,size,dataUrl}) and `_map_legacy_multi_upload_item` ({answer,blob_ref,display}) return new seven-key dicts. Reproduced: a legacy item carrying photo_uuid comes back without it.
## Citations
- packages/parrot-formdesigner/src/parrot_formdesigner/services/validators.py:92-133
- sdd/state/FEAT-1045/repro_photo_uuid.py (R4)
## Notes
Only matters if a legacy-shape client sends photo_uuid, which no planned client does (P3 targets envelope clients).
