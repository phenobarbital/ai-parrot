---
id: FEAT-1044
title: Field-service activities in the Odoo FSM toolkit (read, gate completion, complete under approval)
slug: odoo-fso-activities
type: feature
mode: enrichment
status: accepted
source:
  kind: inline
  jira_key: null
  summary_oneline: complete_fso is refused by Odoo when required fsm.activity rows are pending
overall_confidence: medium
base_branch: dev
projects: [ai-parrot-tools]
tags: [odoo, field-service, approvals, toolkit]
research_state: sdd/state/FEAT-1044/
created: 2026-12-17
updated: 2026-12-17
---

# FEAT-1044 — Field-service activities in the Odoo FSM toolkit

## 0. Origin

A consuming application asked `complete_fso` to complete an order its representative's manager had approved. Odoo
refused `action_complete` with *"You must complete activity '<name>' before completing this order."* The order had six
`fsm.activity` rows in `todo`, two `required`. The toolkit cannot see activities and offers no way to complete them,
so the approval was spent on a write Odoo was always going to refuse (F003, F004).

Owner decisions (2026-12-17), carried verbatim from `sdd/state/FEAT-1044/source.md`:
- read activities in `get_fso_detail`; refuse `complete_fso` while a required activity is pending, before approval;
- activities can be completed through the toolkit, recorded under the representative's own Odoo user;
- completing activities takes the toolkit's human approval path (G4); one approval covers a batch;
- cancelling activities is not offered.

## 1. Synthesis Summary

OCA `fieldservice_activity` (installed in the target deployment, listed in the FEAT-936 spec) adds per-order activities
and makes `fsm.order.action_complete` raise while any `required` activity is `todo` (F001, F002). The toolkit's
`_refuse_complete` checks company, stage, pending returns and representative, but not activities (F004), and
`FsmOrderDetail` carries no activities (F005). In practice representatives complete activities with their own user and
warehouse users close orders (F003). `action_done` stamps `completed_by` with the RPC user, so through the toolkit the
integration user would be recorded unless the toolkit writes the representative's user afterwards (F001, F003).

## 2. Codebase Findings

### 2.1 Localization
| Path / symbol | Role | Evidence |
|---|---|---|
| `fieldservice.py::get_fso_detail` (:322) | add activities + pending flag | F005 |
| `fieldservice.py::_refuse_complete` (:580) | add `activities_pending` refusal | F004 |
| `fieldservice.py::complete_fso` (:606), `_state_changed_since` (:596) | optional batch of activities under the same approval; activity drift = conflict | F004 |
| `models/fieldservice_envelopes.py::FsmOrderDetail` (:102), `FsmStageResult` (:62) | new fields | F005 |
| `models/fieldservice_inputs.py::CompleteFsoInput` (:203) | `activity_ids` | F005 |
| new private module `fieldservice_activities.py` (pattern: `fieldservice_returns.py`) | read/plan/apply activity writes; keeps `fieldservice.py` (965 lines) from growing | F005 |
| `tests/odoo/test_fieldservice_toolkit.py` harness (:46-91) | fake transport + approval doubles | F007 |

### 2.2 Constraints Discovered
- Every write goes through `_confirm_rep` with a summary that names the exact records (F006, G4).
- Only `required and state == "todo"` blocks completion; `cancel` unblocks it — so a cancel tool would be a bypass (F002).
- `completed_by` / `completed_on` / `state` are `readonly` field definitions; `action_done` is the module's own write
  path and may be overridden by deployment addons (F001, F003).
- Representative → user: `fsm.person.partner_id` = `res.users.partner_id` (active, internal); the email==login rule of
  FEAT-936 Q1 held in the same cases (F003, F006). Zero or several users → do not guess.
- No deployment identifiers in this repository (F006).

### 2.3 Recent History (Relevant)
`fieldservice.py` last touched by `8da27d2cdb` (outcome_unknown only when Odoo did not answer) and `95bff1ad65`.

## 3. Probable Scope

### What's New
- `FsmActivity` entity: `activity_id`, `name`, `required`, `state`, `sequence`, `completed_by: Many2one`, `completed_on`.
- `FsmOrderDetail.activities: list[FsmActivity]` and `activities_pending: list[str]` (names of required todo ones).
- Tool `complete_fso_activities(order_id, activity_ids) -> FsmActivitiesResult`: refusals before approval (order out of
  company, closed, unknown/foreign activity id, activity not `todo`), one approval whose summary lists the activity
  names, then `action_done` per activity, then `completed_by` = the representative's user, then read-back; per-activity
  outcome (`done`, `already_done`, `not_found`, `error`) and `completed_by_unresolved` / `author_not_set` warnings when the
  representative's user cannot be resolved or written (the activity stays done under the integration user).
- `complete_fso(order_id, activity_ids=())`: the listed activities are completed under the SAME approval as the order
  (summary lists them), then `action_complete`; if a required activity would still be `todo`, the call is refused
  before approval with `blocked` + `activities_pending` and the names in `detail`.

### What Changes
- `_refuse_complete`: `activities_pending` refusal unless every pending required activity is in `activity_ids`.
- `_state_changed_since`: activities of the batch that left `todo` after approval → `conflict`.

### What's Untouched (Non-Goals)
- Deferred: cancelling or re-opening activities (cancel unblocks completion; see §2.2).
- Deferred: activities inside `create_return_draft`'s approval.
- Deferred: creating activities or editing templates.

### Patterns to Follow
`fieldservice_returns.py` private-module split; `_stage_result` envelopes; strict `_confirm_rep`; read-back after every write.

### Integration Risks
Deployment addons may override `action_done`; the post-write of `completed_by` may be refused or ignored; a slow
`action_done` behaves like the `action_complete` timeout case (read back, never replay).

## 4. Confidence Map
| Claim | Confidence | Evidence |
|---|---|---|
| Required todo activities block action_complete | high | F002, F003 |
| Toolkit has no activity support | high | F004, F005 |
| action_done records the RPC user | high (OCA source) / medium (deployment) | F001, F003 |
| Writing completed_by afterwards is accepted | low | F003 note |
| partner_id is the right person→user link | medium | F003 |

## 5. Open Questions

### Resolved (during proposal phase)
- [x] Human approval for activities? — *Owner decision*: yes, same path as every write; one approval per batch.
- [x] Recorded author? — *Owner decision*: the representative's Odoo user.
- [x] Cancel tool? — *Owner decision*: not offered.

### Unresolved (defer to spec / implementation)
- [ ] U1: Is a post-`action_done` write of `completed_by` accepted on the deployment, and is `action_done` overridden?
      Needs one live write on a test order in the pre-production copy before release. — *Owner: consuming app*
- [ ] U2: Should `complete_fso` refuse when an optional activity is pending? Default: no (Odoo does not).

## 6. Recommended Next Step
`/sdd-spec odoo-fso-activities` — localization is exact and the owner decisions fix the design.

### Alternatives
- Write `completed`/`state`/`completed_by`/`completed_on` directly instead of `action_done`: rejected as default — it
  skips any addon logic attached to `action_done`.

## 7. Research Audit
Findings F001–F007 in `sdd/state/FEAT-1044/findings/`. Odoo probes were read-only except the single refused
`action_complete` already described (no record changed).

## 8. Provenance
Drafted with Claude (Opus 5.5) for the consuming application's FSO work, 2026-12-17.
