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
**Author**: Juan Ruffato (with Claude)
**Status**: draft
**Target version**: next ai-parrot-tools release
**Source**: `sdd/proposals/odoo-fso-activities.proposal.md` (accepted) · research `sdd/state/FEAT-1044/`
**Extends**: FEAT-936 `sdd/specs/odoo-fieldservice-toolkit.spec.md` (all its §2 Authorization rules apply unchanged)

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
- G1: `get_fso_detail` returns the order's activities and the names of required activities still pending.
- G2: `complete_fso` refuses before approval while a required activity would remain `todo`.
- G3: a new tool `complete_fso_activities(order_id, activity_ids)` completes a batch of activities under ONE human
  approval (FEAT-936 G4), recorded under the representative's Odoo user when it can be resolved and written.
- G4: `complete_fso(order_id, activity_ids)` completes the listed activities and the order under the SAME single
  approval, so a consuming app can send "complete this order, these activities are done" as one request.
- G5: every write outcome is read back; ambiguous outcomes are reported, never replayed (FEAT-936 §2 Mutation outcomes).

### Non-Goals (explicitly out of scope)
- Deferred: cancelling or re-opening activities. `cancel` unblocks completion in OCA (F002); a cancel tool would be a
  bypass of the deployment's completion rule.
- Deferred: completing activities inside `create_return_draft`'s approval.
- Deferred: creating activities or editing `fsm.template` activities.
- Any deployment identifier (hosts, companies, people, order numbers) in this repository (FEAT-936 §8).

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:60da691c44ad710f9c573c9e3313b73a02f218061e8239fc5e60365ac7638335 evaluation_digest=sha256:a255949dacdfc6f82bbc2ce2613ab8b8fc814b0b2adde66d48e259049ca6bd92 rules_version=1 status=pass -->

No eligible decisions govern subsystems: tools

## 2. Architectural Design

### Overview

1. **One read snapshot (codex S8, S9).** A private module `fieldservice_activities.py` (same pattern as
   `fieldservice_returns.py`) reads an order's activities with ONE `search_read` on `fsm.activity`
   `[("fsm_order_id", "=", order_id)]` ordered `sequence, id`, after the order itself was read through the company-scoped
   `_order_domain` (so activities inherit the order's scope). On first use the toolkit probes `fsm.activity` with
   `fields_get` once per instance (as `get_kiosk` does for locations, `fieldservice.py:306-320`); when the model or a
   required field is missing, reads return `activities=[]` with warning `activities_unsupported` and `complete_fso`
   behaves exactly as today.
2. **Detail (G1).** `FsmOrderDetail` gains `activities: list[FsmActivity]` and `activities_pending: list[str]` (names of
   `required` + `todo`, in snapshot order).
3. **Refusals before approval (G2, codex S2, S4, S7).** For both write tools, in this order, nothing is approved and
   nothing is written when:
   - the order is out of company / closed / has no representative (existing `_refuse_complete` rules);
   - `activity_ids` contains an id not in the order's snapshot (unknown or another order's) → `conflict`,
     warning `activity_not_in_order:<id>`;
   - a requested activity is not `todo` → `conflict`, warning `activity_not_todo:<id>` (atomic: the batch is refused,
     never partly accepted; an `already_done` outcome is only possible after a post-approval race, item 5);
   - duplicate ids → input validation error (Pydantic), before any RPC;
   - `complete_fso` only: a `required` + `todo` activity is NOT in `activity_ids` → `blocked`, warning
     `activities_pending`, `detail` = "Pending required activities: <names>" (≤ 200 chars, existing `detail` rule);
   - an activity name is missing in the snapshot → refuse with `activity_unreadable:<id>` (the approval must name the
     records; ids alone are not enough, codex S7).
   Optional pending activities never block (Odoo does not block on them; proposal U2 default).
