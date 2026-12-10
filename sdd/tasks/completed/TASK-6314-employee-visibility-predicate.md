# TASK-6314: Resolve traversal visibility once per call in `EmployeeToolkit._filter_and_cap`

**Feature**: FEAT-1006 — EmployeeToolkit traversal visibility — one lookup per call, explicit empty results
**Spec**: `sdd/specs/tools-employee-toolkit-tech-debt.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:fab34ad39aeb` (ledger, severity major)

---

## Context

Spec §3 Module 1, Goals G1–G3, AC1–AC4. `_filter_and_cap` (`employee_toolkit.py:309-337`) awaits `_authorize` for
every traversal row. Under `SUBORDINATES` that is one recursive `reports_to` query per row; under `DEPARTMENT`, one
`same_department` call (up to two `get_employee` queries) per row. `get_reports(depth=None)` on a large org issues
hundreds of sequential SQL round-trips (issue:fab34ad39aeb). The fix builds one visibility predicate per call, with at
most one hierarchy call, and keeps the output identical (spec §2 truth table and equivalence argument).

---

## Scope

**Ladder**: R7 · reuses `EmployeeHierarchyService.get_subordinates` (`hierarchy.py:359`), `get_employee`
(`hierarchy.py:214`) and the existing `_filter_and_cap` loop (`employee_toolkit.py:309`) · est. 45 LOC

- Add the private coroutine `EmployeeToolkit._visibility_predicate(caller, scope)` (spec §3 Module 1 skeleton). It
  returns a synchronous `Callable[[EmployeeRecord], bool]` that implements the spec §2 truth table:
  1. row `employee_id` blank (not a `str`, or `.strip()` empty) → not visible;
  2. scope `ALL` → visible, no hierarchy call;
  3. caller `employee_id` blank → not visible;
  4. row is the caller → visible;
  5. scope `SELF` → not visible, no hierarchy call;
  6. scope `SUBORDINATES` → `await self._resolver.hierarchy.get_subordinates(caller_id, depth=None)` ONCE; visible
     iff the row id is in the frozenset of returned `employee_id`s;
  7. scope `DEPARTMENT` → `await self._resolver.hierarchy.get_employee(caller_id)` ONCE; take its `department` when
     the record is not `None` and the department is a non-blank string; visible iff that department exists, the
     row's `department` is a non-blank string, and the two are equal (`==`, no stripping, like `same_department`);
  8. anything else → not visible.
- Fail closed (G3): wrap the single hierarchy call in `try/except Exception`. On error, log a warning in the existing
  shape (`"EmployeeToolkit: <op> failed for caller=%s: %s"`) and return a predicate that admits only the caller's own
  row (rule 4).
- In `_filter_and_cap`: when `records` is empty return `([], False)` before building the predicate (AC4). Otherwise
  build the predicate once and replace `if not await self._authorize(caller, scope, record.employee_id):` with
  `if not visible_row(record):`. Keep the loop, the cap and the `truncated` logic exactly as they are.
- Add `Callable` to the existing `from collections.abc import Mapping` import line.
- Update `_filter_and_cap`'s docstring as in the spec skeleton.
- Tests in `packages/ai-parrot/tests/tools/test_employee_toolkit.py` (spec §4 rows for M1):
  `test_visibility_predicate_matches_authorize`, `test_filter_and_cap_makes_bounded_hierarchy_calls`,
  `test_filter_and_cap_empty_records_makes_no_call`, `test_visibility_backend_error_fails_closed`.

