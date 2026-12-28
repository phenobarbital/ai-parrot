---
type: feature
base_branch: dev
projects: [ai-parrot-tools]
tags: [odoo, fieldservice, oca, hitl]
docs:
  policy: required
  pages: [wiki/tools/odoo-fieldservice.md]
  api_modules: [parrot_tools.odoo.fieldservice]
---

# Feature Specification: Field-service activities in OdooFieldServiceToolkit

**Feature ID**: FEAT-1044
**Date**: 2026-12-18
**Author**: Juan2coder (specification via Claude; design research and review via Codex; adversarial review via a Claude subagent)
**Status**: approved
**Target version**: next ai-parrot-tools release
**Source**: `sdd/proposals/odoo-fso-activities.proposal.md` (accepted) · research `sdd/state/FEAT-1044/`
**Extends**: FEAT-936 `sdd/specs/odoo-fieldservice-toolkit.spec.md` — its §2 "Authorization, secrets and state
transitions" applies unchanged to everything below.

---

## 1. Motivation & Business Requirements

### Problem Statement

OCA `fieldservice_activity` (installed in the target deployment, FEAT-936 §8 evidence) adds per-order activities and
makes `fsm.order.action_complete` raise *"You must complete activity '<name>' before completing this order."* while any
`required` activity is `todo` (F002). A consuming application had an order approved by the representative's manager and
`complete_fso` failed on exactly that error (F003): the toolkit neither shows activities nor can complete them, so the
approval was spent on a write Odoo always refuses. In the deployment, representatives complete activities with their own
Odoo user (F003); through the toolkit `action_done` records the integration user (F001), and a live test showed the
representative's user can be written afterwards (F008).

### Goals
- G1: `get_fso_detail` returns the order's activities and the names of required activities still pending, and says
  explicitly when activities are unsupported or unreadable.
- G2: `complete_fso` refuses before approval while a required activity would remain `todo`.
- G3: a new tool `complete_fso_activities(order_id, activity_ids)` completes a batch of activities under ONE human
  approval (FEAT-936 G4), attributed to the representative's Odoo user when it can be resolved and written.
- G4: `complete_fso(order_id, activity_ids)` completes the listed activities and the order under the SAME single
  approval, so a consuming application can send "complete this order, these activities are done" as one request.
- G5: every write outcome is read back and reported, including writes already committed when a later step fails;
  ambiguous outcomes are reported, never replayed (FEAT-936 §2 Mutation outcomes).

### Non-Goals (explicitly out of scope)
- Deferred: cancelling or re-opening activities. `cancel` unblocks completion in OCA (F002); a cancel tool would be a
  bypass of the deployment's completion rule.
- Deferred: completing activities inside `create_return_draft`'s approval.
- Deferred: creating activities or editing `fsm.template` activities.
- Deferred: recording the approver's identity in Odoo (chatter note). The toolkit does not know who approved
  (`_confirm_rep` returns a boolean); would be justified if an Odoo-side audit of approvals is required.
- Any deployment identifier (hosts, companies, people, order numbers, consuming products) in this repository.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:5d59edff451fd8a35f625d6690fd98c39c61d4eae448b3dc0bde0b3356092288 evaluation_digest=sha256:aed0daeb9e606de0f731dd0fd85ebf89ea69d8fa4b62a62b43e4cff6edba512c rules_version=1 status=pass -->

No eligible decisions govern subsystems: tools

## 2. Architectural Design

### Overview

1. **Activity snapshot (codex S8, S9; review 4, 8, 11).** A private module `fieldservice_activities.py` (same pattern as
   `fieldservice_returns.py`, reusing its `Execute` alias, `fieldservice_returns.py:15`) owns all activity logic.
   - Probe: the toolkit's existing `_get_fields_metadata("fsm.activity")` (`toolkit.py:307-316`, per-instance cache that
     stores only successful reads). Every field of `ACTIVITY_FIELDS` present → supported. `fields_get` succeeded but a
     field is missing → `unsupported` (definitive). Any exception (unknown model, access denied, transport) →
     `unreadable`, not cached, retried on the next call. `ACTIVITY_FIELDS` includes `fsm_order_id` (the field the read
     filters on).
   - Read: ONE unpaginated `search_read` on `fsm.activity` `[("fsm_order_id", "=", order_id)]`, order `sequence, id`
     (activities per order are a template-sized handful; no `_search_all`). The order itself was read first through the
     existing order paths, so the snapshot inherits the order's company check (`fsm.activity` has no `company_id`).
   - Completeness (codex2 8, codex3 28–29): the existing order reads (`_ORDER_FIELDS` `fieldservice.py:56`,
     `_read_order_stage` `:534`, also used by `create_return_draft` `:951`) stay UNCHANGED, so an Odoo without the addon
     keeps working everywhere. The snapshot helper does its own capability-aware read: only when the `fsm.activity`
     probe is `supported` AND `_get_fields_metadata("fsm.order")` lists `order_activity_ids` does it call
     `_read_one("fsm.order", order_id, ["order_activity_ids"])` (`toolkit.py:294`), then the `search_read`. The snapshot is
     complete only when the set of returned ids equals that list; otherwise (a record rule hides some) → `unreadable`;
     relation absent from `fields_get` → `unsupported`; that read raising → `unreadable`. A filtered `search_read` can
     therefore never pass the gate with a partial list. Every caller (detail, both write tools, revalidation) gets the
     evidence through this one helper.
   - Normalization `to_activity(row)`: Odoo `False` → `None` for `name`, `completed_by`, `completed_on`, `sequence`;
     `id` stays the entity id (`_OdooEntity.id`); `fsm_order_id` is dropped (implied by the order); unknown wire fields are
     kept as extras (FEAT-936 entity rule).
2. **Detail (G1).** `FsmOrderDetail` gains `activities: list[FsmActivity] = []` and `activities_pending: list[str] = []`
   (names of `required` + `todo`, snapshot order). Unsupported → `[]` + warning `activities_unsupported`; unreadable →
   `[]` + warning `activities_unreadable`. A failed or unverifiable snapshot is never turned into an empty success; a
   supported order whose template has no activities legitimately returns `[]` with no warning (codex3 31).
3. **Order-level refusals, per tool (review 1).** `_refuse_complete` (`fieldservice.py:580`) is split into a shared
   `async _order_refusal(order_id, before)` (not found, out of company, closed stage via the awaited `_stage_flags`
   `:538`, no representative) and the
   complete-only checks (`already_complete`, `returns_pending`). Mapping:

   | Condition | `complete_fso` (today, unchanged) | `complete_fso` + `activity_ids` | `complete_fso_activities` |
   |---|---|---|---|
   | order not found | `error` / `not_found` | same | `error` / `not_found` |
   | out of company | `error` / `out_of_company` | same | `error` / `out_of_company` |
   | Completed stage | `already_complete` | `conflict` / `order_closed` (ids never dropped silently) | `conflict` / `order_closed` |
   | other closed stage | `conflict` / `order_closed_not_completed` | same | `conflict` / `order_closed` |
   | no representative | `denied` / `no_representative` | same | `denied` / `no_representative` |
   | returns pending | `blocked` / `returns_pending` | same | **not applied** (warehouse closes returns; activities are the rep's) |

   `_state_changed_since` (`:596`) gains `check_returns: bool = True`; the activities tool passes `False`.
4. **Activity refusals before approval (G2, codex S2, S4, S7).** After the order refusals, in this order; nothing is
   approved or written when:
   - activities unsupported or unreadable and `activity_ids` is non-empty → `error`, warning `activities_unsupported` /
     `activities_unreadable` (ids cannot be validated);
   - an id is not in the order's snapshot (unknown or another order's) → `conflict`, `activity_not_in_order:<id>`;
   - a requested activity is not `todo` → `conflict`, `activity_not_todo:<id>` (atomic; the batch is never partly accepted);
   - an activity name is empty after normalization → `conflict`, `activity_unreadable:<id>` (the approval must name it);
   - `complete_fso` only: a `required` + `todo` activity is not in `activity_ids` → `blocked`, `activities_pending`,
     `detail` = "Pending required activities: <names>" (existing ≤ 200-char `detail` rule).
   When activities are unsupported or unreadable and `activity_ids` is empty, `complete_fso` behaves exactly as today
   plus the warning (Odoo stays the authority; the gate only saves a wasted approval). Optional `todo` activities never
   block (Odoo does not; proposal U2).
