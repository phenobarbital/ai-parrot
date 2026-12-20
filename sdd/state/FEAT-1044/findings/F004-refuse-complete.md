# F004 — complete_fso refusal and approval path
## Summary
`_refuse_complete` (fieldservice.py:580) checks out_of_company, closed stage, returns_pending, no_representative, before
`_confirm_rep` (:510). No activity check. `complete_fso` (:606) → refusal → approval summary → `_state_changed_since`
(:596) → action_complete → `_after_failed_complete` (:637) / `_verify_completed` (:662). A ValidationError is surfaced as
status error + detail (server answered → no outcome_unknown).
## Citations
- packages/ai-parrot-tools/src/parrot_tools/odoo/fieldservice.py:510-662
