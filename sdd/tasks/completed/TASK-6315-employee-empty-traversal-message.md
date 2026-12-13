# TASK-6315: Fixed, non-disclosing `message` on empty EmployeeToolkit traversal results

**Feature**: FEAT-1006 — EmployeeToolkit traversal visibility — one lookup per call, explicit empty results
**Spec**: `sdd/specs/tools-employee-toolkit-tech-debt.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6314
**Assigned-to**: unassigned
**Discovered-from**: `issue:7d8f4b7a2216` (ledger, severity minor)

---

## Context

Spec §3 Module 2, Goal G4, AC5–AC6. A `SELF`-scope employee asking for their own managers, or a `SUBORDINATES`
manager asking for their own colleagues, gets `managers: []`, `count: 0`, `status: "ok"`. The LLM reads that as "this
employee has no managers" (issue:7d8f4b7a2216). The fix adds a fixed `message` to every empty traversal list. The
message depends only on the list key, never on whether the scope hid rows, so it discloses nothing (spec
`## Decisions` → `employee-empty-result-non-disclosing`). The three tool docstrings also say the lists are
scope-filtered.

---

## Scope

**Ladder**: R7 · reuses the three existing success dicts (`employee_toolkit.py:400-406`, `438-444`, `486-492`) ·
est. 25 LOC

- Add the private helper `EmployeeToolkit._traversal_result(employee_id, key, visible, truncated) -> dict[str, Any]`
  (spec §3 Module 2 skeleton). It returns `{"status": "ok", "employee_id": employee_id, key: visible,
  "count": len(visible), "truncated": truncated}`, plus `"message": f"No {key} visible within your access scope."`
  when `visible` is empty.
- Replace the three literal success dicts in `get_managers`, `get_colleagues` and `get_reports` with
  `return self._traversal_result(record.employee_id, "<key>", visible, truncated)`.
- In each of the three tools' `Returns:` docstring section, add the sentence: "Only employees visible under the
  caller's access scope are listed; an empty list carries ``message`` and does not mean the employee has none."
  The docstring is the LLM-facing tool description, which is what fixes the misreading.
- Tests in `packages/ai-parrot/tests/tools/test_employee_toolkit.py`:
  - update the exact-dict expectation in `test_traversal_filters_out_of_scope_rows` (the `self_mgrs == {...}` block)
    to include `"message": "No managers visible within your access scope."`;
  - add `test_empty_traversal_carries_fixed_message` (spec §4 M2 row).

**NOT in scope**: the visibility predicate (TASK-6314, already merged before this task); any new `status` value, a
hidden-row count or a `filtered` flag (spec §1 Non-Goals: disclosure); `get_info` and `get_relationship` payloads;
the wiki (TASK-6316).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/tools/employee_toolkit.py` | MODIFY | new `_traversal_result`; three call sites; three docstrings |
| `packages/ai-parrot/tests/tools/test_employee_toolkit.py` | MODIFY | update one exact-dict assertion; add one test |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from typing import Any, ClassVar   # verified: employee_toolkit.py:6 (Any already imported)
# tests: AccessScope, EmployeeToolkit (test_employee_toolkit.py:18), bind_tool_caller (:9-15) — already imported
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/tools/employee_toolkit.py
class EmployeeToolkit(AbstractToolkit):  # line 40
    async def _filter_and_cap(self, caller, scope, records) -> tuple[list[dict[str, Any]], bool]:  # line 309 (TASK-6314 adds a method above it; re-locate by grep)
    async def get_managers(self, employee: str, levels: int | None = 1) -> dict:   # line 363; success dict at 400-406, key "managers"
    async def get_colleagues(self, employee: str) -> dict:                         # line 408; success dict at 438-444, key "colleagues"
    async def get_reports(self, employee: str, depth: int | None = 1) -> dict:     # line 446; success dict at 486-492, key "reports"
    async def get_relationship(self, employee: str, other_employee: str) -> dict:  # line 494 — NOT changed
# Line numbers are as of 57499d5058; TASK-6314 inserts ~45 lines above line 309, so re-locate every anchor with grep.
```

