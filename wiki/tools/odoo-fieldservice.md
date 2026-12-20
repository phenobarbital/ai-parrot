---
title: OdooFieldServiceToolkit
summary: OCA Field Service route tools (orders, per-order detail, kiosks, loading/return summaries, gated returns and completion) on top of OdooToolkit.
---

# OdooFieldServiceToolkit

## Purpose

`OdooFieldServiceToolkit(OdooToolkit)` (`parrot_tools.odoo.fieldservice`) gives a field representative's agent
their day in an OCA Field Service deployment: today's orders, kiosk details, what to load and what to bring back,
and completing an order after the representative's manager approves. Every inherited `odoo_*` tool (CRUD,
metadata, diagnostics, shell) is exposed too, under the same `odoo` prefix.

It is a sibling of [`OdooHelpdeskToolkit`](odoo-helpdesk.md), not a child: it reads the generic `ODOO_*`
connection settings and uses none of the Helpdesk credentials, field mappings or helpers.

> **One Odoo toolkit per agent.** Every Odoo-family toolkit registers `odoo_*` names. Registering this one
> next to `OdooToolkit` or `OdooHelpdeskToolkit` in the same `ToolManager` raises `ToolNameCollisionError`
> (no silent overwrite). Load only `OdooFieldServiceToolkit`: it is a superset of the generic toolkit.

## Public API

- [`OdooFieldServiceToolkit`](ref:parrot_tools.odoo.fieldservice) — the toolkit
- `odoo_get_today_fsos(rep_id)` — the representative's orders for today, as `list[FsmOrder]`
- `odoo_get_kiosk(location_id)` — one kiosk (`fsm.location`) as `FsmLocation`; raises when it is missing
- `odoo_get_loading_summary(rep_id, date=None)` — outbound (delivery) quantities as `list[LoadingSummaryLine]`
- `odoo_get_return_summary(rep_id, date=None)` — pending return quantities as `list[ReturnSummaryLine]`
- `odoo_complete_fso(order_id, activity_ids=None)` — completes an order (and, under the same approval, the listed activities) after approval, returns `FsmStageResult`
- `odoo_complete_fso_activities(order_id, activity_ids)` — marks activities done after one approval, never completes the order, returns `FsmActivitiesResult`
- `odoo_get_fso_detail(order_id)` — one order with its kiosk, delivery and return pickings and their move lines, as `FsmOrderDetail`; raises when the order is missing or outside `company_id`
- `odoo_create_return_draft(order_id, lines, reason, photo=None)` — creates an **unvalidated** return (Reverse Transfer) after approval, returns `FsmReturnDraftResult`
- `list_models()` is overridden: it lists `fsm.order` and `fsm.location` first, then the generic models, each
  with the connected user's ACLs. A model the user cannot probe reports all operations as `False`.

## Configuration & Parameters

**Connection.** The generic settings: `ODOO_URL`, `ODOO_DATABASE`, `ODOO_USERNAME`, `ODOO_PASSWORD`,
`ODOO_TIMEOUT`, `ODOO_VERIFY_SSL`. Explicit constructor arguments win over them. Construction performs no I/O;
authentication happens on the first call. An explicit **empty** `database` does not override a non-empty
`ODOO_DATABASE`: the inherited base behavior falls back to the environment value, so verify the effective
configuration in your deployment.

**Constructor arguments** (keyword-only, trusted configuration — never tool arguments the model can set):

| Argument | Meaning |
|---|---|
| `company_id` | `res.company` id. When set, every `fsm.order` search adds `("company_id", "=", company_id)`. |
| `approval_targets` | `{fsm.person id: [recipient ids]}`: the representative's **manager(s)**. The toolkit copies it. There is no default mapping. |
| `approval_channel` | Channel used to reach them (default `"telegram"`). |
| `human_manager` | A `HumanInteractionManager`. When omitted, `get_default_human_manager()` is used. |

`rep_id` is an `fsm.person` id. It is not assumed to be a `res.users` or `hr.employee` id.

**Result statuses.**

