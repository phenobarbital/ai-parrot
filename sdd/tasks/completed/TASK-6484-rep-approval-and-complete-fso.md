# TASK-6484: Rep approval gate (_confirm_rep) and complete_fso

**Feature**: FEAT-936 — OdooFieldServiceToolkit
**Spec**: `sdd/specs/odoo-fieldservice-toolkit.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: L (4-8h)
**Depends-on**: TASK-6483
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 3, first batch. Q5 and Q6 are resolved (spec v0.5.1), so this task adds:
- the strict rep-approval gate `_confirm_rep`;
- `complete_fso`.

The three other writes stay out of this batch: `create_return_draft` waits on the Q2 staging write test,
and `validate_loading_pick` / `validate_returns` / `_verify_manager_pin` wait on Q4.

**Q5 contract.**
- `fsm.order.action_complete` is the completion action.
- The terminal predicate is a closed stage named "Completed" ("Cancelled" is closed but is not a completion).
- When the order has an incoming picking that is neither `done` nor `cancel`, the representative cannot
  complete it: return `status="blocked"`, `applied=False`, warning `returns_pending`, and write nothing.
  The warehouse manager completes the order after validating the return.

**Q6 contract.**
- The approvers are `approval_targets[rep_id]` (the representative's manager), supplied by the consumer and
  delivered through `approval_channel`.
- There is no default mapping. Missing targets, no manager, any exception, rejection, timeout or a
  non-`True` value all mean **not approved**.

---

## Scope

**Ladder**: R7 · reuses `OdooToolkit._execute` (`odoo/toolkit.py:278`) and `HumanInteractionManager.request_human_input` (`parrot/human/manager.py:1399`) · est. 260 LOC (M3 total; this batch ~110)

- Implement `_confirm_rep(rep_id, operation, summary) -> bool` exactly per spec §2 "Rep approval".
- Implement `complete_fso(order_id) -> FsmStageResult` with `@requires_permission("odoo.write")` and
  `@tool_schema(CompleteFsoInput)`, plus three small private helpers: `_read_order_stage`,
  `_returns_pending` and `_is_completed_stage`.

**NOT in scope**:
- `create_return_draft`, `validate_loading_pick`, `validate_returns`, `_verify_manager_pin`.
- Moving an order to the pending-return stage (the deployment's own process).
- Any direct `stage_id` write.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-tools/src/parrot_tools/odoo/fieldservice.py` | MODIFY | `_confirm_rep`, `complete_fso` and helpers |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
# Add to fieldservice.py's import block:
from parrot.human import (  # verified: packages/ai-parrot/src/parrot/human/__init__.py:24-64 (lazy export map), :130
    HumanInteraction,
    InteractionStatus,
    InteractionType,
    TimeoutAction,
    get_default_human_manager,
)
from .models.fieldservice_envelopes import FsmStageResult  # created by TASK-6481
from .models.fieldservice_inputs import CompleteFsoInput   # created by TASK-6481
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/human/manager.py
class HumanInteractionManager:  # line 64
    async def request_human_input(self, interaction: HumanInteraction,
                                  channel: str = "telegram") -> InteractionResult:  # line 1399
        # journals before dispatch; may raise HitlAuditUnavailable (human/journal.py:18, a RuntimeError) or ValueError

# packages/ai-parrot/src/parrot/human/models.py
class InteractionType(str, Enum):   # line 64 — APPROVAL
class InteractionStatus(str, Enum): # line 75 — COMPLETED
class TimeoutAction(str, Enum):     # line 108 — CANCEL
class HumanInteraction(BaseModel):  # line 558 — question: str, context: Optional[str], interaction_type,
                                    #   target_humans: List[str], timeout: float = 7200.0, timeout_action
class InteractionResult(BaseModel): # line 786 — status, consolidated_value: Any, timed_out: bool

# packages/ai-parrot/src/parrot/human/__init__.py
def get_default_human_manager() -> Optional["HumanInteractionManager"]:  # line 130

# packages/ai-parrot/src/parrot/tools/decorators.py
def requires_permission(*permissions: str):  # line 9 — metadata only, not enforcement
def tool_schema(schema, description=None):   # line 39