5. **Input validation (review 7).** Like `create_return_draft` (`fieldservice.py:950`), each method validates its
   arguments by instantiating its input model first (`tool_schema` only attaches `_args_schema`,
   `parrot/tools/decorators.py:44`); a `ValidationError` is raised before any RPC, as `create_return_draft` does.
   `activity_ids`: each ≥ 1, no duplicates, at most `MAX_ACTIVITIES = 20` (the approval names every record). The method
   default `activity_ids: list[int] | None = None` is normalized to `[]`, matching the schema default `[]`.
6. **One approval that says everything (G3, G4, codex S1, review 5).** The outer public tool resolves the author first
   (item 8), then builds the summary and calls `_confirm_rep` exactly once:
   - `complete_fso_activities`: "Mark activities of field service order <name> (#<id>) as done: <a> (#<id>); <b>
     (#<id>). Recorded as completed by <rep>." (or "…by the integration user (representative's user not found)").
   - `complete_fso` with ids: "Complete field service order <name> (#<id>) and mark as done: <a> (#<id>); <b> (#<id>).
     Recorded as completed by <rep>."
   Names are normalized: control characters removed, whitespace collapsed, each name cut to 80 characters with "…".
   Every activity carries its id, so duplicate or identically truncated names stay distinguishable (codex2 3).
   A private executor `apply_activities(...)` does the post-approval work and never asks for approval itself; both tools
   call it, so one approval covers the batch by construction.
7. **Post-approval revalidation (codex S5, codex2 3, 7) — the one normative definition.** After approval, re-read the
   snapshot (same completeness rule) and the order. The approved operation is: for each requested id, its `name`
   (normalized) and `state == "todo"`; plus, for `complete_fso`, the set of `(id, state)` of `required` activities.
   `changed_after_approval` is True when a requested id is missing, its normalized name differs, or it is no longer
   `todo`; or (`complete_fso` only) the required `(id, state)` set differs; or the snapshot is now unreadable.
   Optional activities that are not requested are ignored. True → `conflict` / `activities_changed_after_approval`;
   `_state_changed_since(...)` → existing `stage_changed_after_approval`. Nothing is written in either case.
8. **Author (G3, codex S6, review 13).** `representative_user(person_id)`: read `fsm.person.partner_id`, then `res.users`
   `[("partner_id", "=", partner), ("share", "=", False)]` (active by default). Exactly one → that user. Zero or several →
   `completed_by_unresolved`; any read error (e.g. no ACL on `fsm.person` / `res.users`) → `completed_by_unreadable`.
   This refines FEAT-936 §8 Q1 for writes: the person's partner IS the identity (Q1's email == login observation held in
   the same cases, F003). `completed_by` is attribution of who did the field work, not authentication: `write_uid` stays
   the integration user (F008) and the approval is the authorization.
9. **Per-activity write (G3, G5, F008).** For each requested activity, in snapshot order:
   1. `action_done([id])`, then ALWAYS `read([id], ["state"])`. No exception is taken as a rollback: over XML-RPC Odoo
      raises a Fault (`cannot marshal None`) after committing because `action_done` returns `None` (F008; XML-RPC
      specific, `transport/xmlrpc.py:185-188` maps it to `OdooRPCError` with `faultCode`, which `_server_answered` would
      call "rolled back"). The exhaustive matrix (codex2 1):

      | `action_done` | read-back | outcome | warnings |
      |---|---|---|---|
      | returned | `done` | `done` | — |
      | raised (any) | `done` | `done` | `action_done_no_response` |
      | returned | `todo` | `error` | `action_done_no_effect` |
      | raised, Odoo answered (`_server_answered`) | `todo` | `error` (`detail` = `_user_error_message(exc)`) | — |
      | raised, no answer | `todo` | `unknown` | `outcome_unknown` |
      | any | `cancel`, other state, record missing | `unknown` | `unexpected_state:<state>` / `activity_missing` |
      | any | read raised | `unknown` | `verification_failed` |

      Every exception inside the loop is caught and mapped by this table: outcomes already collected are never lost.
      Stop at the first `error`/`unknown`; the remaining requested ids are `not_attempted`, in snapshot order.
   2. Only after a `done`, with a resolved user (codex2 5): `write([id], {"completed_by": uid})`, then ALWAYS read
      `completed_by` back, whether the write returned or raised. Read-back equals `uid` → attributed (no warning, even if
      the write raised); read-back is another value → `author_not_set`; read-back raised → `author_unverified`. Author
      problems never undo or fail a verified `done`.
10. **Then the order, and what the result says (G4, G5, codex S3, review 2, codex2 2, 6).**
    - `activities_applied: bool | None` — `True` when at least one outcome is `done`; `False` when every requested id is
      `not_attempted` or ended `error` (nothing committed); `None` when no outcome is `done` but one is `unknown`
      (cannot be known). `applied` keeps its FEAT-936 meaning (the ORDER changed in this call). A consumer reads both.
    - Any activity not `done` → `complete_fso` returns status `partial` with `applied=False` and does not call
      `action_complete`.
    - All `done` → the existing `action_complete` path runs unchanged (`_after_failed_complete` / `_verify_completed`);
      its `FsmStageResult` (whatever its status, including `completed` with `applied=True` and warning
      `action_complete_unconfirmed` after a commit-then-raise, `fieldservice.py:650`) is copied with
      `activities=<outcomes>` and `activities_applied=True` (`model_copy(update=...)`).
11. **Results.** `FsmActivityOutcome.outcome: done | error | unknown | not_attempted` (no `already_done`: the only window
    for it is between revalidation and `action_done`, and OCA `action_done` has no state guard, so it would re-stamp and
    read back as `done` — documented as a known race, review 3). `complete_fso_activities` status after approval:

    | outcomes | `FsmActivitiesResult.status` | `activities_applied` |
    |---|---|---|
    | all `done` | `done` | `True` |
    | some `done`, then `error`/`unknown` | `partial` | `True` |
    | first item `error` | `error` | `False` |
    | first item `unknown` | `partial` (warning `outcome_unknown`) | `None` |

    Before approval it returns `denied` / `conflict` / `blocked` / `error` per items 3–4 (`activities_applied=False`).
12. **Never cancel (Decision 3).** No code path calls `fsm.activity.action_cancel` or writes `state="cancel"`.

