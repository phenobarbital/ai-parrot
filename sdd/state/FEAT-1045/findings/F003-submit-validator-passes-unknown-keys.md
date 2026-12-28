# F003 — Submit validator already passes photo_uuid through, unvalidated
## Summary
`FormValidator` never instantiates `FileEnvelope`: `_coerce` returns FILE/IMAGE dicts unchanged (1150-1157), and IMAGE_DROPZONE/MULTI_UPLOAD envelope-shaped items unchanged (1159-1196); `_validate_by_type` only checks the three required keys are present (1372-1409). Reproduced: `FormValidator().validate` on IMAGE, FILE, IMAGE_DROPZONE (list) and MULTI_UPLOAD values carrying photo_uuid returns is_valid=True and sanitized_data keeps photo_uuid on every item, INCLUDING a malformed 'not-a-uuid'.
## Citations
- packages/parrot-formdesigner/src/parrot_formdesigner/services/validators.py:74-89 _is_file_envelope_shaped
- packages/parrot-formdesigner/src/parrot_formdesigner/services/validators.py:1150-1196 _coerce upload branches
- packages/parrot-formdesigner/src/parrot_formdesigner/services/validators.py:1372-1409 _validate_by_type upload branches
- sdd/state/FEAT-1045/repro_photo_uuid.py (R3)
## Notes
Upstream 'rejects it today' is FALSE for the submit path: the key is already round-tripped, so P2/P3 are not blocked here. 'Validated as UUID' is NOT enforced anywhere today.