4. **One approval (G3, G4, codex S1).** The outer public tool builds the summary and calls `_confirm_rep` once:
   - `complete_fso_activities`: "Mark activities of field service order <name> (#<id>) as done: <a>; <b>."
   - `complete_fso` with ids: "Complete field service order <name> (#<id>) and mark as done: <a>; <b>."
   A private executor `apply_activities(...)` in `fieldservice_activities.py` does the post-approval work and never asks
   for approval itself; both tools call it, so one approval covers the batch by construction.
5. **Post-approval revalidation (codex S5).** After approval, re-read the snapshot. If any requested activity left
   `todo`, any required activity appeared/changed, or order stage/person/company changed (`_state_changed_since`),
   return `conflict` (`activities_changed_after_approval` / existing `stage_changed_after_approval`) and write nothing.
6. **Per-activity write (G3, G5, F008).** For each requested activity, in snapshot order:
   1. `action_done([id])`. Any exception is NOT taken as a rollback: Odoo's xmlrpc endpoint can raise a Fault
      (`cannot marshal None`) after committing because `action_done` returns `None` (F008). Always read the activity
      back; `state == "done"` → applied (warning `action_done_no_response` when it raised), `todo` + server answered →
      `error` with `detail`, `todo` + no answer → `unknown`. Stop the batch at the first `error`/`unknown`; the rest are
      `not_attempted`.
   2. Author: `representative_user(person_id)` resolves exactly one active internal `res.users` whose `partner_id` equals
      the `fsm.person.partner_id` (codex S6); zero or several → warning `completed_by_unresolved`, no write. With one user:
      `write([id], {"completed_by": uid})`, read back; mismatch or exception → warning `author_not_set`. Author problems
      never undo or fail a verified `done`.
7. **Then the order (G4).** `complete_fso` runs `action_complete` only when every requested activity ended `done` and the
   re-read shows no required `todo`; otherwise it returns `partial` with the per-activity outcomes and does not call
   `action_complete` (codex S3). The existing `_after_failed_complete` / `_verify_completed` paths are unchanged.
8. **Results.** `FsmActivitiesResult(order_id, status: done|partial|denied|conflict|blocked|error, activities:
   list[FsmActivityOutcome], warnings, detail)`; `FsmActivityOutcome(activity_id, name, outcome: done|already_done|error|
   unknown|not_attempted, completed_by: Many2one, warnings)`. `FsmStageResult` gains `status` value `partial` and
   `activities: list[FsmActivityOutcome] = []`.

### Component Diagram
```
complete_fso_activities ─┐                  ┌─ refuse_activities (pure, snapshot)
complete_fso ────────────┼─ _confirm_rep ×1 ─┤
                         │                  └─ apply_activities ── action_done / read-back / author write
get_fso_detail ──────────┴──── read_activities (one search_read + fields_get probe)
                                 fieldservice_activities.py (private)
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `OdooFieldServiceToolkit.get_fso_detail` | extends | activities + pending names |
| `_refuse_complete` | extends | activity refusals |
| `complete_fso` | extends | optional `activity_ids`, `partial` |
| `_confirm_rep` | reused | one call per public tool invocation |
| `_server_answered` | reused, not trusted for `action_done` | F008 |
| `get_kiosk` `fields_get` probe | pattern | capability probe |

### Data Models
```python
class FsmActivity(_OdooEntity):
    name: str | None = None
    required: bool = False
    state: str | None = None          # "todo" | "done" | "cancel" on OCA 16.0
    sequence: int | None = None
    completed_by: Many2one = None
    completed_on: str | None = None

class FsmActivityOutcome(BaseModel):
    activity_id: int
    name: str | None = None
    outcome: Literal["done", "already_done", "error", "unknown", "not_attempted"]
    completed_by: Many2one = None
    warnings: list[str] = Field(default_factory=list)
    detail: str | None = None

class FsmActivitiesResult(BaseModel):
    order_id: int
    status: Literal["done", "partial", "denied", "conflict", "blocked", "error"]
    activities: list[FsmActivityOutcome] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    detail: str | None = None

