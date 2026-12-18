# F002 — fsm.order.action_complete blocks on required todo activities
## Summary
`order_activity_ids` (o2m fsm.activity, computed from template_id, stored). `action_complete` calls super() then raises
ValidationError "You must complete activity '%s' before completing this order." for any activity with required and
state == "todo". "done" and "cancel" do not block, so cancelling a required activity bypasses the block.
## Citations
- OCA/field-service@16.0 fieldservice_activity/models/fsm_order.py