The current success dict (identical shape in all three tools; `get_managers` shown):
```python
        return {
            "status": "ok",
            "employee_id": record.employee_id,
            "managers": visible,
            "count": len(visible),
            "truncated": truncated,
        }
```

### Does NOT Exist
- ~~`EmployeeToolkit._EMPTY_MESSAGE`~~ / any message constant — not present; the text lives in `_traversal_result`.
- ~~a `message` key on traversal success payloads~~ — absent today; this task adds it only for empty lists.
- ~~`status: "empty"`~~ / ~~`status: "filtered"`~~ — not a status value and must not become one.
- ~~`hidden_count`~~ / ~~`filtered`~~ payload keys — rejected (disclosure).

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
    "sym:packages/ai-parrot/src/parrot/tools/employee_toolkit.py#EmployeeToolkit.get_managers",
    "sym:packages/ai-parrot/src/parrot/tools/employee_toolkit.py#EmployeeToolkit.get_colleagues",
    "sym:packages/ai-parrot/src/parrot/tools/employee_toolkit.py#EmployeeToolkit.get_reports"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- The message text is exactly `f"No {key} visible within your access scope."`. It is present only when the list is
  empty and never depends on backend row counts or the scope (AC5).
- `status` stays `"ok"` for an empty list; key order of the existing fields is unchanged.
- `_traversal_result` is synchronous (no I/O) and private (the `_` prefix keeps it out of `_generate_tools()`).
- Tool docstrings are LLM-facing descriptions; keep the added sentence short and literal.

### References in Codebase
- `_forbidden()` (`employee_toolkit.py:77-79`) — an existing small payload-building helper to mirror in style.

---

## Implementation Blueprint

### Steps (in order)
1. Re-locate the anchors with `grep -n` — *why*: TASK-6314 shifted every line below `_filter_and_cap`.
2. Add `_traversal_result` directly below `_filter_and_cap` — *why*: it formats what `_filter_and_cap` returns.
3. Replace the three success dicts and extend the three docstrings — *why*: AC5, AC6.
4. Update the exact-dict test and add the new test — *why*: AC5.
5. Run the Validation Commands and `ruff check` on both files.

### `packages/ai-parrot/src/parrot/tools/employee_toolkit.py` (MODIFY) — helper
```python
# occurrences: 1 (verified: grep -c '    async def get_info(' employee_toolkit.py) — insert ABOVE it, i.e. right after _filter_and_cap
    def _traversal_result(
        self,
        employee_id: str,
        key: str,
        visible: list[dict[str, Any]],
        truncated: bool,
    ) -> dict[str, Any]:
        """Build the success payload of a traversal tool.

        Args:
            employee_id: The authorized target's ``employee_id``.
            key: The list key: ``"managers"``, ``"colleagues"`` or ``"reports"``.
            visible: Rows already filtered and capped by :meth:`_filter_and_cap`.
            truncated: The cap flag from :meth:`_filter_and_cap`.

        Returns:
            ``{"status": "ok", "employee_id", key: visible, "count": len(visible), "truncated"}``; when
            ``visible`` is empty, also ``"message": f"No {key} visible within your access scope."``. The
            message never depends on how many rows the backend returned.
        """
        result: dict[str, Any] = {
            "status": "ok",
            "employee_id": employee_id,
            key: visible,
            "count": len(visible),
            "truncated": truncated,
        }
        if not visible:
            result["message"] = f"No {key} visible within your access scope."
        return result
```

