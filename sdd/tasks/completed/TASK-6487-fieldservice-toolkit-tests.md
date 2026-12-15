# TASK-6487: Toolkit tests — read path, catalog, rep approval, complete_fso

**Feature**: FEAT-936 — OdooFieldServiceToolkit
**Spec**: `sdd/specs/odoo-fieldservice-toolkit.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: L (4-8h)
**Depends-on**: TASK-6484, TASK-6485
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 5, second file. It covers the first batch's behavior with a fake transport and a fake
approval manager: no live Odoo, Redis, Telegram or LLM. The tests of the three deferred writes
(`create_return_draft`, `validate_loading_pick`, `validate_returns`) are added to this same file by the
later batch that implements them.

The spec §4 rows covered here:
- `test_fieldservice_surface_and_exports`, for the batch-1 surface;
- `test_inherited_confirmation_metadata`;
- `test_fieldservice_configuration_and_lifecycle`;
- `test_fieldservice_catalog_is_local`;
- `test_route_selection_and_day_bounds`;
- `test_summaries_product_uom_and_provenance`;
- `test_kiosk_verified_relations`;
- `test_rep_approval_fails_closed`;
- `test_rep_approval_binds_payload`, minus the return-draft half;
- `test_complete_fso_postcondition`;
- `test_fieldservice_json2_call_contracts`, for the read and complete call tuples;
- the integration row `test_default_prefix_collision`.

---

## Scope

**Ladder**: R7 · fake-transport pattern `_fake_transport` (`packages/ai-parrot/tests/test_odoo_helpdesk_toolkit.py:68`) · 0 non-test LOC

- Create `packages/ai-parrot-tools/tests/odoo/test_fieldservice_toolkit.py` with local fixtures
  `_fake_transport` (same shape as the Helpdesk one) and `_make_fieldservice_toolkit`. The transport also needs
  a small `(model, method)` dispatcher for `execute_kw`.
- Write the tests listed above.

**NOT in scope**:
- Tests for the three deferred writes (later batch).
- Live Odoo.
- Modifying any existing test file.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-tools/tests/odoo/test_fieldservice_toolkit.py` | CREATE | Toolkit behavior tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from unittest.mock import AsyncMock, MagicMock
import pytest
from parrot.interfaces.odoointerface import OdooConfig, OdooError  # verified: packages/ai-parrot/src/parrot/interfaces/odoointerface.py:27 (helpdesk test imports OdooConfig the same way, line 23)
from parrot.human import InteractionStatus  # verified: packages/ai-parrot/src/parrot/human/__init__.py:24-64
from parrot.human.models import InteractionResult  # verified: packages/ai-parrot/src/parrot/human/models.py:786
from parrot_tools.odoo import OdooFieldServiceToolkit, OdooToolkit, OdooHelpdeskToolkit  # TASK-6485 + odoo/__init__.py:22, :29
from parrot_tools.odoo.models import FsmOrder, FsmLocation, FsmStageResult  # TASK-6485
from parrot_tools.odoo.transport.json2 import Json2Transport  # verified: _build_body at odoo/transport/json2.py:108 (staticmethod)
```

### Existing Signatures to Use
```python
# packages/ai-parrot/tests/test_odoo_helpdesk_toolkit.py
def _fake_transport(uid: int = 2241) -> MagicMock:  # line 68 — copy its body (config, uid, name, authenticate, execute_kw, version, close)
#   lines 11-21: parrot.utils stubs — copy ONLY if importing parrot_tools.odoo fails without them

# packages/ai-parrot/src/parrot/human/models.py:786
class InteractionResult(BaseModel):
    interaction_id: str; status: InteractionStatus; consolidated_value: Any = None; timed_out: bool = False