- `FsmStageResult.status` is one of `completed`, `already_complete`, `denied`, `conflict`, `blocked`, `error`;
  `applied` is `True` only when this call changed the order. Warning codes: `returns_pending`,
  `no_representative`, `approval_not_granted`, `out_of_company`, `order_closed_not_completed`,
  `stage_changed_after_approval`, `no_state_change`, `not_found`, `action_failed:<ExceptionType>`,
  `action_complete_unconfirmed` (the call raised but the read-back shows the order completed, e.g. a timeout
  after Odoo committed), `outcome_unknown` (the call failed without an answer from Odoo — a timeout, a lost
  connection, a proxy's 502/504 — and the order still reads as before: Odoo may yet commit, so re-read the order instead of
  retrying). When `action_complete` is refused with an Odoo `UserError` or `ValidationError`,
  `FsmStageResult.detail` carries its message on one line, at most 200 characters, with any
  "(Records: … User: …)" tail cut off; best effort, since what each transport records differs. Read from the XML-RPC (faultCode 2) and JSON-RPC transports; JSON-2
  records no error data, so `detail` stays empty there. Tracebacks, server faults and `AccessError` /
  `MissingError` messages (they embed record and user ids) are never surfaced.
- `FsmReturnDraftResult.status` is one of `created`, `denied`, `conflict`, `partial`, `error`. Warning codes:
  `not_found`, `out_of_company`, `no_representative`, `no_done_delivery`, `multiple_done_deliveries`,
  `product_not_delivered:<product_id>`, `ambiguous_product:<product_id>`, `exceeds_returnable:<product_id>`,
  `tracked_product_unsupported:<product_id>`, `unit_unverified:<product_id>`, `uom_mismatch:<product_id>`,
  `approval_not_granted`, `stale_after_approval`,
  `create_returns_unconfirmed`, `create_failed:<ExceptionType>`, `return_may_exist`, `reason_not_recorded`,
  `attachment_failed:<ExceptionType>`, `verification_failed`, `unexpected_return_state`. Once the picking exists
  it is always reported in `picking`, whatever else fails.
- `FsmOrder.rep_id` is `None` for an order that has no representative assigned yet (`get_fso_detail` returns such
  orders); it is never filled with a made-up id. `get_today_fsos` always sets it.
- `FsmOrderDetail` holds `order`, `location`, `deliveries`, `returns` (each `FsmPickingDetail` with `FsmMoveLine`
  lines: `demand_qty`, `done_qty`, `uom_id`, `returned_move_id`), `returns_pending` (the same predicate
  `complete_fso` uses to block) and `warnings`. If the kiosk cannot be read, `location` is `None` and `warnings`
  holds `kiosk_unreadable`; the order and its pickings are still returned.
- Summary lines carry `product_id`, `product_name`, `uom_id` and a quantity. One line per product **and** unit
  of measure: different units are never added together.

## Usage Examples

```python
from parrot_tools.odoo import OdooFieldServiceToolkit

toolkit = OdooFieldServiceToolkit(
    company_id=1,
    approval_targets={42: ["manager-recipient-id"]},
    approval_channel="telegram",
)

orders = await toolkit.get_today_fsos(rep_id=42)
loading = await toolkit.get_loading_summary(rep_id=42)               # today
returns = await toolkit.get_return_summary(rep_id=42, date="2026-12-15")
kiosk = await toolkit.get_kiosk(location_id=10)

result = await toolkit.complete_fso(order_id=orders[0].id)
if result.status == "blocked" and "returns_pending" in result.warnings:
    ...  # the warehouse manager completes this order after validating the return

detail = await toolkit.get_fso_detail(order_id=1)                    # read-only, no approval
delivery = detail.deliveries[0]

draft = await toolkit.create_return_draft(
    order_id=1,
    lines=[{"product_id": 42, "quantity": 2}],                       # or ReturnLine(...)
    reason="Damaged in transit",
    photo=None,                                                       # base64 only — never a URL or a local path
)
if draft.status == "partial":
    ...  # the return exists (draft.picking.id); check draft.warnings, do not call again
```