# FsmOrderDetail += activities: list[FsmActivity] = []; activities_pending: list[str] = []
# FsmStageResult.status += "partial"; FsmStageResult += activities: list[FsmActivityOutcome] = []
# CompleteFsoInput += activity_ids: list[int] = []   (each >= 1, unique)
class CompleteFsoActivitiesInput(_OdooBaseInput):
    order_id: int = Field(..., ge=1)
    activity_ids: list[int] = Field(..., min_length=1)   # each >= 1, unique
```

### New Public Interfaces
```python
@requires_permission("odoo.write")
@tool_schema(CompleteFsoActivitiesInput)
async def complete_fso_activities(self, order_id: int, activity_ids: list[int]) -> FsmActivitiesResult: ...
# complete_fso(self, order_id: int, activity_ids: list[int] | None = None) -> FsmStageResult   (additive)
```

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: models | R7 | `_OdooEntity`, `Many2one` `models/entities.py:19-28`; envelopes `fieldservice_envelopes.py:62,102`; `CompleteFsoInput` `fieldservice_inputs.py:203`. Does NOT Exist `FsmActivity` (query: `grep -rn "FsmActivity" packages/ai-parrot-tools/src`) | G1, G3, G4 | 4 models + 2 field additions | ~70 |
| M2: activities module | R7 | `_search_all` `fieldservice.py:206`, `_execute` `toolkit.py:278`, `_server_answered` `fieldservice.py:106`, private-module pattern `fieldservice_returns.py`. Does NOT Exist `fieldservice_activities.py` | G1–G5 | read + probe, refuse, apply, user resolution | ~220 |
| M3: toolkit wiring | R7 | `get_fso_detail` `:322`, `_refuse_complete` `:580`, `_state_changed_since` `:596`, `complete_fso` `:606`, `_confirm_rep` `:510` | G1–G4 | new tool + 3 extended methods | ~90 |
| M4: exports | R6 | `models/__init__.py:127-160` | G3 | names in import + `__all__` | ~10 |
| M5: tests | R7 | harness `tests/odoo/test_fieldservice_toolkit.py:46-91,471` | G1–G5 | new test file | ~420 |
| M6: docs | R6 | `wiki/tools/odoo-fieldservice.md` | G1–G4 | one section | ~40 |

Totals: 6 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 2 · new 4 · deferred 3 · est. new LOC ~850

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1, M4, M6 | yes | §2 Data Models | — |
| M2 | yes | §2 Overview 1, 3, 5, 6 are the exact algorithm | — |
| M3 | yes | §2 Overview 3–7 | — |
| M5 | yes | §4 table | — |

### Module 1: models
- **Paths**: `models/fieldservice_entities.py`, `models/fieldservice_envelopes.py`, `models/fieldservice_inputs.py`
- **Interface Skeleton**: §2 Data Models. `activity_ids` validator: every id ≥ 1, no duplicates (ValueError).

### Module 2: activities module
- **Path**: `packages/ai-parrot-tools/src/parrot_tools/odoo/fieldservice_activities.py` (new, private, no tools)
- **Depends on**: M1
- **Interface Skeleton**:
  ```python
  Execute = Callable[..., Awaitable[Any]]   # the toolkit's bound _execute (toolkit.py:278)
  ACTIVITY_FIELDS = ["name", "required", "state", "sequence", "completed_by", "completed_on", "fsm_order_id"]

  async def supported(execute: Execute) -> bool:
      """fields_get on fsm.activity; True when every ACTIVITY_FIELDS entry exists. Caller caches per instance."""
  async def read_activities(execute: Execute, order_id: int) -> list[FsmActivity]:
      """One search_read [("fsm_order_id","=",order_id)] order 'sequence, id'. Caller has already scoped the order."""
  def pending_required(activities: Sequence[FsmActivity]) -> list[FsmActivity]:
      """required and state == 'todo', snapshot order."""
  def refuse_activities(activities: Sequence[FsmActivity], requested: Sequence[int], *, require_all_required: bool) -> tuple[str, list[str], str | None] | None:
      """Pure. None = may proceed; else (status, warnings, detail) per §2 Overview 3 (conflict / blocked)."""
  def summary_items(activities: Sequence[FsmActivity], requested: Sequence[int]) -> str:
      """'<a>; <b>' in snapshot order (names already guaranteed by refuse_activities)."""
  def changed_after_approval(before: Sequence[FsmActivity], after: Sequence[FsmActivity], requested: Sequence[int]) -> bool:
      """True if a requested one left todo or the set/state of required activities differs."""
  async def representative_user(execute: Execute, person_id: int) -> int | None:
      """fsm.person.partner_id → exactly one res.users (active, share=False, same partner_id); else None."""
  async def apply_activities(execute: Execute, activities: Sequence[FsmActivity], requested: Sequence[int], *, author_id: int | None, answered: Callable[[Exception], bool]) -> list[FsmActivityOutcome]:
      """§2 Overview 6. Never retries action_done; always reads back after it; stops at first error/unknown."""
  ```

### Module 3: toolkit wiring
- **Path**: `packages/ai-parrot-tools/src/parrot_tools/odoo/fieldservice.py`
- **Depends on**: M1, M2
- **Interface Skeleton**:
  ```python
  # get_fso_detail (:322) → activities + activities_pending (unsupported → [] + warning activities_unsupported)
  # _refuse_complete (:580) → after existing checks, refuse_activities(..., require_all_required=True)
  # _state_changed_since (:596) → unchanged; the activity re-check is separate (changed_after_approval)
  # complete_fso (:606) → signature (self, order_id: int, activity_ids: list[int] | None = None); validated through
  #   CompleteFsoInput; summary lists activities when given; after approval: re-read, changed_after_approval → conflict,
  #   apply_activities, any non-done → status "partial" (no action_complete), else the existing action_complete path;
  #   the returned FsmStageResult carries activities outcomes.
  @requires_permission("odoo.write")
  @tool_schema(CompleteFsoActivitiesInput)
  async def complete_fso_activities(self, order_id: int, activity_ids: list[int]) -> FsmActivitiesResult:
      """Refusals → one approval → revalidation → apply_activities. Never calls action_complete."""
  ```

### Module 4: exports
- `models/__init__.py`: import and `__all__` add `FsmActivity`, `FsmActivityOutcome`, `FsmActivitiesResult`,
  `CompleteFsoActivitiesInput`.

### Module 5: tests
- **Path**: `packages/ai-parrot-tools/tests/odoo/test_fieldservice_activities.py` (new; imports the helpers of
  `test_fieldservice_toolkit.py` rather than copying them).

### Module 6: docs
- `wiki/tools/odoo-fieldservice.md`: "Activities" section (detail fields, the two tools, refusals, author rule, no cancel).

---

## 4. Test Specification

### Unit Tests
| Test | Module | Description |
|---|---|---|
| `test_detail_lists_activities_and_pending` | M3 | order with 2 required todo + 1 done → pending names |
| `test_detail_activities_unsupported` | M2/M3 | fields_get without fsm.activity → [] + warning; one probe per instance |
| `test_complete_refused_before_approval_when_required_pending` | M3 | `blocked`, `activities_pending`, names in detail, approval never requested, no write |
| `test_optional_pending_does_not_block` | M3 | optional todo only → proceeds |
| `test_foreign_or_unknown_activity_refused` | M2 | id of another order → conflict, no approval |
| `test_not_todo_refused_atomically` | M2 | one done id in batch → conflict, nothing written |
| `test_duplicate_ids_rejected_by_input` | M1 | ValueError before any RPC |
| `test_single_approval_for_batch` | M3 | `complete_fso_activities` and `complete_fso(activity_ids)` request exactly one approval naming every activity |
| `test_activity_changed_after_approval_is_conflict` | M2/M3 | re-read differs → conflict, no action_done |
| `test_action_done_fault_after_commit_is_done` | M2 | action_done raises Fault "cannot marshal None", read-back done → done + `action_done_no_response`, no retry |
| `test_action_done_error_stops_batch` | M2 | answered ValidationError, read-back todo → error; later ones not_attempted; no action_complete |
| `test_action_done_timeout_unknown` | M2 | transport timeout, read-back todo → unknown, partial, never replayed |
| `test_author_written_and_read_back` | M2 | one user → write completed_by, read-back matches |
| `test_author_unresolved_zero_or_many` | M2 | 0 / 2 users → `completed_by_unresolved`, activity still done |
| `test_author_write_mismatch_warns` | M2 | write ok but read-back differs → `author_not_set` |
| `test_complete_with_activities_then_order` | M3 | all done → action_complete path runs; result carries outcomes |
| `test_partial_never_completes_order` | M3 | one activity unknown → status partial, action_complete not called |
| `test_surface_includes_new_tool` | M3/M4 | tool listed, carries `odoo.write` permission metadata |

### Integration Tests
None automated against a live Odoo (FEAT-936 keeps live checks out of CI); the consuming app re-runs F008's check on
its pre-production copy before release (§8 Q1).

### Validation Contract

runners:
- kind: pytest
  tests:
  - packages/ai-parrot-tools/tests/odoo/test_fieldservice_activities.py
  - packages/ai-parrot-tools/tests/odoo/test_fieldservice_toolkit.py
  - packages/ai-parrot-tools/tests/odoo/test_fieldservice_models.py

### Test Data / Fixtures
Fake transport routes extended with `("fsm.activity", "fields_get" | "search_read" | "action_done" | "write" | "read")`,
`("fsm.person", "read")`, `("res.users", "search_read")`; a route can raise `OdooRPCError` with
`error_data={"faultCode": 1, ...}` after mutating the fake state, to model F008.

---

## 5. Acceptance Criteria

- [ ] AC1: `get_fso_detail` returns `activities` and `activities_pending`; an instance without `fieldservice_activity`
      returns `[]` + `activities_unsupported` and behaves as before.
- [ ] AC2: `complete_fso` with a required `todo` activity not listed returns `blocked` / `activities_pending` with the
      names, without requesting approval and without any write.
- [ ] AC3: Unknown, foreign, non-`todo` or duplicate activity ids are refused before approval; nothing is written.
- [ ] AC4: Each public call requests at most one approval, whose summary names the order and every activity.
- [ ] AC5: After approval a changed activity set returns `conflict` without writes.
- [ ] AC6: `action_done` outcomes are always read back; a Fault after commit is reported `done`; nothing is replayed;
      the first `error`/`unknown` stops the batch and `complete_fso` then never calls `action_complete` (`partial`).
- [ ] AC7: `completed_by` is the representative's single active internal user when resolvable and writable; otherwise the
      activity stays done and the result carries `completed_by_unresolved` or `author_not_set`.
- [ ] AC8: No cancel or re-open path exists.
- [ ] AC9: Validation Contract green; `ruff` clean on changed files; wiki section added; no deployment identifier added
      to the repository.
- [ ] No public symbol, file or dependency beyond §3.

---

## 6. Codebase Contract

### Verified Imports
```python
from parrot.interfaces.odoointerface import OdooError, OdooRPCError        # verified: fieldservice.py:20
from parrot.tools.decorators import requires_permission, tool_schema       # verified: fieldservice.py:21
from .models.entities import Many2one, _OdooEntity                          # verified: models/entities.py:19,22
from . import fieldservice_returns as returns                               # verified: fieldservice.py:26 (pattern)
```

### Existing Class Signatures
```python
# fieldservice.py
_ORDER_FIELDS = ["name", "stage_id", "person_id", "location_id", "scheduled_date_start", "company_id"]  # :56
def _server_answered(exc: Exception) -> bool: ...                       # :106 — Fault ⇒ "rolled back" (false for action_done, F008)
class OdooFieldServiceToolkit(OdooToolkit):                             # :150
    async def _search_all(...)                                          # :206
    async def get_kiosk(self, location_id: int) -> FsmLocation          # :307 — fields_get probe pattern (:315 warning)
    async def get_fso_detail(self, order_id: int) -> FsmOrderDetail     # :322 (decorated :321)
    async def _confirm_rep(self, rep_id: int, operation: str, summary: str) -> bool        # :510
    async def _read_order_stage(self, order_id: int) -> dict[str, Any]  # :534
    def _stage_result(order_id: int, status: str, before: dict[str, Any], **extra: Any) -> FsmStageResult  # :575
    async def _refuse_complete(self, order_id: int, before: dict[str, Any]) -> FsmStageResult | None    # :580
    async def _state_changed_since(self, order_id: int, before: dict[str, Any]) -> bool    # :596
    async def complete_fso(self, order_id: int) -> FsmStageResult       # :606 (decorators :604-605)
    async def _after_failed_complete(...)                               # :637
    async def _verify_completed(self, order_id: int, before: dict[str, Any]) -> FsmStageResult  # :662