# Tool names: toolkit.get_tools() → tools with .name "odoo_<method>" (test_odoo_toolkit.py:101,
#   helpdesk test :162); requires_confirmation in tool.routing_meta (helpdesk test :169-171)
# packages/ai-parrot/src/parrot/tools/manager.py:995 — prefixed-toolkit name collision raises ToolNameCollisionError
# pytest.ini:3 — asyncio_mode = auto (async tests need no marker)
```

### Does NOT Exist
- ~~`create_return_draft` / `validate_loading_pick` / `validate_returns` on the class in this batch~~ — assert they are **absent** for now; the later batch flips that.
- ~~a reusable FSM fixture module~~ — keep fixtures local (spec §4 Test Data).
- ~~real Redis/HITL journal~~ — the human manager is an `AsyncMock` returning `InteractionResult`.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot-tools/tests/odoo/test_fieldservice_toolkit.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/human/models.py#InteractionResult",
    "sym:packages/ai-parrot-tools/src/parrot_tools/odoo/transport/json2.py#Json2Transport._build_body"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- **Assert on the recorded call tuples.** `transport.execute_kw.await_args_list` is the evidence that a write
  did or did not happen. For every fail-closed case, assert that no `action_complete` call was recorded.
- **Wire samples are sanitized and generic:** fake names, ids and time zones (`America/Los_Angeles`,
  `America/New_York`). No real deployment data (spec §4 Test Data, and ai-parrot is public).
- **Freeze time for the day-bound tests** with `monkeypatch` on the module's `datetime`. Cover one case near
  local midnight, where the UTC date differs from the location's date.
- **Mutation check:** revert one gate condition in `_confirm_rep` (for example, drop `is True`) and confirm a
  test goes red. Restore it with the editor (not `git checkout`) and record the result in the Completion Note.

---

## Implementation Blueprint

### Steps (in order)
1. Write the fixtures block — *why*: every test shares the dispatcher.
2. Write the read-path tests, then the approval and complete tests.
3. Fill the `FILL IN`s; run the validation commands.

### `packages/ai-parrot-tools/tests/odoo/test_fieldservice_toolkit.py` (CREATE) — block 1 of 2
```python
"""FEAT-936 — OdooFieldServiceToolkit behavior with a fake transport and a fake approval manager."""
from __future__ import annotations

from typing import Any, Callable
from unittest.mock import AsyncMock, MagicMock

import pytest

from parrot.human import InteractionStatus
from parrot.human.models import InteractionResult
from parrot.interfaces.odoointerface import OdooConfig, OdooError
from parrot_tools.odoo import OdooFieldServiceToolkit, OdooToolkit
from parrot_tools.odoo.models import FsmLocation, FsmOrder, FsmStageResult
from parrot_tools.odoo.transport.json2 import Json2Transport

Handler = Callable[[list[Any] | None, dict[str, Any] | None], Any]


def _fake_transport(routes: dict[tuple[str, str], Handler] | None = None, uid: int = 2241) -> MagicMock:
    """Transport double; execute_kw dispatches on (model, method) and records every call."""
    transport = MagicMock()
    transport.config = OdooConfig(url="https://odoo.example.com", database="testdb", username="u",
                                  password="p", timeout=10, verify_ssl=False)
    transport.uid = uid
    transport.name = "xmlrpc"
    transport.authenticate = AsyncMock(return_value=uid)
    transport.close = AsyncMock(return_value=None)
    table = routes or {}

    async def _execute_kw(model, method, args=None, kwargs=None):
        handler = table.get((model, method))
        return handler(args, kwargs) if handler else []

    transport.execute_kw = AsyncMock(side_effect=_execute_kw)
    return transport


def _approval(status=InteractionStatus.COMPLETED, value: Any = True, timed_out: bool = False) -> MagicMock:
    manager = MagicMock()
    manager.request_human_input = AsyncMock(
        return_value=InteractionResult(interaction_id="i1", status=status, consolidated_value=value, timed_out=timed_out)
    )
    return manager


def _make_fieldservice_toolkit(transport=None, human_manager=None, approval_targets=None, company_id=None):
    """Toolkit wired to fakes only: no Odoo, Redis, Telegram or LLM."""
    return OdooFieldServiceToolkit(
        url="https://odoo.example.com", database="testdb", username="u", password="p",
        transport=transport or _fake_transport(), human_manager=human_manager,
        approval_targets=approval_targets, company_id=company_id,
    )


