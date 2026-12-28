# F006 — Renderers: display readers plus one whole-value pass-through
## Summary
html5, pdf and adaptive_card read the envelope through `_extract_display_name` (filename); adaptive_card also shows `thumbnail_url` (1086). html5 surfaces the filename as `data-filename`. a2ui copies a prefilled/default value whole into `dataModel.answers` (839-842) and serializes it into the surface (481-492), so it preserves an extra key unchanged. teams renders upload fields as a link to the web form (192-204) and never builds an envelope. No renderer strips or rebuilds an envelope.
## Citations
- packages/parrot-formdesigner/src/parrot_formdesigner/renderers/html5.py:109 _extract_display_name
- packages/parrot-formdesigner/src/parrot_formdesigner/renderers/pdf.py:83 _extract_display_name
- packages/parrot-formdesigner/src/parrot_formdesigner/renderers/adaptive_card.py:29 _extract_display_name
- packages/parrot-formdesigner/src/parrot_formdesigner/renderers/adaptive_card.py:1084-1088
- packages/parrot-formdesigner/src/parrot_formdesigner/renderers/a2ui.py:839-842
- packages/parrot-formdesigner/src/parrot_formdesigner/renderers/a2ui.py:481-492
- packages/parrot-formdesigner/src/parrot_formdesigner/renderers/teams.py:192-204
## Notes
Corrected after codex review (finding 4): the first version said every renderer reads only filename. a2ui needs a preservation test, not a change.