### `packages/ai-parrot/src/parrot/tools/employee_toolkit.py` (MODIFY) — three call sites
```python
# occurrences: 1 each (verified: grep -c '        visible, truncated = await self._filter_and_cap(caller, scope, superiors)' ;
#   ... colleagues) ; ... reports)) — the `return {` block (7 lines) right BELOW each anchor is replaced:
        visible, truncated = await self._filter_and_cap(caller, scope, superiors)
        return self._traversal_result(record.employee_id, "managers", visible, truncated)
# same for colleagues → "colleagues", reports → "reports"
# FILL IN: in each of get_managers / get_colleagues / get_reports, append to the `Returns:` section:
#   "Only employees visible under the caller's access scope are listed; an empty list carries ``message`` and does
#    not mean the employee has none." — bounded by AC6, keep Google style and 120 columns
```

### `packages/ai-parrot/tests/tools/test_employee_toolkit.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '    assert self_mgrs == {' test_employee_toolkit.py) — inside test_traversal_filters_out_of_scope_rows
# ADD one key to that expected dict:
        "message": "No managers visible within your access scope.",

# occurrences: 1 (verified: grep -c 'async def test_list_truncation_and_no_out_of_scope_truncation_leak() -> None:' test_employee_toolkit.py)
# BEFORE — insert ABOVE that test's @pytest.mark.asyncio decorator:
@pytest.mark.asyncio
async def test_empty_traversal_carries_fixed_message() -> None:
    """Empty traversal lists carry a fixed message that does not depend on hidden rows (AC5)."""
    # FILL IN: (1) hidden rows: u-self (SELF) get_managers("E_PEER_ENG", levels=3) → managers == [] and message ==
    #   "No managers visible within your access scope."; (2) genuinely none: an ALL-scope caller (scope_groups
    #   {"admin": AccessScope.ALL}) get_managers("E_CEO") → managers == [] and the SAME message string; (3) colleagues
    #   and reports variants ("No colleagues …", "No reports …"); (4) a non-empty list (u-mgr get_colleagues("E_SUB1"))
    #   has no "message" key; status == "ok" in every case — bounded by AC5
```

### FILL IN checklist
- [ ] three docstrings extended; AC6
- [ ] `test_empty_traversal_carries_fixed_message` written (hidden vs genuinely-empty give the same message); AC5
- [ ] exact-dict expectation updated, not weakened; AC5

---

## Acceptance Criteria

- [ ] Spec AC5: an empty traversal list carries `message == f"No {key} visible within your access scope."`, a
      non-empty list has no `message`, `status` stays `"ok"`, and the message is identical whether the backend
      returned no rows or the scope hid all of them.
- [ ] Spec AC6 (code part): the `Returns:` docstrings of `get_managers`, `get_colleagues` and `get_reports` carry the
      scope-filtering sentence.
- [ ] All tests in `test_employee_toolkit.py` pass; `ruff check` is clean on both files.

## Validation Commands

- `pytest packages/ai-parrot/tests/tools/test_employee_toolkit.py -q`
- `pytest packages/ai-parrot/tests/integration/test_pbac_guardrails_e2e.py -q`

---

## Test Specification

`test_empty_traversal_carries_fixed_message` (new) plus the updated exact-dict assertion in
`test_traversal_filters_out_of_scope_rows`. The key check is case (1) versus case (2): the same message whether rows
were hidden or none existed.

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug tools-employee-toolkit-tech-debt --feature-id FEAT-1006`).
2. TASK-6314 must be `done`; it shares both files, so start from its merged state.
3. Set this task `in-progress` in `sdd/tasks/index/tools-employee-toolkit-tech-debt.json` and commit only the index.
4. Implement from the blueprint; complete every `FILL IN`.
5. Run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src`; commit only the two listed files.
6. Close with the close script and fill the Completion Note.

---

## Completion Note


- Task: TASK-6315
- Feature: tools-employee-toolkit-tech-debt
- Implementation SHA: 2faf7c09090c4652d7858b096beb9d579ea31a9f
- Closed at (UTC): 2026-12-10T00:13:57+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 · Duration: 158.1s · Tokens: 700559 in / 5442 out |
