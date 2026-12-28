# F002 — Published FILE_ENVELOPE_SCHEMA rejects unknown properties
## Summary
`FILE_ENVELOPE_SCHEMA` lists the same seven properties with `additionalProperties: False` and is reused by `_UNION_SHAPES` for FILE/IMAGE/IMAGE_DROPZONE and by the MULTI_UPLOAD items shape. It is the value-shape contract published through the controls catalog (FEAT-448 TASK-2338: 'the client asserts against this catalog'). Reproduced: `jsonschema.validate(env_with_photo_uuid, FILE_ENVELOPE_SCHEMA)` -> "Additional properties are not allowed ('photo_uuid' was unexpected)".
## Citations
- packages/parrot-formdesigner/src/parrot_formdesigner/renderers/jsonschema.py:93-106 FILE_ENVELOPE_SCHEMA
- packages/parrot-formdesigner/src/parrot_formdesigner/renderers/jsonschema.py:128-135 _UNION_SHAPES
- packages/parrot-formdesigner/src/parrot_formdesigner/renderers/jsonschema.py:209-213
- packages/parrot-formdesigner/src/parrot_formdesigner/controls/registry.py:86 value-shape contract
- sdd/state/FEAT-1045/repro_photo_uuid.py (R2)
## Notes
A second, independent contract surface the upstream brainstorm does not name. jsonschema does not enforce `format` by default, so a `format: uuid` keyword alone is advisory.
