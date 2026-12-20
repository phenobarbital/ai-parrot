# F005 — get_fso_detail and envelopes
## Summary
`get_fso_detail` (fieldservice.py:322) reads order (_ORDER_FIELDS :56), kiosk, pickings; returns FsmOrderDetail
(fieldservice_envelopes.py:102: order, location, deliveries, returns, returns_pending, warnings). FsmStageResult
(:62) status Literal completed/already_complete/denied/conflict/blocked/error. Inputs in fieldservice_inputs.py
(CompleteFsoInput :203). Returns logic lives in a private module fieldservice_returns.py; fieldservice.py is 965 lines.
## Citations
- packages/ai-parrot-tools/src/parrot_tools/odoo/fieldservice.py:56,322
- packages/ai-parrot-tools/src/parrot_tools/odoo/models/fieldservice_envelopes.py:62,102
- packages/ai-parrot-tools/src/parrot_tools/odoo/models/fieldservice_inputs.py:203