# fieldservice.py (TASK-6482/6483): self._human_manager, self._approval_channel, self._approval_targets,
#   self._order_domain, self._search_all, self._m2o_id, self._read_one (base, line 294)
```

**Odoo wire contract (§8 Q5):**
- `fsm.order.action_complete` is a record action called as `_execute("fsm.order", "action_complete", [[order_id]])`.
- `fsm.order` fields: `stage_id`, `person_id`, `name`, `company_id`. `fsm.stage` fields: `name`, `is_closed`.
- Pending returns: `stock.picking` with `fsm_order_id = order_id`, `picking_type_code = "incoming"`,
  `state not in ("done", "cancel")`.

### Does NOT Exist
- ~~`ToolManager._confirm_call` as the domain gate~~ — it returns without approval when no guard is configured (spec §2). Gate explicitly here.
- ~~a stage-write fallback like Helpdesk `_transition`~~ — forbidden (AC12, spec §2).
- ~~a `returns_pending` status literal~~ — use `status="blocked"` with that warning (spec v0.5.1 Q5).
- ~~a stage-id configuration parameter~~ — the terminal predicate is `is_closed and name == "Completed"` (§8 Q5).

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot-tools/src/parrot_tools/odoo/fieldservice.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/human/manager.py#HumanInteractionManager.request_human_input",
    "sym:packages/ai-parrot/src/parrot/human/__init__.py#get_default_human_manager",
    "sym:packages/ai-parrot/src/parrot/human/models.py#HumanInteraction",
    "sym:packages/ai-parrot/src/parrot/human/models.py#InteractionResult",
    "sym:packages/ai-parrot-tools/src/parrot_tools/odoo/toolkit.py#OdooToolkit._execute",
    "sym:packages/ai-parrot-tools/src/parrot_tools/odoo/toolkit.py#OdooToolkit._read_one"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- `_confirm_rep` catches **every** exception from the approval call and returns `False`, logging a sanitized
  warning (spec §2: `HitlAuditUnavailable`/`ValueError` mean not approved, never retry-and-proceed).
- Approval only when `result.status == InteractionStatus.COMPLETED`, `result.consolidated_value is True` and
  `result.timed_out is False`. A consensus conflict dict is not `True`.
- The approval question names the order (name and id) and the operation, so the approval is bound to
  that order (spec §2).
- Re-read the stage after approval. If it changed meanwhile, return `conflict` without calling the action (spec §2 stale state).
- Read back after `action_complete`. Only an observed completed stage means `completed`/`applied=True`. An
  unchanged stage returns `status="error"` with warning `no_state_change`. Never replay the action.
- An exception from `action_complete` returns `status="error"` with a sanitized message (type name only)
  and is never re-raised.
- Complexity ≤ 10 and ≤ 60 lines per function. That is why the three helpers exist.

---

## Implementation Blueprint

### Steps (in order)
1. Extend the import block — *why*: only contract symbols.
2. Add `_confirm_rep` — *why*: TASK-6487 tests it in isolation and later batches reuse it.
3. Add `_read_order_stage`, `_returns_pending` and `_is_completed_stage`.
4. Add `complete_fso` and fill the `FILL IN`s; `ruff check` + `black`.

### `packages/ai-parrot-tools/src/parrot_tools/odoo/fieldservice.py` (MODIFY)
```python
# occurrences: 1 (verified after TASK-6482: grep -c 'from parrot.human import HumanInteractionManager' fieldservice.py)
# REPLACE that import line with:
from parrot.human import (
    HumanInteraction,
    HumanInteractionManager,
    InteractionStatus,
    InteractionType,
    TimeoutAction,
    get_default_human_manager,
)
# and add next to the other fieldservice model imports:
from .models.fieldservice_envelopes import FsmStageResult
from .models.fieldservice_inputs import CompleteFsoInput
```

```python
# AFTER — append inside class OdooFieldServiceToolkit (end of class)
    async def _confirm_rep(self, rep_id: int, operation: str, summary: str) -> bool:
        """Ask the representative's trusted approvers; anything but an explicit, timely True is False."""
        targets = self._approval_targets.get(rep_id)
        manager = self._human_manager or get_default_human_manager()
        if not targets or manager is None:
            self.logger.warning("approval unavailable for %s (rep=%s): no targets or manager", operation, rep_id)
            return False
        interaction = HumanInteraction(
            question=summary,
            interaction_type=InteractionType.APPROVAL,
            target_humans=list(targets),
            timeout_action=TimeoutAction.CANCEL,
        )
        try:
            result = await manager.request_human_input(interaction, channel=self._approval_channel)
        except Exception as exc:  # noqa: BLE001 — every failure means "not approved" (spec §2)
            self.logger.warning("approval failed for %s (rep=%s): %s", operation, rep_id, type(exc).__name__)
            return False
        return (
            result.status == InteractionStatus.COMPLETED
            and result.consolidated_value is True
            and result.timed_out is False
        )

    async def _read_order_stage(self, order_id: int) -> dict[str, Any]:
        """Read the order's stage, rep, name and company ({} when missing)."""
        return await self._read_one("fsm.order", order_id, ["name", "stage_id", "person_id", "company_id"])

    async def _is_completed_stage(self, stage: Any) -> bool:
        """True when the stage is closed and named "Completed" (§8 Q5 terminal predicate)."""
        # FILL IN: stage id via _m2o_id; read fsm.stage ["name","is_closed"]; return is_closed and name == "Completed" — bounded by §8 Q5
        raise NotImplementedError

    async def _returns_pending(self, order_id: int) -> bool:
        """True when an incoming picking of the order is neither done nor cancelled."""
        rows = await self._search_all(
            "stock.picking",
            [("fsm_order_id", "=", order_id), ("picking_type_code", "=", "incoming"),
             ("state", "not in", ["done", "cancel"])],
            ["id"],
        )
        return bool(rows)
