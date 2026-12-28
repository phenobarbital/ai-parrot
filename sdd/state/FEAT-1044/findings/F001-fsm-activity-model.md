# F001 — OCA fsm.activity model (fieldservice_activity 16.0)
## Summary
Fields name, required, sequence, completed, completed_on (readonly), completed_by (m2o res.users, readonly), ref,
fsm_order_id, fsm_template_id, state (todo/done/cancel, readonly). `action_done` writes completed=True,
completed_on=now, completed_by=self.env.user.id, state=done. `action_cancel` sets state=cancel. No other methods.
## Citations
- OCA/field-service@16.0 fieldservice_activity/models/fsm_activity.py (read via raw GitHub, 2026-12-17)
## Notes
completed_by is the RPC user (the integration user) unless written explicitly afterwards.
