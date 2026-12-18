# F009 — FieldSync reads envelopes as dicts and pins the formdesigner release
## Summary
FieldSync imports `UPLOAD_FIELD_TYPES` (form_schema_repair.py:26) and documents the envelope shape in responses/service.py and helpers/media_envelope.py, but never constructs or validates `FileEnvelope`. Its pyproject pins parrot-formdesigner from PyPI with load-bearing comments (pyproject.toml:160-185); the venv has the current release installed. No file in fieldsync/ or navigator-svelte/src mentions photo_uuid yet.
## Citations
- fieldsync: fieldsync/domains/execution/form_schema_repair.py:26
- fieldsync: fieldsync/helpers/media_envelope.py:22
- fieldsync: pyproject.toml:160-185
## Notes
The release matters for the published schema/catalog and for any future model_validate, not because FieldSync's submit path rejects the key today (F003).