Use fake identifiers and take credentials from the environment; never put them in code.

## Gotchas

- **Business day.** "Today" is the order's scheduled date (`scheduled_date_start`) in the **kiosk's**
  timezone (`fsm.location.tz`, UTC when unset; archived kiosks are read too), never the host's local time and never the representative's
  timezone. A single search reads a window of two days either side in UTC, then filters by the local date.
- **No route order.** The deployment stores none, so `get_today_fsos` returns orders sorted by location name,
  then id. That is deterministic, not a driving sequence. `FsmOrder.route_sequence` stays `None`.
- **Completion is gated and verified.** `complete_fso` refuses without side effects when the order is missing,
  outside `company_id`, already complete (`already_complete`), closed but not completed (`conflict`) or has no
  representative. It is **blocked** (`status="blocked"`, warning `returns_pending`) while an incoming picking of
  the order is neither done nor cancelled. Otherwise it asks the approvers, re-reads the order (a changed stage
  is a `conflict`), calls `action_complete` once and reports `completed` only when the order is observed in
  the closed stage named "Completed" (read untranslated, `lang=en_US`, whatever the integration user's
  language). If the call raises, the order is read back before reporting. It never writes `stage_id` directly
  and never replays the action. "Returns" are `fsm.order.picking_return_ids`: the order's pickings whose type
  code is `incoming`.
  With the OCA `fieldservice_activity` addon it is also **blocked** (`activities_pending`, names in `detail`)
  while a required activity would stay `todo` and is not listed in `activity_ids`. When any listed activity is
  not confirmed done the result is `partial` (`applied=False`) and `action_complete` is not called.
  `activities_applied` says whether activities were committed (`True`, `False`, or `None` when unknowable);
  `applied` keeps meaning "the order changed in this call".
- **Approval fails closed.** Missing targets, no manager or channel, any exception while asking (including a
  journal failure), a rejection, a timeout, a cancellation or anything other than a literal `True` means no
  mutation. A delivery problem usually surfaces as a timeout.
- **Zero coordinates are unknown.** `FsmLocation.latitude` / `longitude` are `None` when the stored value is 0;
  they are never reported as `0.0`. The planogram name is read only when the deployment has that field.
- **Reads do not hide errors.** A missing field, module or access right raises the usual Odoo error; an empty
  list means a valid empty day.
- **Full inherited exposure.** The generic CRUD and shell tools are exposed on the same instance and can reach
  the same records without the approval gate. The gates protect the domain methods only; rely on Odoo ACLs and
  record rules, and on the host's configured permission resolver (`requires_permission` metadata is not enforced
  by a direct Python call).
- **Returns are unvalidated, not draft.** `create_return_draft` keeps its historical name, but Odoo creates the
  return already reserved (`assigned`). `created` means: an incoming picking of the order, not done or cancelled.
- **One delivery per call.** The order must have exactly one done delivery (`no_done_delivery` /
  `multiple_done_deliveries` otherwise). Quantities are in the original move's unit. In Odoo 16 the wizard line
  is in the product's base unit, so a delivery move in another unit (a box of 12, say) is refused as
  `uom_mismatch` instead of mixing units, and a move whose unit cannot be read is `unit_unverified`. Quantities cannot exceed what the
  Reverse Transfer wizard reports as returnable (`exceeds_returnable`); a product with no wizard line is
  `product_not_delivered`, one on several moves is `ambiguous_product`. Every refusal happens before anyone is
  asked and writes nothing.
- **Tracked products are refused.** A lot- or serial-tracked move ends in `conflict`
  (`tracked_product_unsupported`); they are deferred.
- **Approval and stale re-check.** The representative's approvers see the order, delivery, each product (name,
  id, quantity and the unit of the planned return line — the one the return is written with) and the reason on
  one line, cut at 300 characters. After approval the order is read again (stage, representative, company) and its
  single done delivery resolved again, then the wizard is opened again and the planned lines compared; any
  difference is `conflict` (`stale_after_approval`) with no write. An older return still pending on the order
  is not a difference.