### Component Diagram
```
complete_fso_activities ─┐  _order_refusal / refuse_activities (pure)  ┐
complete_fso ────────────┼─ representative_user ─ summary ─ _confirm_rep ×1 ─ revalidate ─ apply_activities
get_fso_detail ──────────┴─ probe (_get_fields_metadata) + read_activities          (fieldservice_activities.py)
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `get_fso_detail` | extends | activities + pending + warnings |
| `_refuse_complete` | split | shared `_order_refusal` + complete-only checks |
| `_state_changed_since` | extends | `check_returns` flag |
| `complete_fso` | extends | optional `activity_ids`, `partial`, outcomes on every result |
| `_confirm_rep` | reused | once per public call |
| `_get_fields_metadata` | reused | capability probe |
| `_server_answered` | reused, not trusted for `action_done` | F008 |
| `Execute` alias (`fieldservice_returns.py:15`) | reused | |

### Data Models
```python
MAX_ACTIVITIES = 20

class FsmActivity(_OdooEntity):          # id = fsm.activity id (entity convention)
    name: str | None = None
    required: bool = False
    state: Literal["todo", "done", "cancel"] | None = None   # OCA 16.0 selection; unknown values fail validation → treated as unreadable
    sequence: int | None = None
    completed_by: Many2one = None
    completed_on: str | None = None

class FsmActivityOutcome(BaseModel):
    activity_id: int
    name: str | None = None
    outcome: Literal["done", "error", "unknown", "not_attempted"]
    completed_by: Many2one = None
    warnings: list[str] = Field(default_factory=list)   # §2.9 matrix codes + author_not_set, author_unverified, completed_by_unresolved, completed_by_unreadable
    detail: str | None = None                           # Odoo's user-facing message when outcome == "error"

class FsmActivitiesResult(BaseModel):
    order_id: int
    status: Literal["done", "partial", "denied", "conflict", "blocked", "error"]
    activities: list[FsmActivityOutcome] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    detail: str | None = None

# FsmOrderDetail += activities: list[FsmActivity] = []; activities_pending: list[str] = []
# FsmStageResult.status += "partial"; FsmStageResult += activities: list[FsmActivityOutcome] = [],
#                          activities_applied: bool | None = False   (§2.10: None = unknowable)
# FsmActivitiesResult += activities_applied: bool | None = False
# CompleteFsoInput += activity_ids: list[int] = []   (each >= 1, unique, len <= MAX_ACTIVITIES)
class CompleteFsoActivitiesInput(_OdooBaseInput):
    order_id: int = Field(..., ge=1)
    activity_ids: list[int] = Field(..., min_length=1, max_length=MAX_ACTIVITIES)   # each >= 1, unique
```
All additions are optional fields with defaults or new Literal values: existing consumers of `FsmOrderDetail`,
`FsmStageResult` and `complete_fso(order_id)` keep working; a consumer that switches on `FsmStageResult.status` must add
`partial` only if it passes `activity_ids`.

### New Public Interfaces
```python
@requires_permission("odoo.write")
@tool_schema(CompleteFsoActivitiesInput)
async def complete_fso_activities(self, order_id: int, activity_ids: list[int]) -> FsmActivitiesResult: ...
# complete_fso: (self, order_id: int) → (self, order_id: int, activity_ids: list[int] | None = None)   (additive)
```

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: models | R7 | `_OdooEntity`, `Many2one` `models/entities.py:19-28`; envelopes `fieldservice_envelopes.py:62,102`; `CompleteFsoInput` `fieldservice_inputs.py:203`. Does NOT Exist `FsmActivity` (query: `grep -rn "Activit" packages/ai-parrot-tools/src/parrot_tools/odoo/` → nothing) | G1, G3–G5 | 4 models + field additions + validators | ~90 |
| M2: activities module | R7 | `Execute` `fieldservice_returns.py:15`; `_get_fields_metadata` `toolkit.py:307`; `_server_answered` `fieldservice.py:106`. Does NOT Exist `fieldservice_activities.py` | G1–G5 | probe/read/normalize, refusals, summary text, revalidation, author resolution, executor | ~260 |
| M3: toolkit wiring | R7 | `get_fso_detail` `:322`, `_refuse_complete` `:580`, `_state_changed_since` `:596`, `complete_fso` `:606`, `_confirm_rep` `:510` | G1–G5 | split refusal, new tool, extended methods | ~110 |
| M4: exports | R6 | `models/__init__.py:127-170`; `fieldservice.py:28-46` import blocks | G3 | names in imports + `__all__` | ~12 |
| M5: tests | R7 | harness `tests/odoo/test_fieldservice_toolkit.py:46-91,471`; relative-import precedent `tests/contracts/test_flow.py:25` | G1–G5 | `tests/odoo/__init__.py` + new test file + surface/permission test edits | ~520 |
| M6: docs + changelog | R6 | `wiki/tools/odoo-fieldservice.md:29,127-137`; `CHANGELOG.md:8-12` | G1–G4 | updated sections + one changelog entry | ~50 |

Totals: 6 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 2 · new 4 · deferred 4 · est. new LOC ~1040

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1, M4, M6 | yes | §2 Data Models, §6 anchors | — |
| M2 | yes | §2 Overview 1, 4, 6–9 are the exact algorithm | — |
| M3 | yes | §2 Overview 3, 5, 10 | — |
| M5 | yes | §4 table | — |

### Module 1: models
- **Paths**: `models/fieldservice_entities.py`, `models/fieldservice_envelopes.py`, `models/fieldservice_inputs.py`
- **Interface Skeleton**: §2 Data Models. One shared validator `_unique_positive_ids(v: list[int]) -> list[int]`
  (each ≥ 1, no duplicates; ValueError names the offending id) used by both inputs.

### Module 2: activities module
- **Path**: `packages/ai-parrot-tools/src/parrot_tools/odoo/fieldservice_activities.py` (new, private, no tools)
- **Depends on**: M1
- **Interface Skeleton**:
  ```python
  from .fieldservice_returns import Execute          # verified: fieldservice_returns.py:15
  ACTIVITY_FIELDS = ["name", "required", "state", "sequence", "completed_by", "completed_on", "fsm_order_id"]
  NAME_MAX = 80

  def support_status(metadata: Mapping[str, Any] | Exception) -> Literal["supported", "unsupported", "unreadable"]:
      """Pure. metadata = result of toolkit._get_fields_metadata('fsm.activity') or the exception it raised."""
  async def read_activities(execute: Execute, order_id: int) -> list[FsmActivity]:
      """One search_read [("fsm_order_id","=",order_id)], fields ACTIVITY_FIELDS, order 'sequence, id'; to_activity each."""
  def to_activity(row: Mapping[str, Any]) -> FsmActivity:
      """False → None; drop fsm_order_id; keep unknown fields as extras."""
  def pending_required(activities: Sequence[FsmActivity]) -> list[FsmActivity]:
      """required and state == 'todo', snapshot order."""
  def clean_name(name: str | None) -> str:
      """Strip control characters, collapse whitespace, cut to NAME_MAX with '…'; '' when nothing is left."""
  def refuse_activities(activities: Sequence[FsmActivity], requested: Sequence[int], *, require_all_required: bool) -> tuple[str, list[str], str | None] | None:
      """Pure. §2 Overview 4 in order. None = may proceed; else (status, warnings, detail)."""
  def summary_items(activities: Sequence[FsmActivity], requested: Sequence[int]) -> str:
      """'<a>; <b>' of clean names in snapshot order."""
  def changed_after_approval(before: Sequence[FsmActivity], after: Sequence[FsmActivity] | None, requested: Sequence[int], *, compare_required: bool) -> bool:
      """Exactly §2.7 (the only definition): after None (unreadable) → True; a requested id missing, its clean_name
      changed, or not 'todo' → True; compare_required (complete_fso only) and the (id, state) set of required
      activities differs → True. Unrequested optional activities are ignored."""
  async def representative_user(execute: Execute, person_id: int) -> tuple[int | None, str | None, str | None]:
      """(user_id, display name, warning). Warning ∈ {None, 'completed_by_unresolved', 'completed_by_unreadable'}."""
  async def apply_activities(execute: Execute, activities: Sequence[FsmActivity], requested: Sequence[int], *, author_id: int | None, answered: Callable[[Exception], bool]) -> list[FsmActivityOutcome]:
      """§2 Overview 9. Never retries; always reads back after action_done; stops at the first error/unknown;
      never calls action_cancel."""
  ```

### Module 3: toolkit wiring
- **Path**: `packages/ai-parrot-tools/src/parrot_tools/odoo/fieldservice.py`
- **Depends on**: M1, M2
- **Interface Skeleton**:
  ```python
  async def _activity_snapshot(self, order_id: int) -> tuple[list[FsmActivity], str | None]:
      """(activities, warning) — warning ∈ {None, 'activities_unsupported', 'activities_unreadable'}; uses
      self._get_fields_metadata for fsm.activity and fsm.order (only successes are cached), its own
      _read_one('fsm.order', order_id, ['order_activity_ids']) and read_activities; returned ids != that list →
      'activities_unreadable' (§2.1 completeness). Never touches _ORDER_FIELDS or _read_order_stage."""
  async def _order_refusal(self, order_id: int, before: dict[str, Any], *, tool: Literal["complete", "activities"], with_activities: bool) -> tuple[str, list[str]] | None:
      """§2 Overview 3 table, minus returns_pending; split out of _refuse_complete (:580); awaits _stage_flags (:538)."""
  # _refuse_complete (:580): _order_refusal(tool='complete', with_activities=bool(ids)) + already_complete
  #   (only without ids) + returns_pending + refuse_activities(require_all_required=True)
  # _state_changed_since (:596): + check_returns: bool = True
  # get_fso_detail (:322): + _activity_snapshot → activities, activities_pending, warning appended
  # complete_fso (:606): (self, order_id, activity_ids=None); CompleteFsoInput(...) first; summary per §2.6 when ids;
  #   after approval: revalidate (§2.7), apply_activities, §2.10 result rules (model_copy on the existing paths)
  @requires_permission("odoo.write")
  @tool_schema(CompleteFsoActivitiesInput)
  async def complete_fso_activities(self, order_id: int, activity_ids: list[int]) -> FsmActivitiesResult:
      """Mark activities of a field service order as done after the representative's approval.

      Refusals before approval (order and activity rules); one approval naming every activity and the recorded
      author; revalidation; per-activity action_done with read-back. Never completes the order, never cancels."""
  ```
  The tool docstring is the LLM-facing description (repo convention): it must state that one approval covers the batch
  and that the order is not completed by this tool.

### Module 4: exports
- `models/__init__.py`: add `FsmActivity` (entities import :127), `FsmActivityOutcome` and `FsmActivitiesResult`
  (envelopes import :128), `CompleteFsoActivitiesInput` (inputs import :139), and all four to `__all__` (:152).
- `fieldservice.py`: the same names in its import blocks (:28, :37).

### Module 5: tests
- `packages/ai-parrot-tools/tests/odoo/__init__.py` (new, empty): `tests/odoo/` has none today (like a few other
  directories of the distribution); adding it lets the new file import the existing fakes relatively
  (`from .test_fieldservice_toolkit import _fake_transport, _approval, _make_fieldservice_toolkit, _calls`, precedent
  `tests/contracts/test_flow.py:25`). The task proves both odoo test files still collect and pass.
- `test_fieldservice_activities.py` (new): §4 table.
- `test_fieldservice_toolkit.py`: `BATCH2` (:107) gains `odoo_complete_fso_activities`;
  `test_write_tool_carries_permission_metadata` (:193-195) asserts the new tool's `odoo.write` permission.

### Module 6: docs + changelog
- `wiki/tools/odoo-fieldservice.md`: tool list (:29) gains `odoo_complete_fso_activities(order_id, activity_ids)` and
  the new `complete_fso` argument; "Completion is gated and verified" (:127-137) gains the activity gate, the
  `partial` status and `activities_applied`; a new "Activities" section (detail fields, refusals, single approval,
  author rule, Fault-after-commit read-back, no cancel).
- `CHANGELOG.md` `[Unreleased]` → `### Added` (:10): one entry for FEAT-1044.