# toolkit.py: async def _execute(self, model: str, method: str, ...)  # :278
# models/fieldservice_envelopes.py: FsmStageResult :62 (status Literal :66), FsmOrderDetail :102 (returns_pending :109)
# models/fieldservice_inputs.py: CompleteFsoInput :203, GetFsoDetailInput :209
# models/fieldservice_entities.py: FsmOrder :12, FsmLocation :23
```

### Odoo contract (OCA field-service 16.0, F001/F002; deployment F003/F008)
- `fsm.activity` fields: name, required, sequence, completed, completed_on (ro), completed_by (m2o res.users, ro),
  ref, fsm_order_id, fsm_template_id, state (todo/done/cancel, ro). Methods: `action_done`, `action_cancel` only.
- `fsm.order.order_activity_ids` (o2m, stored compute from template). `action_complete` raises for required + todo.
- Over XML-RPC `action_done` commits and then faults on marshalling `None` (F008).

### Integration Points
| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| `complete_fso_activities` | `_confirm_rep` | call | `fieldservice.py:510` |
| `complete_fso` | `fieldservice_activities.apply_activities` | call before `action_complete` | `fieldservice.py:606-635` |
| `get_fso_detail` | `read_activities` | call | `fieldservice.py:322-342` |

### Does NOT Exist (Anti-Hallucination)
- ~~`FsmActivity`, `FsmActivityOutcome`, `FsmActivitiesResult`, `CompleteFsoActivitiesInput`~~ — new (`grep -rn "Activit" packages/ai-parrot-tools/src/parrot_tools/odoo/` returns nothing).
- ~~`fieldservice_activities.py`~~ — new.
- ~~`fsm.activity.action_todo` / `action_reset`~~ — not in OCA 16.0 (F001).
- ~~a representative → `res.users` resolver in the toolkit~~ — routing uses `fsm.person` ids only (`_confirm_rep`).

### Edit Sites (Blueprint Anchors)
Verified against: `e6e5860d06`

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot-tools/src/parrot_tools/odoo/fieldservice.py` | MODIFY | `    async def get_fso_detail(self, order_id: int) -> FsmOrderDetail:` | `:322` | 1 |
| same | MODIFY | `            returns_pending=any(p.state not in _CLOSED_PICKING_STATES for p in returns),` | `:340` | 1 |
| same | MODIFY | `    async def _refuse_complete(self, order_id: int, before: dict[str, Any]) -> FsmStageResult | None:` | `:580` | 1 |
| same | MODIFY | `    async def complete_fso(self, order_id: int) -> FsmStageResult:` | `:606` | 1 |
| same | MODIFY | `    async def _verify_completed(self, order_id: int, before: dict[str, Any]) -> FsmStageResult:` | `:662` | 1 |
| `packages/ai-parrot-tools/src/parrot_tools/odoo/models/fieldservice_envelopes.py` | MODIFY | `class FsmStageResult(BaseModel):` | `:62` | 1 |
| same | MODIFY | `    returns_pending: bool = False` | `:109` | 1 |
| `packages/ai-parrot-tools/src/parrot_tools/odoo/models/fieldservice_inputs.py` | MODIFY | `class CompleteFsoInput(_OdooBaseInput):` | `:203` | 1 |
| `packages/ai-parrot-tools/src/parrot_tools/odoo/models/fieldservice_entities.py` | MODIFY | `class FsmLocation(_OdooEntity):` | `:23` | 1 |
| `packages/ai-parrot-tools/src/parrot_tools/odoo/models/__init__.py` | MODIFY | `from .fieldservice_entities import FsmLocation, FsmOrder` | `:127` | 1 |
| same | MODIFY | `    "FsmOrder",` | `:154` | 1 |
| `packages/ai-parrot-tools/tests/odoo/test_fieldservice_toolkit.py` | MODIFY | `BATCH2 = {"odoo_get_fso_detail", "odoo_create_return_draft"}` | `:107` | 1 |
| `wiki/tools/odoo-fieldservice.md` | MODIFY | (new "Activities" section) | — | — |
| `packages/ai-parrot-tools/src/parrot_tools/odoo/fieldservice_activities.py` | CREATE | — | — | — |
| `packages/ai-parrot-tools/tests/odoo/test_fieldservice_activities.py` | CREATE | — | — | — |