**NOT in scope**: `_authorize` itself (it stays the single-target check for `_load_authorized_target` and
`get_relationship`); `_caller_scope`; `hierarchy.py`; the `message` key and the tool docstrings (TASK-6315); the wiki
(TASK-6316). Do not add an ids-only hierarchy query or any cross-call cache (spec §1 Deferred).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/tools/employee_toolkit.py` | MODIFY | `Callable` import; new `_visibility_predicate`; `_filter_and_cap` uses it |
| `packages/ai-parrot/tests/tools/test_employee_toolkit.py` | MODIFY | four new tests (equivalence, bounded calls, empty records, fail closed) |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from collections.abc import Mapping                      # verified: employee_toolkit.py:3 — becomes "Callable, Mapping"
from typing import Any, ClassVar                         # verified: employee_toolkit.py:6
from parrot.auth.hierarchy import EmployeeRecord         # verified: employee_toolkit.py:8
from parrot.auth.session_profile import SessionProfile   # verified: employee_toolkit.py:10-16 (multi-line import)
# tests (already imported, verified):
from parrot.auth.hierarchy import EmployeeHierarchyService, EmployeeRecord  # test_employee_toolkit.py:7
from parrot.tools.employee_toolkit import AccessScope, EmployeeToolkit      # test_employee_toolkit.py:18
from parrot.auth.session_profile import bind_tool_caller                    # imported at test_employee_toolkit.py:9-15
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/tools/employee_toolkit.py
class AccessScope(str, Enum):  # line 21: ALL, DEPARTMENT, SUBORDINATES, SELF
class EmployeeToolkit(AbstractToolkit):  # line 40
    MAX_RESULTS: ClassVar[int] = 200  # line 44
    async def _resolve_caller(self) -> tuple[SessionProfile | None, PermissionContext | None, dict[str, str] | None]:  # line 101
    async def _caller_scope(self, caller: SessionProfile, permission_context: PermissionContext | None) -> AccessScope:  # line 139
    async def _authorize(self, caller: SessionProfile, scope: AccessScope, target_id: str) -> bool:  # line 184 — the oracle; do not change
    async def _filter_and_cap(self, caller: SessionProfile, scope: AccessScope,
                              records: list[EmployeeRecord]) -> tuple[list[dict[str, Any]], bool]:  # line 309
    # caller id: caller.profile.employee_id                        (line 207)
    # hierarchy: self._resolver.hierarchy.<method>(...)            (lines 172, 219, 299)
    # warning shape: self.logger.warning("EmployeeToolkit: reports_to check failed for target=%s caller=%s: %s", ...)  (lines 221-226)

# packages/ai-parrot/src/parrot/auth/hierarchy.py
class EmployeeRecord(BaseModel):  # line 16 — frozen; employee_id: str; department: str | None; level: int
    async def get_employee(self, employee_id: str) -> EmployeeRecord | None:  # line 214
    async def get_subordinates(self, employee_id: str, depth: int | None = None) -> list[EmployeeRecord]:  # line 359

# packages/ai-parrot/tests/tools/test_employee_toolkit.py
def _profile(...)                                    # line 42
def _org_records() -> dict[str, EmployeeRecord]:     # line 58 — CEO(EXEC) → DIR(ENG) → MGR(ENG) → SUB1(ENG) → SUB2(ENG);
                                                     #   MGR → CROSS_SUB(OPS); DIR → PEER_ENG(ENG); CEO → OTHER_FIN(FIN)
def _make_fake_hierarchy(records=None) -> AsyncMock: # line 119 — AsyncMock(spec=EmployeeHierarchyService), methods at 206-214
def _make_toolkit(*, profiles_by_uid=None, profiles_by_email=None, hierarchy=None,
                  scope_groups=None) -> tuple[EmployeeToolkit, AsyncMock, AsyncMock]:  # line 218
async def test_traversal_filters_out_of_scope_rows() -> None:  # line 526 — callers u-self/u-mgr/u-hr, scope_groups example
```

### Does NOT Exist
- ~~`EmployeeHierarchyService.get_subordinate_ids()`~~, ~~`batch_reports_to()`~~, ~~`same_department_many()`~~ — no
  batched hierarchy query exists; do not add one.
