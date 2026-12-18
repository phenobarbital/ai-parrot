# F001 — FileEnvelope model forbids extra keys
## Summary
`FileEnvelope` (pydantic) has `model_config = ConfigDict(extra="forbid")` and seven fields: filename, content_type, size (required), blob_ref, data_url, thumbnail_url, checksum (optional, default None). Reproduced: `FileEnvelope(**env, photo_uuid=<uuid4>)` raises ValidationError type `extra_forbidden` loc `('photo_uuid',)`, both on dev source and on the release installed in FieldSync's venv.
## Citations
- packages/parrot-formdesigner/src/parrot_formdesigner/core/file_envelope.py:16-43 FileEnvelope
- sdd/state/FEAT-1045/repro_photo_uuid.py (R1)
## Notes
Upstream claim 'extra=forbid rejects it today' CONFIRMED for the model.