---

## 7. Implementation Notes & Constraints

### Patterns to Follow
- Private module + bound `_execute`, like `fieldservice_returns.py`; tools stay on the toolkit class.
- Strict `_confirm_rep`; summaries name records; read back after every write; never replay (FEAT-936 §2).
- `fieldservice.py` is 965 lines: logic goes to the new module, the class only wires.

### Known Risks / Gotchas
- `_server_answered` treats any XML-RPC Fault as a rollback; for `action_done` that is false (F008). Do not change
  `_server_answered` globally (it is right for `action_complete`'s ValidationError); `apply_activities` simply always
  reads back.
- `completed_by` is "readonly" in the field definition but writable over RPC on the target deployment (F008); another
  deployment could refuse it → `author_not_set`, never a failure.
- Write access to `fsm.activity` for the integration user was observed (F003); record rules may differ elsewhere.
- Deployment addons could override `action_done`; read-back is the only truth.

### External Dependencies
None.

---

## Consequences

<!-- decision-audit: input_digest=sha256:60da691c44ad710f9c573c9e3313b73a02f218061e8239fc5e60365ac7638335 evaluation_digest=sha256:a255949dacdfc6f82bbc2ce2613ab8b8fc814b0b2adde66d48e259049ca6bd92 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- `SPEC_BLOCK_MISSING`; path: /home/juanfran1512/Documents/navigator/AI-BOTS/ai-parrot/sdd/specs/odoo-fso-activities.spec.md; message: no fenced yaml block under '## Decisions'

Coverage:
- Subsystems: tools
- Unmapped tags: fieldservice, hitl, oca, odoo
- Targets resolved: 0/0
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
    "targets_resolved": 0,
    "targets_total": 0,
    "unmapped_tags": [
      "fieldservice",
      "hitl",
      "oca",
      "odoo"
    ]
  },
  "diagnostics": [
    {
      "code": "SPEC_BLOCK_MISSING",
      "decision_id": null,
      "message": "no fenced yaml block under '## Decisions'",
      "path": "/home/juanfran1512/Documents/navigator/AI-BOTS/ai-parrot/sdd/specs/odoo-fso-activities.spec.md"
    }
  ],
  "evaluation_digest": "sha256:a255949dacdfc6f82bbc2ce2613ab8b8fc814b0b2adde66d48e259049ca6bd92",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:60da691c44ad710f9c573c9e3313b73a02f218061e8239fc5e60365ac7638335",
  "snapshot": {
    "approvals_digest": "6e5b5a5fb07d04ec7e7cdbf3afac1a634711ea195aa4061a8261bcf61b19992f",
    "config_digest": "sha256:a6bce9c0800713c30eaa78146ad0c06399f6ec0e9b083129e494abb6fd073343",
    "inventory": {},
    "rules_version": 1,
    "structural_revision": "sha256:b11fe8e33d80455017c18de7c66615b790b28eae29c88d3cc6defc398db393fb",
    "taxonomy_digest": "27e82ce95be2f39f18b60533117a3fe30f38b4a95c87fb24c1911ecf4d2e4bda"
  },
  "status": "pass"
}
```

## 8. Open Questions

- [ ] Q1: Re-run F008's check on the consuming app's pre-production copy against the released toolkit before enabling
      it in production. — *Owner: consuming app*
- [x] Q2: Human approval for activities? — *Resolved in proposal*: yes, one approval per batch (FEAT-936 G4).
- [x] Q3: Recorded author? — *Resolved in proposal*: the representative's Odoo user; F008 proved the write works.
- [x] Q4: Cancel tool? — *Resolved in proposal*: not offered.
- [x] Q5: Optional pending activities block completion? — *Resolved (proposal U2 default)*: no, as Odoo.

---

## 9. Design Research Cross-Check

> Model: `gpt-5.6-luna` · Status: completed · Brief: the accepted proposal + verified anchors ·
> Transcript: `sdd/state/FEAT-1044/design_research/`. The run's final message returned an empty list after a failed
> sub-agent spawn; the 10 suggestions are its last full answer, recovered verbatim from `codex.log`
> (`suggestions.final-empty.json` kept for audit).

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|
| S1 | Share one private activity executor (architecture) | CONFIRM | one approval by construction | §2.4, M2 |
| S2 | Validate ownership/company before approval (api) | CONFIRM | snapshot by order id after the scoped order read | §2.3 |
| S3 | Partial-write and unknown-outcome semantics (risk) | CONFIRM | stop at first error/unknown; `partial`; F008 adds the after-commit Fault case | §2.6–2.8, AC6 |
| S4 | already_done vs refusal contradiction (api) | CONFIRM | atomic refusal before approval; already_done only after a race | §2.3, AC3 |
| S5 | Revalidate required set after approval (risk) | CONFIRM | `changed_after_approval` | §2.5, AC5 |
| S6 | Author fail-closed and verifiable (risk) | CONFIRM | exactly one user by partner; read back; warnings | §2.6, AC7 |
| S7 | No approval with missing names (risk) | CONFIRM | `activity_unreadable` refusal | §2.3 |
| S8 | Batch reads, per-record writes (architecture) | CONFIRM | one search_read snapshot | §2.1 |
| S9 | Capability probe (architecture) | CONFIRM | once per instance, degrade to [] | §2.1, AC1 |
| S10 | Stateful tests (testing) | CONFIRM | §4 table | §4 |

Summary: **10** confirmed · **0** rejected · **0** escalated.

---

## 10. Documentation

- **Policy**: `required` — `wiki/tools/odoo-fieldservice.md` gains an "Activities" section.

---

## Worktree Strategy

- One feature worktree; sub-worktree per task.
- Module graph: M2 → M1; M3 → M1, M2; M4 → M1; M5 → M3; M6 → M3. M1 first.
- Shared files: none between modules except `models/__init__.py` (M4 only).
- Exclusive resources: none.
- Cross-feature: consumers (fieldsync FEAT-892) depend on this release.

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-18 | Juan Ruffato / Claude | Initial spec from the accepted proposal, live tests F003/F008 and codex research |
