---
kind: inline
jira_key: null
fetched_at: 2026-12-17T23:59:00-04:00
summary_oneline: complete_fso is refused by Odoo when required fsm.activity rows are pending; the toolkit cannot read or complete activities
---
A consuming application (FieldSync) asked `complete_fso` to complete an order that was approved by the representative's
manager. Odoo answered `action_complete` with a ValidationError: "You must complete activity '<name>' before completing
this order." The order had six `fsm.activity` rows in `todo`, two of them `required`. The toolkit neither shows these
activities nor lets the representative complete them, so the approval was spent on a write Odoo was always going to refuse.

Owner decisions (consuming-app product owner, 2026-12-17):
- The toolkit reads the order's activities in `get_fso_detail` and refuses `complete_fso` while a required activity is
  pending, before anyone is asked to approve.
- Activities can be completed through the toolkit, recorded under the representative's own Odoo user, not the
  integration user.
- Completing activities is a write and takes the same human approval path as every other write of this toolkit (G4);
  one approval covers a batch of activities.
- Cancelling activities is not offered.
Deployment evidence (hosts, people, order numbers) is kept by the consuming application, not in this public repository.