def _calls(transport: MagicMock, method: str) -> list[tuple]:
    return [c.args for c in transport.execute_kw.await_args_list if c.args[1] == method]


BATCH1 = {"odoo_get_today_fsos", "odoo_get_loading_summary", "odoo_get_kiosk",
          "odoo_get_return_summary", "odoo_complete_fso"}
DEFERRED = {"odoo_create_return_draft", "odoo_validate_loading_pick", "odoo_validate_returns"}


def test_surface_batch1_and_inherited() -> None:
    names = {t.name for t in _make_fieldservice_toolkit().get_tools()}
    assert BATCH1 <= names and not (DEFERRED & names)
    assert {"odoo_search_records", "odoo_list_models"} <= names
    assert not any(n.startswith("odoo__") for n in names)  # private helpers never exposed


def test_inherited_confirmation_metadata() -> None:
    assert OdooToolkit.confirming_tools <= OdooFieldServiceToolkit.confirming_tools


def test_construction_is_lazy() -> None:
    transport = _fake_transport()
    _make_fieldservice_toolkit(transport=transport)
    transport.authenticate.assert_not_awaited()
    transport.execute_kw.assert_not_awaited()
```
**Why**: the dispatcher lets each test declare only the RPCs it expects. Any other call returns `[]`,
and every call is recorded for the "no write happened" assertions.

### `test_fieldservice_toolkit.py` — block 2 of 2
```python
async def test_catalog_is_local_and_unique() -> None:
    # FILL IN: list_models → fsm.order, fsm.location + base entries; names unique; a check_access_rights handler
    #          raising OdooError yields all-false operations for that model — spec §4 test_fieldservice_catalog_is_local
    raise NotImplementedError


async def test_today_fsos_local_day_company_and_pages(monkeypatch) -> None:
    # FILL IN: freeze now; 201+ fsm.order rows across two pages; one LA order just after local midnight;
    #          assert domain has person_id, window, company_id; only today's (local) rows; order by location name, id
    raise NotImplementedError


async def test_summaries_group_by_product_and_uom() -> None:
    # FILL IN: two pickings, moves with same product in two UoMs + one cancelled move; loading → 2 lines, no cross-UoM sum;
    #          return summary domain is incoming + state not in done/cancel; empty day → []
    raise NotImplementedError


async def test_kiosk_relations_and_missing() -> None:
    # FILL IN: zero coords → None; address joined; planogram name; fields_get without planogram → field not requested;
    #          read returns [] → raises OdooError
    raise NotImplementedError


@pytest.mark.parametrize("manager_kind", ["none", "no_targets", "raises", "rejected", "timeout", "conflict"])
async def test_rep_approval_fails_closed(manager_kind: str) -> None:
    # FILL IN: build each failing approval (raises → RuntimeError side_effect; conflict → value={"conflict": True});
    #          complete_fso returns status "denied" and _calls(transport, "action_complete") == []
    raise NotImplementedError


async def test_complete_fso_paths() -> None:
    # FILL IN: (a) already Completed → "already_complete", no prompt; (b) pending incoming picking → "blocked" +
    #          "returns_pending", no prompt; (c) stage changes after approval → "conflict"; (d) success → "completed",
    #          applied, method_used "action_complete", prompt text contains the order name; (e) unchanged after
    #          action → "error" + "no_state_change"; no 'write' call on fsm.order in any path
    raise NotImplementedError


def test_json2_call_contracts() -> None:
    body = Json2Transport._build_body("search_read", [[("person_id", "=", 3)]], {"fields": ["name"], "limit": 200})
    assert body["domain"] == [("person_id", "=", 3)]
    # FILL IN: also map the read tuple ("read", [[5]], {"fields": [...]}) and the action ("action_complete", [[5]], None)
    #          and assert no OdooRPCError — spec §4 test_fieldservice_json2_call_contracts
    raise NotImplementedError


