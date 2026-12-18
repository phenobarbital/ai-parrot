# F003 — Deployment probe (read-only, integration user, pre-production copy, 2026-12-17)
## Summary
- action_complete on a draft order with 2 required todo activities: ValidationError in 3.5 s; stage unchanged; re-read 60 s later unchanged.
- fields_get confirms F001 (completed_by/completed_on/state readonly); fsm.order exposes order_activity_ids.
- check_access_rights on fsm.activity: read/write/create/unlink True for the integration user.
- Last 40 closed orders of the company: required activities done by the representative's own user; orders closed by
  warehouse users. Of 60 recent done activities, 36 completed_by a user whose partner == the order's fsm.person
  partner; 24 by another user (warehouse staff). email==login held exactly when the partner matched.
- fsm.person → res.users by partner_id: one active internal user for the sampled person.
## Notes
Evidence with identifiers is kept by the consuming application (FieldSync artifacts/logs/fso-odoo-timeout/).
Not verified: whether a deployment addon overrides action_done; whether an RPC write of completed_by after
action_done is accepted (field is readonly in the field definition; readonly is a view attribute in Odoo 16 ORM writes).