---

## 4. Test Specification

### Unit Tests
| Test | Module | Description |
|---|---|---|
| `test_detail_lists_activities_and_pending` | M3 | 2 required todo + 1 done → pending names; `False` normalized to `None`; `fsm_order_id` not exposed |
| `test_detail_zero_activities_supported` | M2/M3 | supported, `order_activity_ids` empty → `[]`, no warning; complete proceeds |
| `test_no_addon_keeps_existing_reads` | M3 | no `fsm.activity` model and no `order_activity_ids`: `get_fso_detail`, `complete_fso` and `create_return_draft` behave as today (only the `activities_unsupported` warning on detail/complete) |
| `test_activity_error_detail_is_safe` | M2 | answered access / missing-record / technical faults → `detail=None`; a ValidationError → the same cleaned, capped text `_user_error_message` gives for completion |
| `test_revalidation_activities_tool_ignores_required_set` | M2 | unrelated required activity changes during approval → activities tool proceeds; complete_fso → conflict |
| `test_detail_activities_unsupported` | M2/M3 | fields_get without a required field → [] + `activities_unsupported`; probe cached |
| `test_detail_activities_unreadable_not_cached` | M2/M3 | fields_get raises → [] + `activities_unreadable`; next call probes again |
| `test_existing_complete_unchanged_without_activity_routes` | M3 | no activity routes; `complete_fso(order_id)` result equals today's (only an extra warning) |
| `test_complete_refused_before_approval_when_required_pending` | M3 | `blocked`, `activities_pending`, names in detail; approval never requested; no write |
| `test_optional_pending_does_not_block` | M3 | optional todo only → proceeds |
| `test_activity_ids_with_unreadable_activities_refused` | M3 | ids given + probe error → error `activities_unreadable` |
| `test_foreign_or_unknown_activity_refused` | M2 | id of another order → conflict; snapshot read filtered by the order |
| `test_not_todo_refused_atomically` | M2 | one done id in batch → conflict, nothing written |
| `test_activity_unreadable_name_refused` | M2 | empty name → `activity_unreadable:<id>` |
| `test_input_validation_direct_call` | M1/M3 | duplicates, 0, > 20 ids → ValidationError on a DIRECT method call, before any RPC |
| `test_order_refusal_table` | M3 | every row of §2.3 for both tools, incl. Completed + ids → `order_closed`, returns pending not applied to the activities tool |
| `test_single_approval_names_everything` | M3 | both tools: exactly one approval; summary names order, every activity and the author |
| `test_summary_sanitizes_names` | M2 | multi-line / control-char / 200-char name → one clean line, cut with "…" |
| `test_activity_changed_after_approval_is_conflict` | M2/M3 | re-read differs → conflict, no action_done |
| `test_action_done_fault_after_commit_is_done` | M2 | XML-RPC Fault "cannot marshal None" + read-back done → done + `action_done_no_response`; no retry |
| `test_action_done_error_stops_batch` | M2 | answered ValidationError + read-back todo → error; later ones `not_attempted` in order |
| `test_action_done_timeout_unknown` | M2 | transport timeout + read-back todo → unknown; partial; never replayed |
| `test_author_written_and_read_back` | M2 | one user → completed_by written and read back |
| `test_author_unresolved_or_unreadable` | M2 | 0 / 2 users → unresolved; missing partner → unresolved; read error → unreadable; activity still done |
| `test_author_write_failure_warns` | M2 | write raises + read-back equals uid → attributed, no warning; read-back differs → `author_not_set`; read-back raises → `author_unverified`; outcome stays done |
| `test_action_done_matrix` | M2 | every row of the §2.9 table incl. returned+todo → `action_done_no_effect`, cancel/missing → unknown, read-back raises → `verification_failed`; earlier outcomes kept |
| `test_activities_result_table` | M2/M3 | §2.11 table: all done / mixed / first error / first unknown → status and `activities_applied` True/False/None |
| `test_snapshot_incomplete_is_unreadable` | M2/M3 | search_read returns fewer ids than `order_activity_ids` (record rule) → `activities_unreadable`; ids refused before approval |
| `test_summary_ids_disambiguate_names` | M2 | two activities with the same (or same truncated) name → both ids in the summary |
| `test_renamed_activity_after_approval_is_conflict` | M2/M3 | requested activity renamed or deleted between approval and re-read → conflict, no write |
| `test_activity_tools_fail_closed_on_approval` | M3 | parameterized over both tools and direct calls: rejection, timeout, no route, non-`True` value, exception → no `action_done`, no author write, no `action_complete` |
| `test_complete_with_activities_then_order` | M3 | all done → action_complete runs; result `completed` with outcomes and `activities_applied` |
| `test_activities_kept_when_order_step_fails` | M3 | all done, action_complete raises and read-back shows not completed → existing error/conflict status, `applied` False, `activities_applied` True, outcomes present |
| `test_activities_kept_when_order_commit_then_raise` | M3 | all done, action_complete raises but read-back shows Completed → `completed`, `applied` True, `action_complete_unconfirmed`, outcomes present |
| `test_partial_never_completes_order` | M3 | one activity unknown → `partial`, action_complete never called |
| `test_no_cancel_path` | M2/M3 | no `action_cancel` call and no write of `state` in any test route; no cancel tool in the surface |
| `test_surface_includes_new_tool` | M3/M4 | `odoo_complete_fso_activities` in the surface with `odoo.write` (edits at :107, :193-195) |