def test_default_prefix_collision() -> None:
    # FILL IN: register OdooFieldServiceToolkit and OdooToolkit in a real ToolManager; expect ToolNameCollisionError
    #          (parrot/tools/manager.py:995); if the registration API differs, verify it there first — spec §4 integration row
    raise NotImplementedError
```
**Why**: one test per spec §4 row in scope. The deferred-write rows are added by the later batch.

### FILL IN checklist
- [ ] `test_catalog_is_local_and_unique`
- [ ] `test_today_fsos_local_day_company_and_pages` (frozen clock, midnight edge)
- [ ] `test_summaries_group_by_product_and_uom`
- [ ] `test_kiosk_relations_and_missing`
- [ ] `test_rep_approval_fails_closed` (6 cases, no `action_complete` call)
- [ ] `test_complete_fso_paths` (5 paths, never a `write`)
- [ ] `test_json2_call_contracts`
- [ ] `test_default_prefix_collision` — verify the `ToolManager` registration API at `parrot/tools/manager.py` before writing it

---

## Acceptance Criteria

- [ ] All tests pass against TASK-6482/6483/6484/6485.
- [ ] The mutation check on `_confirm_rep` is recorded (a test went red).
- [ ] No real deployment identifiers appear in the fixtures.
- [ ] `ruff check` is clean.

---

## Validation Commands

- `pytest packages/ai-parrot-tools/tests/odoo/test_fieldservice_toolkit.py -q`
- `pytest packages/ai-parrot/tests/test_odoo_helpdesk_toolkit.py -q`

---

## Test Specification

The blueprint blocks above are the test file.

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug odoo-fieldservice-toolkit --feature-id FEAT-936`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — every `Depends-on` task must be `"done"` in `sdd/tasks/index/odoo-fieldservice-toolkit.json`
4. **Verify the Codebase Contract** before writing any code
5. **Update status** → `"in-progress"` (set `started_at`) and commit only that index file
6. **Implement** from the blueprint; complete every `# FILL IN:`
7. **Verify** the acceptance criteria — run the Validation Commands
8. **Commit the code** — only the files this task lists
9. **Close** with `parrot sdd task close TASK-6487 odoo-fieldservice-toolkit verified`
10. **Fill in the Completion Note**, then commit the staged SDD state

---

## Completion Note

*(Agent fills this in when done)*

**Completed by**: sdd-worker (sequential fallback)
**Date**: 2026-12-15
**Notes**: 42 tests in `test_fieldservice_toolkit.py`; fixtures are local, wire samples are generic (fake names, LA / NY
zones). Covers surface and exports, inherited confirmation metadata, `odoo.write` metadata on `complete_fso` only,
lazy construction, generic-config-only (never `ODOO_HELPDESK_*`) plus the inherited empty-database fallback, catalog
(unique, FSM first, denied model -> all-false, base catalog unchanged), day selection with a frozen clock (201 rows over two
pages, LA and NY kiosks either side of local midnight, company scope, no company when unset, RPC error is not an empty
success), summaries (units never summed, product-less moves skipped, outgoing vs incoming-not-done/cancel domains, empty
day reads no stock, explicit-date window), kiosk (zero coords -> None, address, planogram, unrequested absent field,
missing raises), approval fail-closed (8 kinds + 5 non-literal-True values), payload binding, channel, and 8 `complete_fso`
paths, the JSON-2 mapping of the explicit tuples and of EVERY tuple the toolkit emitted, and the default-prefix collision
(`ToolNameCollisionError`). The three deferred writes are asserted absent from the tool surface; the later batch flips that.
Mutation checks (each reverted afterwards, `git status` clean): dropping `is True` -> 6 red; dropping `timed_out is False`
-> initially SURVIVED, so I added the `timed_out_flag` case (COMPLETED + True + timed_out) and it now goes red; disabling
the returns-pending check -> 1 red; comparing against UTC instead of the local date -> 1 red.
Validation: all 8 operands of the spec Validation Contract, 190 passed together; ruff clean.
Not covered here by design: `test_fieldservice_tool_dispatch` (nested-input serialization through a ToolkitTool with a
configured permission resolver) belongs with the write batch.

**Deviations from spec**: none
