# F006 — Toolkit authorization contract (FEAT-936 spec §2)
## Summary
G4: explicit representative approval before every write; strict `_confirm_rep` result; approval summary binds the
actual order and operation; direct calls take the same path; ToolManager requires_confirmation is not enforcement.
Spec keeps deployment identifiers out of the public repository. Q1: rep_id means fsm.person.id; person identity is
its partner email matching res.users.login for synced users.
## Citations
- sdd/specs/odoo-fieldservice-toolkit.spec.md:212-262, 1255-1275