### Integration Tests
None automated against a live Odoo (FEAT-936 keeps live checks out of CI); the consuming application re-runs F008's
check on its pre-production copy before enabling the release in production (§8 Q1).

### Validation Contract

runners:
- kind: pytest
  tests:
  - packages/ai-parrot-tools/tests/odoo/test_fieldservice_activities.py
  - packages/ai-parrot-tools/tests/odoo/test_fieldservice_toolkit.py
  - packages/ai-parrot-tools/tests/odoo/test_fieldservice_models.py

### Test Data / Fixtures
Fake transport routes extended with `("fsm.activity", "fields_get" | "search_read" | "action_done" | "write" | "read")`,
`("fsm.person", "read")`, `("res.users", "search_read")`; a route can mutate the fake state and then raise
`OdooRPCError(error_data={"faultCode": 1, ...})` to model F008.

---

## 5. Acceptance Criteria

- [ ] AC1: `get_fso_detail` returns `activities` and `activities_pending`; unsupported and unreadable are distinct
      warnings with `[]`; an unreadable probe is not cached; a snapshot whose ids differ from `order_activity_ids` is
      unreadable.
- [ ] AC2: `complete_fso` with a required `todo` activity not listed returns `blocked` / `activities_pending` with the
      names, without requesting approval and without any write; without `activity_ids` and without activity support it
      behaves as before.
- [ ] AC3: The §2.3 table holds for both tools; pending returns never block `complete_fso_activities`.
- [ ] AC4: Unknown, foreign, non-`todo`, unnamed, duplicate, non-positive or more than 20 activity ids are refused
      before approval (direct calls included); nothing is written.
- [ ] AC5: Each public call requests at most one approval, whose single-line summary names the order, every activity
      and the recorded author.
- [ ] AC6: After approval, any change §2.7 defines (requested id missing, renamed or not `todo`; required set changed for
      `complete_fso`; snapshot unreadable; order stage changed) returns `conflict` without writes.
- [ ] AC7: `action_done` outcomes follow the §2.9 matrix and are always read back; a Fault after commit is reported `done`; nothing is replayed; the
      first `error`/`unknown` stops the batch and `complete_fso` then never calls `action_complete` (`partial`).
- [ ] AC8: When activities were committed and the order step then fails or is ambiguous, the result still carries the
      outcomes and `activities_applied=True`; `applied` keeps its order-only meaning (True after a verified
      commit-then-raise); `activities_applied` follows the §2.10–2.11 tables, `None` when it cannot be known.
- [ ] AC9: `completed_by` is the representative's single internal user when resolvable and writable; otherwise the
      activity stays done and the outcome carries `completed_by_unresolved`, `completed_by_unreadable`, `author_not_set`
      or `author_unverified`; a write that raised but reads back the right user is attributed.
- [ ] AC9b: Both activity-writing entry points fail closed on every non-approval (FEAT-936 §2), direct calls included.
- [ ] AC10: No cancel or re-open path exists.
- [ ] AC11: Validation Contract green; `ruff check` and `black --check` (line length 120) clean on changed files; wiki and
      CHANGELOG updated; no deployment identifier or local path added to the repository.
- [ ] No public symbol, file or dependency beyond §3.

---

## 6. Codebase Contract

### Verified Imports
```python
from parrot.interfaces.odoointerface import OdooError, OdooRPCError        # verified: fieldservice.py:20
from parrot.tools.decorators import requires_permission, tool_schema       # verified: fieldservice.py:21
from .models.entities import Many2one, _OdooEntity                          # verified: models/entities.py:19,22
from .fieldservice_returns import Execute                                   # verified: fieldservice_returns.py:15
```

### Existing Class Signatures (current code; §3 says what changes)
```python
# fieldservice.py
def _server_answered(exc: Exception) -> bool: ...                       # :106 — any faultCode ⇒ "answered"; false premise for action_done (F008)
class OdooFieldServiceToolkit(OdooToolkit):                             # :150
    async def get_kiosk(self, location_id: int) -> FsmLocation          # :307
    async def get_fso_detail(self, order_id: int) -> FsmOrderDetail     # :322 (decorated :321)
    async def _confirm_rep(self, rep_id: int, operation: str, summary: str) -> bool        # :510
    async def _read_order_stage(self, order_id: int) -> dict[str, Any]  # :534
    def _stage_result(order_id: int, status: str, before: dict[str, Any], **extra: Any) -> FsmStageResult  # :575
    async def _refuse_complete(self, order_id: int, before: dict[str, Any]) -> FsmStageResult | None    # :580 — becomes _order_refusal + complete-only checks
    async def _state_changed_since(self, order_id: int, before: dict[str, Any]) -> bool    # :596 — gains check_returns
    async def complete_fso(self, order_id: int) -> FsmStageResult       # :606 (decorators :604-605) — gains activity_ids
    async def _after_failed_complete(...)                               # :637 — unchanged; result copied with outcomes
    async def _verify_completed(self, order_id: int, before: dict[str, Any]) -> FsmStageResult  # :662 — unchanged
    def _return_refusal(self, order_id: int, before: dict[str, Any]) -> FsmReturnDraftResult | None  # :682 — refusal precedent
    async def create_return_draft(...)                                  # :938; input model instantiated at :950
# toolkit.py: async def _execute(self, model, method, ...) :278; async def _get_fields_metadata(self, model) -> dict :307 (cache :315)
# parrot/tools/decorators.py: tool_schema(schema, description=None) :31 — only sets func._args_schema (:44)
# transport/xmlrpc.py: Fault → OdooRPCError(error_data={"faultCode": ...}) :185-188; client allow_none=True :87,92
# models/fieldservice_envelopes.py: FsmStageResult :62 (status Literal :66), FsmOrderDetail :102 (returns_pending :109)
# models/fieldservice_inputs.py: CompleteFsoInput :203, GetFsoDetailInput :209
# models/fieldservice_entities.py: FsmOrder :12, FsmLocation :23
```