- **The reason is posted as text.** It is HTML-escaped and wrapped in one paragraph before `message_post`,
  because Odoo 16 reads a string body as HTML (sanitized, not escaped).
- **Partial outcomes keep the picking and are never replayed.** A failed reason post, photo or read-back leaves
  the created return in `picking` with a warning (`partial`). If `create_returns` itself fails (a timeout can
  still commit), the toolkit claims a new incoming picking only when its moves return exactly the planned moves
  and quantities (`create_returns_unconfirmed`, `partial`); otherwise it reports `create_failed:<ExceptionType>`
  with `return_may_exist` — check the order before trying again. It never calls the wizard twice.
- **Photos are sent as base64.** A bare base64 string or a `data:image/...;base64,` URL; the bytes must be a JPEG,
  PNG, GIF, WebP or HEIF/AVIF image. Any other URL is refused: the toolkit never fetches what a caller names.
- **Read-back.** A new return read back in `draft`, `done` or `cancel` is `unexpected_return_state` (`error`), with
  the picking still reported.
- **URL sources elsewhere.** The generic `set_binary_field` / `attach_document` tools still accept an `http(s)`
  URL, but fetch it only from public addresses (the host as aiohttp parses it, and every address a name
  resolves to), following at most 3 redirects with each hop re-checked, ignoring proxy environment variables, with a
  single 30 s deadline for the whole redirect chain and a 20 MiB cap.
- **Representative permissions are a deployment prerequisite.** The return path was verified with an
  administrator user only; make sure the connected Odoo user may run the Reverse Transfer wizard and post
  messages on pickings.
- **Not available yet.** `validate_loading_pick` and `validate_returns` wait on a server-side manager-PIN
  method in the target Odoo (spec §8 Q4). They are not exposed as tools.

## Activities

Field-service activities (OCA `fieldservice_activity`, model `fsm.activity`) are per-order checklist items. Odoo
refuses `action_complete` while a `required` activity is `todo`.

- **Detail.** `get_fso_detail` returns `activities` and `activities_pending` (names of required activities still
  `todo`). Warning `activities_unsupported` means the addon is absent; `activities_unreadable` means the read failed
  or returned fewer records than `order_activity_ids` (a record rule). Both give `[]`; an unreadable probe is not
  cached and is retried on the next call.
- **Refusals before approval.** For `complete_fso` (with `activity_ids`) and `complete_fso_activities`: unknown or
  foreign ids (`activity_not_in_order:<id>`), ids not `todo` (`activity_not_todo:<id>`), unnamed activities
  (`activity_unreadable:<id>`), more than 20 or duplicate ids, and ids given while activities are unsupported or
  unreadable. Nothing is written or approved. Pending returns never block `complete_fso_activities`.
- **One approval per call.** The single-line summary names the order, every activity with its id and the user
  recorded as author. After approval the order and activities are re-read; any change returns `conflict`
  (`activities_changed_after_approval` or `stage_changed_after_approval`) without writes.
- **Author.** `completed_by` is set to the representative's single internal Odoo user (the `fsm.person` partner's
  `res.users`) when it can be resolved and written, then read back. `write_uid` stays the integration user; the
  approval is the authorization. Otherwise the activity stays done with `completed_by_unresolved`,
  `completed_by_unreadable`, `author_not_set` or `author_unverified`.
- **Fault after commit.** Over XML-RPC `action_done` can commit and then fault. Every activity is read back after
  `action_done`: a done activity is `done` (`action_done_no_response` if the call raised). An answered refusal is
  `error`, an unanswered one `unknown`; nothing is replayed and the batch stops at the first `error`/`unknown`
  (later ids are `not_attempted`).
- **No cancel.** The toolkit never cancels or re-opens activities.

## Related

- [OdooHelpdeskToolkit](odoo-helpdesk.md) — sibling specialization (Softhealer helpdesk)
- [Odoo toolkit capabilities](odoo_toolkit_capabilities.md) — the inherited generic surface