- ~~`EmployeeToolkit._visible_ids`~~ — not a name in this design; the method is `_visibility_predicate`.
- ~~`EmployeeToolkit._traversal_result`~~ — belongs to TASK-6315, not this task.
- ~~`AccessScope.NONE`~~ — not a member.
- ~~`pytest.mark.asyncio` auto mode~~ — tests in this file carry `@pytest.mark.asyncio` explicitly (e.g. line 237).

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/tools/employee_toolkit.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/tools/test_employee_toolkit.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/tools/employee_toolkit.py#EmployeeToolkit._filter_and_cap",
    "sym:packages/ai-parrot/src/parrot/tools/employee_toolkit.py#EmployeeToolkit._authorize",
    "sym:packages/ai-parrot/src/parrot/auth/hierarchy.py#EmployeeHierarchyService.get_subordinates",
    "sym:packages/ai-parrot/src/parrot/auth/hierarchy.py#EmployeeHierarchyService.get_employee"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Equivalence is the contract (AC2). The predicate must give the same answer as `_authorize` for every traversal row.
  The spec §2 argument relies on the target having been authorized before `_filter_and_cap` runs. Do not call
  `_filter_and_cap` from anywhere new.
- Exactly one hierarchy call per non-empty `_filter_and_cap` call under `SUBORDINATES` / `DEPARTMENT`; none under
  `ALL` / `SELF` (AC1). Never await `_authorize`, `reports_to` or `same_department` inside the loop.
- Never let a hierarchy exception escape: catch `Exception`, warn, fail closed (AC3).
- `self.logger` only, never `print`. Google-style docstrings, strict type hints, 120 columns.

### References in Codebase
- `_authorize` (`employee_toolkit.py:184-241`) — the truth table to mirror, including its order of checks.
- `same_department` (`hierarchy.py:507-530`) — blank-department and equality semantics for rule 7.

---

## Implementation Blueprint

### Steps (in order)
1. Re-run `grep -c` for the anchors below — *why*: anchors were verified at `57499d5058`; stop on drift.
2. Add `Callable` to the `collections.abc` import — *why*: the predicate's return annotation.
3. Add `_visibility_predicate` directly above `_filter_and_cap` — *why*: keeps the visibility logic next to its only
   caller and next to `_authorize`, which it mirrors.
4. Change the `_filter_and_cap` loop and docstring — *why*: G1, AC1, AC4.
5. Write the four tests — *why*: AC1–AC4; the equivalence test is what proves G2.
6. Run the Validation Commands and `ruff check` on both files.

### `packages/ai-parrot/src/parrot/tools/employee_toolkit.py` (MODIFY) — import
```python
# occurrences: 1 (verified: grep -c 'from collections.abc import Mapping' employee_toolkit.py) — line 3
# REPLACE:
from collections.abc import Callable, Mapping
```