### Odoo contract (OCA field-service 16.0, F001/F002; deployment F003/F008)
- `fsm.activity` fields: name, required, sequence, completed, completed_on (ro), completed_by (m2o res.users, ro), ref,
  fsm_order_id, fsm_template_id, state (todo/done/cancel, ro). Methods: `action_done`, `action_cancel` only.
- `fsm.order.order_activity_ids` (o2m, stored compute from template). `action_complete` raises for required + todo.
- Over XML-RPC `action_done` commits and then faults on marshalling `None` (F008). "readonly" fields are writable over
  RPC on the observed deployment (F008).

### Integration Points
| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| `complete_fso_activities` | `_confirm_rep` | call | `fieldservice.py:510` |
| `complete_fso` | `apply_activities` | call before `action_complete` | `fieldservice.py:606-635` |
| `get_fso_detail` | `_activity_snapshot` | call | `fieldservice.py:322-342` |
| `_activity_snapshot` | `_get_fields_metadata` | call | `toolkit.py:307` |

### Does NOT Exist (Anti-Hallucination)
- ~~`FsmActivity`, `FsmActivityOutcome`, `FsmActivitiesResult`, `CompleteFsoActivitiesInput`~~ — new (`grep -rn "Activit" packages/ai-parrot-tools/src/parrot_tools/odoo/` → nothing).
- ~~`fieldservice_activities.py`, `tests/odoo/__init__.py`, `tests/odoo/test_fieldservice_activities.py`~~ — new.
- ~~`fsm.activity.action_todo` / `action_reset`~~ — not in OCA 16.0 (F001).
- ~~a representative → `res.users` resolver in the toolkit~~ — approval routing uses `fsm.person` ids only (`_confirm_rep`).
- ~~input validation by `tool_schema`~~ — it only attaches the schema (`decorators.py:44`).