```

```python
# AFTER — append below _returns_pending
    @requires_permission("odoo.write")
    @tool_schema(CompleteFsoInput)
    async def complete_fso(self, order_id: int) -> FsmStageResult:
        """Complete a field service order after the representative's approval.

        Blocked while returns are pending (the warehouse manager closes those orders). Calls
        ``action_complete`` and verifies the order reached the "Completed" stage; never writes
        ``stage_id`` directly.
        """
        before = await self._read_order_stage(order_id)
        if not before:
            return FsmStageResult(order_id=order_id, status="error", applied=False, warnings=["not_found"])
        # FILL IN (in this order, each returning an FsmStageResult with from_stage=before["stage_id"]):
        #   1. company mismatch (self._company_id set and != company) → "error", warning "out_of_company"
        #   2. await _is_completed_stage(before stage) → "already_complete", applied=False
        #   3. stage closed but not completed (cancelled) → "conflict"
        #   4. await _returns_pending(order_id) → "blocked", warning "returns_pending"
        #   5. rep = _m2o_id(person_id); None → "denied", warning "no_representative"
        #   6. not await _confirm_rep(rep, "complete_fso", f"Complete {name} (#{order_id})?") → "denied"
        #   7. re-read; stage changed → "conflict"
        #   8. try _execute("fsm.order","action_complete",[[order_id]]) except Exception → "error" (type name only)
        #   9. re-read; completed → "completed", applied=True, method_used="action_complete", stage_id/stage_name set;
        #      otherwise → "error", warning "no_state_change"
        #   Extract steps into helpers if complete_fso exceeds complexity 10 — bounded by §8 Q5, AC7, AC12
        raise NotImplementedError
```
**Why this shape**: the gate is the verbatim spec §2 rule. The ordering in `complete_fso` puts cheap,
read-only refusals before the approval prompt, so no one is asked to approve an order that cannot
complete. The post-approval re-read covers stale state, and the post-action read-back covers "RPC
returned but nothing changed".

### FILL IN checklist
- [ ] `_is_completed_stage` — `is_closed` and named "Completed"; bounded by §8 Q5
- [ ] `complete_fso` steps 1–9; bounded by §8 Q5, AC7, AC12; complexity ≤ 10 per function

---

## Acceptance Criteria

- [ ] `_confirm_rep` returns `False`, with no RPC write, for each of: missing targets, no manager, an exception
      (including `RuntimeError`/`ValueError`), `status != COMPLETED`, a non-`True` value, or `timed_out`.
- [ ] `complete_fso` never calls `action_complete` when:
  - the order is missing or already complete;
  - the order is cancelled;
  - returns are pending (`blocked` + `returns_pending`);
  - there is no representative;
  - approval is denied;
  - the stage changed after approval.
- [ ] After `action_complete`, the status comes from the read-back. An unchanged stage gives `error` / `no_state_change`.
- [ ] There is no `write` on `fsm.order.stage_id` anywhere.
- [ ] `complete_fso` carries `requires_permission("odoo.write")` metadata.
- [ ] `ruff check` is clean.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/test_odoo_toolkit.py -q`

---

## Test Specification

Covered by TASK-6487 (`test_rep_approval_fails_closed`, `test_rep_approval_binds_payload`,
`test_complete_fso_postcondition`).

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug odoo-fieldservice-toolkit --feature-id FEAT-936`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — every `Depends-on` task must be `"done"` in `sdd/tasks/index/odoo-fieldservice-toolkit.json`
4. **Verify the Codebase Contract** before writing any code
5. **Update status** → `"in-progress"` (set `started_at`) and commit only that index file
6. **Implement** from the blueprint; complete every `# FILL IN:`; never change a fixed signature or path
7. **Verify** the acceptance criteria — run the Validation Commands
8. **Commit the code** — only the files this task lists
9. **Close** with `parrot sdd task close TASK-6484 odoo-fieldservice-toolkit verified`
10. **Fill in the Completion Note**, then commit the staged SDD state

---

## Completion Note

*(Agent fills this in when done)*

**Completed by**: sdd-worker (sequential fallback)
**Date**: 2026-12-15
**Notes**: `_confirm_rep`, `complete_fso`, `_read_order_stage`, `_is_completed_stage`, `_returns_pending` per blueprint.
To keep complexity <= 10 I extracted four more private helpers: `_stage_flags` (one `fsm.stage` read giving name and
is_closed), `_stage_result`, `_refuse_complete` (steps 1-5, all read-only, run before anyone is asked to approve) and
`_verify_completed` (step 9). Statuses/warnings: out_of_company, already_complete, conflict
(order_closed_not_completed), blocked (returns_pending), denied (no_representative / approval_not_granted),
conflict (stage_changed_after_approval), error (action_failed:<ExcType> / no_state_change). No write on stage_id.
Validation: test_odoo_toolkit green; ruff clean; fake-manager smoke over 14 scenarios (happy path, already complete,
cancelled, returns pending, no rep, denied, consensus-conflict dict, timeout, journal RuntimeError, no targets,
stale stage, unchanged stage, wrong company): `action_complete` was only called in the happy and no-state-change cases.

**Deviations from spec**: none