### `packages/ai-parrot/src/parrot/tools/employee_toolkit.py` (MODIFY) — new method
```python
# occurrences: 1 (verified: grep -c '    async def _filter_and_cap(' employee_toolkit.py) — line 309
# BEFORE — insert ABOVE `    async def _filter_and_cap(`:
    async def _visibility_predicate(
        self,
        caller: SessionProfile,
        scope: AccessScope,
    ) -> Callable[[EmployeeRecord], bool]:
        """Build, with at most one hierarchy call, the traversal-row predicate equivalent to ``_authorize``.

        ``ALL`` and ``SELF`` make no call. ``SUBORDINATES`` calls ``get_subordinates(caller_id, depth=None)``
        once and admits the caller plus those ids. ``DEPARTMENT`` calls ``get_employee(caller_id)`` once and
        admits the caller plus rows whose non-blank ``department`` equals the caller's non-blank department.
        A blank row id is never admitted; a blank caller id admits nothing unless the scope is ``ALL``.

        Only valid for rows of a traversal whose target was authorized first (see ``_filter_and_cap``).

        Args:
            caller: Authenticated caller's ``SessionProfile``.
            scope: Caller's resolved :class:`AccessScope`.

        Returns:
            A synchronous predicate over traversal rows. When the hierarchy call raises, a warning is logged
            and the predicate admits only the caller's own row (fail closed).
        """
        caller_id = caller.profile.employee_id
        caller_ok = isinstance(caller_id, str) and bool(caller_id.strip())

        def _row_id(record: EmployeeRecord) -> str | None:
            rid = record.employee_id
            return rid if isinstance(rid, str) and rid.strip() else None

        if scope == AccessScope.ALL:
            return lambda record: _row_id(record) is not None
        if not caller_ok:
            return lambda record: False

        def _self_only(record: EmployeeRecord) -> bool:
            return _row_id(record) == caller_id

        if scope == AccessScope.SUBORDINATES:
            # FILL IN: try: rows = await self._resolver.hierarchy.get_subordinates(caller_id, depth=None)
            #          except Exception as exc: self.logger.warning("EmployeeToolkit: get_subordinates failed for
            #          caller=%s: %s", caller_id, exc); return _self_only
            #          build ids = frozenset of non-blank row ids; return a predicate: _self_only(r) or _row_id(r) in ids
            #          — bounded by spec §2 rule 6, AC1, AC3
            ...
        if scope == AccessScope.DEPARTMENT:
            # FILL IN: one get_employee(caller_id) call in try/except (same warning shape, op "get_employee");
            #          caller department = record.department if record is not None and it is a non-blank str;
            #          return a predicate: _self_only(r) or (dept and r.department is a non-blank str and
            #          r.department == dept) — bounded by spec §2 rule 7, same_department semantics (hierarchy.py:507-530)
            ...
        return _self_only  # SELF and any other scope: only the caller (rules 4, 5, 8)
```

**Why this shape**: the order of checks copies `_authorize` (`ALL` before the caller-id check, self before the
scope branches), which is what makes the equivalence test pass. The predicate is synchronous and closes over plain
data, so the loop does no I/O.

### `packages/ai-parrot/src/parrot/tools/employee_toolkit.py` (MODIFY) — `_filter_and_cap`
```python
# occurrences: 1 (verified: grep -c '            if not await self._authorize(caller, scope, record.employee_id):' employee_toolkit.py) — line 331
# In the body (lines 328-337), REPLACE the block from `visible: list[dict[str, Any]] = []` to `return visible, truncated` with:
        if not records:
            return [], False
        visible_row = await self._visibility_predicate(caller, scope)
        visible: list[dict[str, Any]] = []
        truncated = False
        for record in records:
            if not visible_row(record):
                continue
            if len(visible) >= self.MAX_RESULTS:
                truncated = True
                break
            visible.append(record.model_dump(mode="json"))
        return visible, truncated
# FILL IN: update the docstring's first paragraph to the spec §3 Module 1 skeleton text (visibility resolved once per
#          call; no hierarchy call when ``records`` is empty) — bounded by AC6 style, keep Args/Returns
```

### `packages/ai-parrot/tests/tools/test_employee_toolkit.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'async def test_list_truncation_and_no_out_of_scope_truncation_leak() -> None:' test_employee_toolkit.py) — line 593
# BEFORE — insert the four tests ABOVE the `@pytest.mark.asyncio` decorator of that test (line 592), each with @pytest.mark.asyncio:

@pytest.mark.asyncio
async def test_visibility_predicate_matches_authorize() -> None:
    """The per-call predicate admits exactly the rows the per-row _authorize oracle admits (AC2)."""
    # FILL IN: build toolkit + profiles like test_traversal_filters_out_of_scope_rows (u-self, u-mgr, u-hr with
    #   scope_groups {"hr": DEPARTMENT, "restricted": SELF}, plus an "admin" caller for ALL); for each caller, resolve
    #   scope via toolkit._caller_scope(caller_profile, pctx) or pass AccessScope explicitly; for each traversal source
    #   (hierarchy.get_superiors(eid, levels=None), get_colleagues(eid), get_subordinates(eid, depth=None)) over EVERY
    #   employee id in _org_records(), compare `await toolkit._filter_and_cap(caller, scope, rows)` with an oracle that
    #   keeps rows where `await toolkit._authorize(caller, scope, r.employee_id)` is True, model_dump(mode="json"),
    #   same order, same truncated — bounded by AC2

@pytest.mark.asyncio
async def test_filter_and_cap_makes_bounded_hierarchy_calls() -> None:
    """SUBORDINATES and DEPARTMENT traversals make one visibility lookup, never one per row (AC1)."""
    # FILL IN: local records dict: _org_records() plus >= 30 extra ENG rows reporting to E_MGR. For each caller
    #   (u-mgr → SUBORDINATES, u-hr → DEPARTMENT): bind_tool_caller(_pctx(uid)); caller, pctx, _ = await
    #   toolkit._resolve_caller(); scope = await toolkit._caller_scope(caller, pctx); rows = await
    #   hierarchy.get_subordinates("E_MGR", depth=None); hierarchy.reset_mock() (keeps side_effect); then
    #   await toolkit._filter_and_cap(caller, scope, rows) and assert EXACT counts: SUBORDINATES →
    #   get_subordinates.await_count == 1 and reports_to.await_count == 0; DEPARTMENT → get_employee.await_count == 1
    #   and same_department.await_count == 0. Also assert the visible ids equal the expected set — bounded by AC1

@pytest.mark.asyncio
async def test_filter_and_cap_empty_records_makes_no_call() -> None:
    """Empty records return ([], False) without touching the hierarchy (AC4)."""
    # FILL IN: for SUBORDINATES and DEPARTMENT, `await toolkit._filter_and_cap(caller, scope, [])` == ([], False);
    #   assert get_subordinates / get_employee / reports_to / same_department await_count == 0 — bounded by AC4

@pytest.mark.asyncio
async def test_visibility_backend_error_fails_closed(caplog: pytest.LogCaptureFixture) -> None:
    """A failing visibility lookup admits only the caller's own row and logs a warning (AC3)."""
    # FILL IN: SUBORDINATES: hierarchy.get_subordinates.side_effect = RuntimeError("pg down"); as u-mgr,
    #   get_managers("E_SUB2", levels=None) -> status "ok", managers ids == ["E_MGR"]; a WARNING record mentions
    #   get_subordinates. DEPARTMENT: make get_employee raise only on the visibility call (e.g. a side_effect that
    #   raises when called a second time) and assert only the caller's row survives — bounded by AC3
```

### FILL IN checklist
- [ ] `_visibility_predicate`: SUBORDINATES branch with one call + fail closed; AC1, AC3
- [ ] `_visibility_predicate`: DEPARTMENT branch with one call + fail closed; AC1, AC3
- [ ] `_filter_and_cap` docstring updated; AC4
- [ ] four tests written and passing; AC1–AC4

---

## Acceptance Criteria

- [ ] Spec AC1: `_filter_and_cap` never awaits `_authorize`, `reports_to` or `same_department` per row; one
      `get_subordinates(caller_id, depth=None)` call under `SUBORDINATES`, one `get_employee(caller_id)` under
      `DEPARTMENT`, none under `ALL` / `SELF`.
- [ ] Spec AC2: `test_visibility_predicate_matches_authorize` passes for every scope, caller and traversal.
- [ ] Spec AC3: a hierarchy error admits only the caller's own row and logs a warning; nothing raises out of a tool.
- [ ] Spec AC4: empty `records` makes no hierarchy call.
- [ ] Every pre-existing test in `test_employee_toolkit.py` still passes unchanged.
- [ ] `ruff check` is clean on both files.

## Validation Commands

- `pytest packages/ai-parrot/tests/tools/test_employee_toolkit.py -q`
- `pytest packages/ai-parrot/tests/integration/test_pbac_guardrails_e2e.py -q`

---

## Test Specification

See the four tests in the blueprint (spec §4 Unit Tests rows for M1). The equivalence test is the core: it must
iterate every employee of `_org_records()` as a traversal root, not a hand-picked subset.

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug tools-employee-toolkit-tech-debt --feature-id FEAT-1006`).
2. Read the spec; verify the Codebase Contract anchors (`grep -c`) before editing.
3. Set this task `in-progress` in `sdd/tasks/index/tools-employee-toolkit-tech-debt.json` and commit only the index.
4. Implement from the blueprint; complete every `FILL IN`.
5. Run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src`; commit only the two listed files.
6. Close with the close script and fill the Completion Note.

---

## Completion Note


- Task: TASK-6314
- Feature: tools-employee-toolkit-tech-debt
- Implementation SHA: f685fdd671839adc908f15fab8f016c6fc34ab38
- Closed at (UTC): 2026-12-10T00:09:01+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 · Duration: 135.3s · Tokens: 569414 in / 6118 out |