### Edit Sites (Blueprint Anchors)
Verified against: `6b4e8e88b3`

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot-tools/src/parrot_tools/odoo/fieldservice.py` | MODIFY | `from .models.fieldservice_envelopes import (` | `:28` | 1 |
| same | MODIFY | `from .models.fieldservice_inputs import (` | `:37` | 1 |
| same | MODIFY | `    async def get_fso_detail(self, order_id: int) -> FsmOrderDetail:` | `:322` | 1 |
| same | MODIFY | `            returns_pending=any(p.state not in _CLOSED_PICKING_STATES for p in returns),` | `:340` | 1 |
| same | MODIFY | `    async def _refuse_complete(self, order_id: int, before: dict[str, Any]) -> FsmStageResult | None:` | `:580` | 1 |
| same | MODIFY | `    async def _state_changed_since(self, order_id: int, before: dict[str, Any]) -> bool:` | `:596` | 1 |
| same | MODIFY | `    async def complete_fso(self, order_id: int) -> FsmStageResult:` | `:606` | 1 |
| `packages/ai-parrot-tools/src/parrot_tools/odoo/models/fieldservice_envelopes.py` | MODIFY | `class FsmStageResult(BaseModel):` | `:62` | 1 |
| same | MODIFY | `    returns_pending: bool = False` | `:109` | 1 |
| `packages/ai-parrot-tools/src/parrot_tools/odoo/models/fieldservice_inputs.py` | MODIFY | `class CompleteFsoInput(_OdooBaseInput):` | `:203` | 1 |
| `packages/ai-parrot-tools/src/parrot_tools/odoo/models/fieldservice_entities.py` | MODIFY | `class FsmLocation(_OdooEntity):` | `:23` | 1 |
| `packages/ai-parrot-tools/src/parrot_tools/odoo/models/__init__.py` | MODIFY | `from .fieldservice_entities import FsmLocation, FsmOrder` | `:127` | 1 |
| same | MODIFY | `from .fieldservice_envelopes import (` | `:128` | 1 |
| same | MODIFY | `from .fieldservice_inputs import (` | `:139` | 1 |
| same | MODIFY | `__all__ = [` | `:152` | 1 |
| `packages/ai-parrot-tools/tests/odoo/test_fieldservice_toolkit.py` | MODIFY | `BATCH2 = {"odoo_get_fso_detail", "odoo_create_return_draft"}` | `:107` | 1 |
| same | MODIFY | `    assert tools["odoo_complete_fso"]._required_permissions == frozenset({"odoo.write"})` | `:195` | 1 |
| `wiki/tools/odoo-fieldservice.md` | MODIFY | `` - `odoo_complete_fso(order_id)` — completes an order after approval, returns `FsmStageResult` `` | `:29` | 1 |
| same | MODIFY | `- **Completion is gated and verified.** ...` (line start) | `:127` | 1 |
| `CHANGELOG.md` | MODIFY | `## [Unreleased]` | `:8` | 1 |
| `packages/ai-parrot-tools/src/parrot_tools/odoo/fieldservice_activities.py` | CREATE | — | — | — |
| `packages/ai-parrot-tools/tests/odoo/__init__.py` | CREATE | — | — | — |
| `packages/ai-parrot-tools/tests/odoo/test_fieldservice_activities.py` | CREATE | — | — | — |

---

## 7. Implementation Notes & Constraints

### Patterns to Follow
- Private module + bound `_execute`, like `fieldservice_returns.py`; tools stay on the toolkit class.
- Refusal envelopes like `_return_refusal` (`:682`); input model instantiated first like `create_return_draft` (`:950`).
- Strict `_confirm_rep`; summaries name records; read back after every write; never replay (FEAT-936 §2).
- `fieldservice.py` is 965 lines: logic goes to the new module, the class only wires.
- Google-style docstrings, strict types, `self.logger`, black 120 (`.agent/rules/codebase-conventions.md`).

### Known Risks / Gotchas
- `_server_answered` treats any XML-RPC Fault as a rollback; for `action_done` that is false (F008). Do not change
  `_server_answered` globally (it is right for `action_complete`'s ValidationError); `apply_activities` always reads back.
- Race: another user can complete or change an activity between the revalidation read and `action_done`. OCA
  `action_done` has no state guard, so it re-stamps `completed_on`/`completed_by`; the read-back shows `done`. Accepted.
- `completed_by` is "readonly" in the field definition but writable over RPC on the observed deployment (F008); another
  deployment could refuse it → `author_not_set`, never a failure.
- Consumers that build a toolkit per call pay one extra `fields_get` on `fsm.activity` per `get_fso_detail` (the cache
  is per instance, by design: no global state).
- Write access to `fsm.activity` and read access to `fsm.person` / `res.users` for the integration user were observed
  (F003); record rules may differ elsewhere — reported as warnings, never guessed around.
- Deployment addons could override `action_done`; read-back is the only truth.

### External Dependencies
None.

---

## Decisions

```yaml
schema_version: 1
document_id: odoo-fso-activities
entries:
  - id: activity-completion-takes-the-rep-approval
    statement: Completing field-service activities through the toolkit is a write that takes exactly one representative approval per call, covering every activity of the batch and, for complete_fso, the order as well.
    relation: requires
    about: [tools]
    targets: [file:packages/ai-parrot-tools/src/parrot_tools/odoo/fieldservice.py]
    contradicts: []
    supersedes: []
    rationale: "FEAT-936 G4 requires approval for every write; one approval per batch keeps approvers from being asked once per activity."
    rejected_alternatives: ["no approval for activities (rejected by the owner: breaks G4)", "one approval per activity (too many prompts)"]
  - id: completed-by-is-rep-attribution
    statement: When an activity is completed through the toolkit, completed_by is set to the representative's single internal Odoo user (fsm.person partner) when it can be resolved and written; write_uid stays the integration user and the approval is the authorization.
    relation: constrains
    about: [tools]
    targets: [file:packages/ai-parrot-tools/src/parrot_tools/odoo/fieldservice.py]
    contradicts: []
    supersedes: []
    rationale: "Representatives complete activities with their own user when they work in Odoo; the consuming application acts for them."
    rejected_alternatives: ["leave the integration user as completed_by", "per-representative Odoo credentials"]
  - id: toolkit-never-cancels-activities
    statement: The toolkit never cancels or re-opens field-service activities.
    relation: forbids
    about: [tools]
    targets: [file:packages/ai-parrot-tools/src/parrot_tools/odoo/fieldservice.py]
    contradicts: []
    supersedes: []
    rationale: "In OCA 16.0 only required activities in todo block completion; cancelling one would bypass the deployment's rule."
    rejected_alternatives: ["a cancel tool for optional activities only"]
```

## Decision Waivers

## Consequences

<!-- decision-audit: input_digest=sha256:5d59edff451fd8a35f625d6690fd98c39c61d4eae448b3dc0bde0b3356092288 evaluation_digest=sha256:aed0daeb9e606de0f731dd0fd85ebf89ea69d8fa4b62a62b43e4cff6edba512c rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- `possible-supersession` [advisory]; waived_by: not recorded; participants: adr:spec:odoo-fso-activities#activity-completion-takes-the-rep-approval@1, adr:spec:odoo-fso-activities#completed-by-is-rep-attribution@1; scope: file:packages/ai-parrot-tools/src/parrot_tools/odoo/fieldservice.py; message: adr:spec:odoo-fso-activities#activity-completion-takes-the-rep-approval and adr:spec:odoo-fso-activities#completed-by-is-rep-attribution share targets and about without an explicit link
- `possible-supersession` [advisory]; waived_by: not recorded; participants: adr:spec:odoo-fso-activities#completed-by-is-rep-attribution@1, adr:spec:odoo-fso-activities#toolkit-never-cancels-activities@1; scope: file:packages/ai-parrot-tools/src/parrot_tools/odoo/fieldservice.py; message: adr:spec:odoo-fso-activities#completed-by-is-rep-attribution and adr:spec:odoo-fso-activities#toolkit-never-cancels-activities share targets and about without an explicit link
- `possible-supersession` [advisory]; waived_by: not recorded; participants: adr:spec:odoo-fso-activities#activity-completion-takes-the-rep-approval@1, adr:spec:odoo-fso-activities#toolkit-never-cancels-activities@1; scope: file:packages/ai-parrot-tools/src/parrot_tools/odoo/fieldservice.py; message: adr:spec:odoo-fso-activities#activity-completion-takes-the-rep-approval and adr:spec:odoo-fso-activities#toolkit-never-cancels-activities share targets and about without an explicit link
- `potential-conflict` [advisory]; waived_by: not recorded; participants: adr:spec:odoo-fso-activities#completed-by-is-rep-attribution@1, adr:spec:odoo-fso-activities#toolkit-never-cancels-activities@1; scope: file:packages/ai-parrot-tools/src/parrot_tools/odoo/fieldservice.py; message: adr:spec:odoo-fso-activities#completed-by-is-rep-attribution (constrains) and adr:spec:odoo-fso-activities#toolkit-never-cancels-activities (forbids) govern overlapping scope
- `potential-conflict` [advisory]; waived_by: not recorded; participants: adr:spec:odoo-fso-activities#activity-completion-takes-the-rep-approval@1, adr:spec:odoo-fso-activities#toolkit-never-cancels-activities@1; scope: file:packages/ai-parrot-tools/src/parrot_tools/odoo/fieldservice.py; message: adr:spec:odoo-fso-activities#activity-completion-takes-the-rep-approval (requires) and adr:spec:odoo-fso-activities#toolkit-never-cancels-activities (forbids) govern overlapping scope

Diagnostics:
- none

Coverage:
- Subsystems: tools
- Unmapped tags: fieldservice, hitl, oca, odoo
- Targets resolved: 1/1
- Impact complete: true
- Inventory complete: true
- Omitted ids: not recorded

```json
{
  "coverage": {
    "impact_complete": true,
    "inventory_complete": true,
    "omitted_ids": [],
    "subsystems": [
      "tools"
    ],
    "targets_resolved": 1,
    "targets_total": 1,
    "unmapped_tags": [
      "fieldservice",
      "hitl",
      "oca",
      "odoo"
    ]
  },
  "diagnostics": [],
  "evaluation_digest": "sha256:aed0daeb9e606de0f731dd0fd85ebf89ea69d8fa4b62a62b43e4cff6edba512c",
  "exit_code": 0,
  "findings": [
    {
      "blocking": false,
      "fingerprint": "sha256:8def29b1159b5e242f51c7aa5a8b3b040f3e5c8e3e4ac80638ad75309a5e9127",
      "kind": "possible-supersession",
      "message": "adr:spec:odoo-fso-activities#activity-completion-takes-the-rep-approval and adr:spec:odoo-fso-activities#completed-by-is-rep-attribution share targets and about without an explicit link",
      "participants": [
        {
          "decision_id": "adr:spec:odoo-fso-activities#activity-completion-takes-the-rep-approval",
          "revision": 1
        },
        {
          "decision_id": "adr:spec:odoo-fso-activities#completed-by-is-rep-attribution",
          "revision": 1
        }
      ],
      "rule_version": 1,
      "scope": [
        "file:packages/ai-parrot-tools/src/parrot_tools/odoo/fieldservice.py"
      ],
      "waived_by": null
    },
    {
      "blocking": false,
      "fingerprint": "sha256:95e6a0b3410be926cab469aea27a8bc0e6463d50a54722bfd18c3ea802642de6",
      "kind": "possible-supersession",
      "message": "adr:spec:odoo-fso-activities#completed-by-is-rep-attribution and adr:spec:odoo-fso-activities#toolkit-never-cancels-activities share targets and about without an explicit link",
      "participants": [
        {
          "decision_id": "adr:spec:odoo-fso-activities#completed-by-is-rep-attribution",
          "revision": 1
        },
        {
          "decision_id": "adr:spec:odoo-fso-activities#toolkit-never-cancels-activities",
          "revision": 1
        }
      ],
      "rule_version": 1,
      "scope": [
        "file:packages/ai-parrot-tools/src/parrot_tools/odoo/fieldservice.py"
      ],
      "waived_by": null
    },
    {
      "blocking": false,
      "fingerprint": "sha256:ce62753d3c45b93b6356fb25a97b7ddbee7e1d337918e693509490557876b985",
      "kind": "possible-supersession",
      "message": "adr:spec:odoo-fso-activities#activity-completion-takes-the-rep-approval and adr:spec:odoo-fso-activities#toolkit-never-cancels-activities share targets and about without an explicit link",
      "participants": [
        {
          "decision_id": "adr:spec:odoo-fso-activities#activity-completion-takes-the-rep-approval",
          "revision": 1
        },
        {
          "decision_id": "adr:spec:odoo-fso-activities#toolkit-never-cancels-activities",
          "revision": 1
        }
      ],
      "rule_version": 1,
      "scope": [
        "file:packages/ai-parrot-tools/src/parrot_tools/odoo/fieldservice.py"
      ],
      "waived_by": null
    },
    {
      "blocking": false,
      "fingerprint": "sha256:b0be0d36922752118ad1692da974ce5b72ea270508e9c58c10b35d54065f6764",
      "kind": "potential-conflict",
      "message": "adr:spec:odoo-fso-activities#completed-by-is-rep-attribution (constrains) and adr:spec:odoo-fso-activities#toolkit-never-cancels-activities (forbids) govern overlapping scope",
      "participants": [
        {
          "decision_id": "adr:spec:odoo-fso-activities#completed-by-is-rep-attribution",
          "revision": 1
        },
        {
          "decision_id": "adr:spec:odoo-fso-activities#toolkit-never-cancels-activities",
          "revision": 1
        }
      ],
      "rule_version": 1,
      "scope": [
        "file:packages/ai-parrot-tools/src/parrot_tools/odoo/fieldservice.py"
      ],
      "waived_by": null
    },
    {
      "blocking": false,
      "fingerprint": "sha256:ed63c16a40c3b1b5c6d11c72b03d42684d53790da24eb076808160a4c88dad9d",
      "kind": "potential-conflict",
      "message": "adr:spec:odoo-fso-activities#activity-completion-takes-the-rep-approval (requires) and adr:spec:odoo-fso-activities#toolkit-never-cancels-activities (forbids) govern overlapping scope",
      "participants": [
        {
          "decision_id": "adr:spec:odoo-fso-activities#activity-completion-takes-the-rep-approval",
          "revision": 1
        },
        {
          "decision_id": "adr:spec:odoo-fso-activities#toolkit-never-cancels-activities",
          "revision": 1
        }
      ],
      "rule_version": 1,
      "scope": [
        "file:packages/ai-parrot-tools/src/parrot_tools/odoo/fieldservice.py"
      ],
      "waived_by": null
    }
  ],
  "input_digest": "sha256:5d59edff451fd8a35f625d6690fd98c39c61d4eae448b3dc0bde0b3356092288",
  "snapshot": {
    "approvals_digest": "6e5b5a5fb07d04ec7e7cdbf3afac1a634711ea195aa4061a8261bcf61b19992f",
    "config_digest": "sha256:a6bce9c0800713c30eaa78146ad0c06399f6ec0e9b083129e494abb6fd073343",
    "inventory": {},
    "rules_version": 1,
    "structural_revision": "sha256:0728c30cd4879723165727fc7c1ff3126ea2a10f416f4f546730e4f2ba17bcbd",
    "taxonomy_digest": "27e82ce95be2f39f18b60533117a3fe30f38b4a95c87fb24c1911ecf4d2e4bda"
  },
  "status": "pass"
}
```

## 8. Open Questions

- [ ] Q1: Re-run F008's check on the consuming application's pre-production copy against the released toolkit before
      enabling it in production. — *Owner: consuming application*
- [x] Q2: Human approval for activities? — *Resolved in proposal*: yes, one approval per batch (FEAT-936 G4).
- [x] Q3: Recorded author? — *Resolved in proposal*: the representative's Odoo user; F008 proved the write works.
- [x] Q4: Cancel tool? — *Resolved in proposal*: not offered.
- [x] Q5: Optional pending activities block completion? — *Resolved (proposal U2 default)*: no, as Odoo.

---

## 9. Design Research Cross-Check

> Model: `gpt-5.6-luna` · Status: completed · Brief: the accepted proposal + verified anchors ·
> Transcript: `sdd/state/FEAT-1044/design_research/`. The run's final message returned an empty list after a failed
> sub-agent spawn; the 10 suggestions are its last full answer, recovered verbatim from its log
> (`suggestions.final-empty.json` kept for audit). A second, independent adversarial review of v0.1 by a Claude subagent
> (15 findings, all CONFIRMED after checking its evidence) and a Codex review of the consuming application's spec
> deltas shaped v0.2; a Codex adversarial review of v0.2 (12 findings: 10 confirmed, 2 partly rejected) shaped v0.3; a Codex verification pass shaped v0.4.
> Dispositions: `sdd/state/FEAT-1044/reviews/`.

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|
| S1 | Share one private activity executor (architecture) | CONFIRM | one approval by construction | §2.6, M2 |
| S2 | Validate ownership/company before approval (api) | CONFIRM | snapshot by order id after the scoped order read | §2.1, §2.4 |
| S3 | Partial-write and unknown-outcome semantics (risk) | CONFIRM | stop at first error/unknown; `partial`; outcomes on every result | §2.9–2.10, AC7–AC8 |
| S4 | already_done vs refusal contradiction (api) | CONFIRM | atomic refusal; `already_done` removed (unreachable) | §2.4, §2.11 |
| S5 | Revalidate required set after approval (risk) | CONFIRM | `changed_after_approval` | §2.7, AC6 |
| S6 | Author fail-closed and verifiable (risk) | CONFIRM | one user by partner; read back; three warnings | §2.8–2.9, AC9 |
| S7 | No approval with missing names (risk) | CONFIRM | `activity_unreadable` refusal | §2.4 |
| S8 | Batch reads, per-record writes (architecture) | CONFIRM | one search_read snapshot | §2.1 |
| S9 | Capability probe (architecture) | CONFIRM | `_get_fields_metadata`; unsupported vs unreadable | §2.1–2.2, AC1 |
| S10 | Stateful tests (testing) | CONFIRM | §4 table | §4 |

Summary: **10** confirmed · **0** rejected · **0** escalated.

---

## 10. Documentation

- **Policy**: `required` — `wiki/tools/odoo-fieldservice.md` (tool list, completion gate, new "Activities" section) and
  a `CHANGELOG.md` `[Unreleased]` entry.

---

## Worktree Strategy

- One feature worktree; sub-worktree per task.
- Module graph: M2 → M1; M3 → M1, M2; M4 → M1; M5 → M3, M4; M6 → M3. M1 first.
- Shared files: `fieldservice.py` (M3, M4 import blocks) — serialize M4 after M3 or fold the imports into M3.
- Exclusive resources: none.
- Cross-feature: none in this repository; downstream consumers adopt it after release.

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-18 | Juan2coder / Claude | Initial spec from the accepted proposal, live tests F003/F008 and codex research |
| 0.2 | 2026-12-18 | Juan2coder / Claude | Adversarial review: order-refusal table per tool, outcomes kept when the order step fails, `already_done` removed, probe unsupported vs unreadable, sanitized and bounded approval summary naming the author, explicit input validation, Decisions block, test package, CHANGELOG, docs anchors, public-repo wording |
| 0.3 | 2026-12-18 | Juan2coder / Claude | Codex review: exhaustive action_done/read-back matrix, result tables with `activities_applied` True/False/None, ids in the approval summary, one normative revalidation definition, async `_order_refusal`, author read-back after a raised write, snapshot completeness against `order_activity_ids`, fail-closed approval tests for both tools, commit-then-raise test |
| 0.4 | 2026-12-18 | Juan2coder / Claude | Codex verification pass (25/27 resolved + 4 new, all confirmed): existing order reads untouched (snapshot does its own capability-aware relation read), single revalidation definition in the skeleton, safe activity error detail, valid empty snapshot, `Execute` anchor `:15` |
