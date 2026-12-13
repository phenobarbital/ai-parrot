---
type: feature
base_branch: dev
projects: [ai-parrot]
tags: [auth, hierarchy, toolkits, performance]
docs:
  policy: required
  pages: [wiki/tools/user-employee-toolkits.md]
  api_modules: [parrot.tools.employee_toolkit]
---

# Feature Specification: EmployeeToolkit traversal visibility — one lookup per call, explicit empty results

**Feature ID**: FEAT-1006
**Date**: 2026-12-10
**Author**: Jesus Lara (via `/sdd-fix --top 3`, group `fixgroup:f9d1715577be`)
**Status**: approved
**Target version**: 2.3.x (next release after 2.3.0)

---

## 1. Motivation & Business Requirements

### Problem Statement

FEAT-999 (`sdd/specs/session-userdata-layer.spec.md`, closed 2026-12-09) added `EmployeeToolkit`, whose traversal
tools (`employee_get_managers`, `employee_get_colleagues`, `employee_get_reports`) filter every backend row through the
caller's access scope before the 200-row cap. Its review left two ledger issues on
`packages/ai-parrot/src/parrot/tools/employee_toolkit.py`:

- **issue:fab34ad39aeb (major): N+1 authorization queries.** `_filter_and_cap` (`employee_toolkit.py:309-337`) calls
  `_authorize` once per returned row. Under `SUBORDINATES` that is one recursive `reports_to` query per row
  (`hierarchy.py:495`, a `WITH RECURSIVE` walk up to `MAX_DEPTH = 50`); under `DEPARTMENT` it is one `same_department`
  call, which runs up to two `get_employee` queries per row (`hierarchy.py:507-530`). `get_reports(depth=None)` on a
  large organisation issues hundreds of sequential SQL round-trips. `MAX_RESULTS` bounds the output, not the queries,
  because filtering runs before the cap, so this is latency, not correctness.
- **issue:7d8f4b7a2216 (minor): misleading empty success.** A `SELF`-scope employee asking for their own managers, or
  a `SUBORDINATES` manager asking for their own colleagues or managers, gets `managers: []`, `count: 0`,
  `status: "ok"` (`employee_toolkit.py:399-406`, `437-444`). It is not a leak and it matches the FEAT-999 contract, but
  the LLM reads it as "this employee has no managers".

### Goals

- **G1**: `_filter_and_cap` makes a bounded number of hierarchy calls per tool call, independent of how many rows the
  traversal returned: none under `ALL` and `SELF`, one `get_employee(caller)` under `DEPARTMENT`, one
  `get_subordinates(caller, depth=None)` under `SUBORDINATES`. It never calls `reports_to` or `same_department` per row.
- **G2**: For every scope and every traversal, the visible rows, their order and the `truncated` flag are exactly what
  the per-row `_authorize` check yields today.
- **G3**: Fail closed. A hierarchy error while building the visibility set leaves only the caller's own row visible and
  logs a warning, which is what the per-row check does today when every row's query fails.
- **G4**: An empty traversal result carries a fixed `message`. The message is identical whether the backend returned no
  rows or the scope hid every row. The three tool docstrings say that lists contain only employees visible to the
  caller.

### Non-Goals (explicitly out of scope)

- No change to `_authorize` (the single-target check used by `_load_authorized_target` and `get_relationship`),
  `_caller_scope`, the scope semantics, `AccessScope`, `EmployeeHierarchyService` or `UserToolkit`.
- No count of hidden rows, no `filtered` flag and no distinct `status` when filtering removed rows. The issue proposed
  a "distinct status/message when filtering removed rows". That variant is rejected: it would tell the caller that
  out-of-scope employees exist, which `_filter_and_cap`'s own docstring forbids ("out-of-scope employees are never
  exposed directly or indirectly via the `truncated` flag").
- `status` stays `"ok"` for an empty list; no new status value is introduced.
- Deferred: an ids-only hierarchy query (e.g. a `get_subordinate_ids` method), until the full-row
  `get_subordinates(caller)` payload of a large `SUBORDINATES` subtree shows up in profiling.
- Deferred: caching visibility across tool calls in one agent turn, until a turn is observed issuing many traversal
  calls for the same caller.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:c643bba6fb7aed323876e5dac3bb41bb0b418e5dba88a43e41a328ca15e3af2f evaluation_digest=sha256:b39d71d82e759d90af0af7d99d028ad14e1e7af253a8523ae28b062fd009dfd4 rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

**Per-call visibility predicate (issue:fab34ad39aeb).** `_filter_and_cap` keeps its signature and its loop: it walks
`records` in order, skips invisible rows, and stops at `MAX_RESULTS` with `truncated=True` when one more visible row
exists. The only change is where visibility comes from. A new private coroutine `_visibility_predicate(caller, scope)`
runs at most one hierarchy call and returns a synchronous predicate `Callable[[EmployeeRecord], bool]`. The loop
calls that predicate instead of awaiting `_authorize` per row. When `records` is empty, `_filter_and_cap` builds no
predicate and makes no hierarchy call.

The predicate reproduces `_authorize` (`employee_toolkit.py:184-241`) for traversal rows:

| Condition, checked in order | Visible? |
|---|---|
| row `employee_id` blank | no |
| scope `ALL` | yes |
| caller `employee_id` blank | no |
| row is the caller | yes |
| scope `SELF` | no |
| scope `SUBORDINATES` | row id ∈ ids of `get_subordinates(caller_id, depth=None)` |
| scope `DEPARTMENT` | caller record from `get_employee(caller_id)` has a non-blank `department`, the row's `department` is non-blank, and they are equal |
| anything else | no |

Why this is equivalent (G2):

- Every traversal row is an `Active` row of the same table: `get_superiors` (`hierarchy.py:281-282`),
  `get_direct_reports` (`hierarchy.py:351`), `get_subordinates` (`hierarchy.py:392`, `411`) and `get_colleagues`
  (`hierarchy.py:460`, `462`) all filter `status = 'Active'`.
- `reports_to(row, caller)` is true exactly when `caller` is an active ancestor of `row` within `MAX_DEPTH`
  (`_ancestry_level`, `hierarchy.py:155-212`). `get_subordinates(caller, None)` returns the active descendants of
  `caller` within `MAX_DEPTH` (`hierarchy.py:359-430`). Both walk the same `reports_to_associate_id` edges, both
  bound the walk at `MAX_DEPTH = 50` and both skip cycles with a `visited` array. `_ancestry_level` also requires the
  caller row to be `Active`. `get_subordinates` does not, but by the time `_filter_and_cap` runs the target has been
  authorized. That means either the target is the caller and `get_employee(caller)` returned an active record
  (`employee_toolkit.py:299-305`), or `reports_to(target, caller)` was true, which needs an active caller. Either way
  the caller is active.
- `same_department(caller, row)` (`hierarchy.py:507-530`) is true exactly when both records are active, both
  departments are non-blank and they are equal. The row record carries `department` from that same active row.

**Fail closed (G3).** If the one hierarchy call raises, `_visibility_predicate` logs a warning through `self.logger`
(the same shape as the existing `_authorize` warnings) and returns a predicate that admits only the caller's own row,
plus every row under `ALL`, where no call is made. Today a failing `reports_to` or `same_department` denies that row,
and the caller's own row is admitted before any query, so the visible output under a backend failure is unchanged.

**Explicit empty results (issue:7d8f4b7a2216).** The three traversal tools build their success payload through one new
private helper, `_traversal_result(employee_id, key, visible, truncated)`. It returns the existing keys (`status: "ok"`,
`employee_id`, `<key>`, `count`, `truncated`). When `visible` is empty it adds
`message: "No <key> visible within your access scope."`, for example `"No managers visible within your access scope."`.
The message depends only on `key` and on the list being empty. It never depends on how many rows the backend returned
or on the scope, so it discloses nothing. The tools' `Returns:` docstrings say that only employees visible under the
caller's access scope are listed, and that an empty list carries `message` and does not mean the employee has none.

### Component Diagram

```
employee_get_managers / _colleagues / _reports
   └─ _load_authorized_target (unchanged: _authorize on ONE target)
   └─ hierarchy traversal (unchanged)
   └─ _filter_and_cap ──→ _visibility_predicate ──→ 0 calls (ALL, SELF)
   │                                          ├──→ get_subordinates(caller, None)  (SUBORDINATES, once)
   │                                          └──→ get_employee(caller)             (DEPARTMENT, once)
   └─ _traversal_result ──→ {status, employee_id, <key>, count, truncated[, message]}
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `EmployeeToolkit._filter_and_cap` (`employee_toolkit.py:309`) | modifies | loop uses the per-call predicate instead of awaiting `_authorize` per row |
| `EmployeeToolkit._authorize` (`employee_toolkit.py:184`) | unchanged, reference | the predicate's truth table mirrors it; still used for single targets |
| `EmployeeHierarchyService.get_subordinates` (`hierarchy.py:359`) | uses | one call per `SUBORDINATES` traversal |
| `EmployeeHierarchyService.get_employee` (`hierarchy.py:214`) | uses | one call per `DEPARTMENT` traversal |
| `get_managers` / `get_colleagues` / `get_reports` (`employee_toolkit.py:363`, `408`, `446`) | modifies | return through `_traversal_result`; docstrings |

### Data Models

No new models. The success payload of the three traversal tools gains one optional key, `message: str`, present only
when the list is empty.

### New Public Interfaces

None. Both new methods are private (`_`-prefixed, so `_generate_tools()` never exposes them as tools).

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: per-call visibility predicate | R7 | `EmployeeHierarchyService.get_subordinates` — verified: `packages/ai-parrot/src/parrot/auth/hierarchy.py:359`; `get_employee` — verified: `hierarchy.py:214`; the `_filter_and_cap` loop — verified: `employee_toolkit.py:309`. Nothing builds a batched visibility set: Does NOT Exist `EmployeeToolkit._visible_ids` / any `*_ids` method on `EmployeeHierarchyService` (query: `grep -n "def .*ids\|def _visib" packages/ai-parrot/src/parrot/tools/employee_toolkit.py packages/ai-parrot/src/parrot/auth/hierarchy.py`) | G1, G2, G3; AC 1–4 | 1 private coroutine + loop change | ~45 |
| M2: explicit empty traversal results | R7 | the three success dicts — verified: `employee_toolkit.py:399-406`, `437-444`, `485-492`. Nothing builds them in one place: Does NOT Exist `EmployeeToolkit._traversal_result` (query: `grep -n "_result\|message" packages/ai-parrot/src/parrot/tools/employee_toolkit.py`) | G4; AC 5–6 | 1 private helper, 3 call sites, 3 docstrings, wiki update | ~25 |

Totals: 2 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 0 · new 2 · deferred 2 · est. new LOC ~70

- This table is binding downstream. A task that needs a public symbol, a file or a dependency that is not here goes
  back to the spec; it is not added during implementation.
- "Est. LOC" is new non-test lines, rough.

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1: per-call visibility predicate | yes | truth table in §2, one hierarchy call per scope, fail-closed shape, signature below | — |
| M2: explicit empty traversal results | yes | helper signature below, exact message text, key set, docstring sentence | — |

### Module 1: Per-call visibility predicate

- **Path**: `packages/ai-parrot/src/parrot/tools/employee_toolkit.py`
- **Responsibility**: Replace the per-row `_authorize` await in `_filter_and_cap` with a predicate built once per call.
- **Depends on**: existing `EmployeeHierarchyService.get_subordinates` / `get_employee`.
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot/src/parrot/tools/employee_toolkit.py  (modifies)
  from collections.abc import Callable, Mapping  # Mapping verified: employee_toolkit.py:3; Callable is new in this import

  class EmployeeToolkit(AbstractToolkit):  # verified: employee_toolkit.py:40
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

          Args:
              caller: Authenticated caller's ``SessionProfile``.
              scope: Caller's resolved :class:`AccessScope`.

          Returns:
              A synchronous predicate over traversal rows. When the hierarchy call raises, a warning is logged
              and the predicate admits only the caller's own row (fail closed).
          """

      async def _filter_and_cap(  # verified: employee_toolkit.py:309 — signature unchanged
          self,
          caller: SessionProfile,
          scope: AccessScope,
          records: list[EmployeeRecord],
      ) -> tuple[list[dict[str, Any]], bool]:
          """Filter traversal rows by caller scope and cap at :attr:`MAX_RESULTS`.

          Visibility is resolved once per call through :meth:`_visibility_predicate`; no hierarchy call is made
          when ``records`` is empty. Filtering precedes capping so out-of-scope employees are never exposed
          directly or indirectly via the ``truncated`` flag.
          """
  ```

### Module 2: Explicit empty traversal results

- **Path**: `packages/ai-parrot/src/parrot/tools/employee_toolkit.py`, `wiki/tools/user-employee-toolkits.md`
- **Responsibility**: Build the traversal success payload in one place, add the fixed empty-list `message`, and say
  in the docstrings and the wiki that lists are scope-filtered.
- **Depends on**: none in code. Shares both files with M1, so its task runs after M1's.
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot/src/parrot/tools/employee_toolkit.py  (modifies)
  class EmployeeToolkit(AbstractToolkit):  # verified: employee_toolkit.py:40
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

      async def get_managers(self, employee: str, levels: int | None = 1) -> dict:  # verified: :363
          """... Returns: ... Only employees visible under the caller's access scope are listed; an empty list
          carries ``message`` and does not mean the employee has none."""

      async def get_colleagues(self, employee: str) -> dict:  # verified: :408 — same Returns sentence
      async def get_reports(self, employee: str, depth: int | None = 1) -> dict:  # verified: :446 — same sentence
  ```

---

## 4. Test Specification

### Unit Tests

| Test | Module | Description |
|---|---|---|
| `test_visibility_predicate_matches_authorize` | M1 | For every scope (`ALL`, `DEPARTMENT`, `SUBORDINATES`, `SELF`), several callers and every traversal (`get_managers(levels=None)`, `get_colleagues`, `get_reports(depth=None)`) over the fake org, `_filter_and_cap` returns exactly the rows, order and `truncated` of an oracle that awaits `_authorize` per row |
| `test_filter_and_cap_makes_bounded_hierarchy_calls` | M1 | `SUBORDINATES` `get_reports(caller, depth=None)` over 30+ subordinates: `reports_to` is never awaited for the rows, `get_subordinates` is awaited twice (traversal + visibility). `DEPARTMENT` `get_reports`: `same_department` is never awaited for the rows, `get_employee` is awaited once more than target loading needs |
| `test_filter_and_cap_empty_records_makes_no_call` | M1 | Empty `records` returns `([], False)` with no hierarchy call |
| `test_visibility_backend_error_fails_closed` | M1 | `get_subordinates` (SUBORDINATES) or the visibility `get_employee` (DEPARTMENT) raising leaves only the caller's own row visible and logs a warning; `get_managers("E_SUB2", levels=None)` as `E_MGR` returns `["E_MGR"]` |
| `test_empty_traversal_carries_fixed_message` | M2 | An empty list carries `message == "No managers visible within your access scope."` (and the `colleagues` / `reports` variants); a non-empty list has no `message` key; the message is identical when the backend returned rows that the scope hid and when it returned none |

`test_traversal_filters_out_of_scope_rows` (`test_employee_toolkit.py:526`) asserts the exact empty-managers dict; M2
updates that expectation to include `message`.

### Integration Tests

| Test | Description |
|---|---|
| `packages/ai-parrot/tests/integration/test_pbac_guardrails_e2e.py` | Existing PBAC guardrail suite over `EmployeeToolkit` tool names; must stay green |

### Validation Contract

tests:
- packages/ai-parrot/tests/tools/test_employee_toolkit.py
- packages/ai-parrot/tests/integration/test_pbac_guardrails_e2e.py
markers: none

### Test Data / Fixtures

Reuse `_org_records()`, `_make_fake_hierarchy()` and `_make_toolkit()` in `test_employee_toolkit.py:58`, `:119`,
`:218`. The fake hierarchy's `get_subordinates` (BFS bounded at 50) and `reports_to` (superior chain bounded at 50) are
the same relation, so the equivalence oracle is meaningful. Extend the org only inside a test (a local `records` dict),
never by changing `_org_records()`, which other tests depend on.

---

## 5. Acceptance Criteria

- [ ] **AC1** — `_filter_and_cap` never awaits `_authorize`, `reports_to` or `same_department` per row. Under
      `SUBORDINATES` it makes exactly one `get_subordinates(caller_id, depth=None)` call per non-empty traversal; under
      `DEPARTMENT` exactly one `get_employee(caller_id)` call; under `ALL` and `SELF` none.
- [ ] **AC2** — For every scope, caller and traversal in `test_visibility_predicate_matches_authorize`, the output
      (rows, order, `truncated`) equals the per-row `_authorize` oracle.
- [ ] **AC3** — A hierarchy error while building visibility admits only the caller's own row (every row under `ALL`)
      and logs a warning; nothing raises out of the tool.
- [ ] **AC4** — Empty `records` makes no hierarchy call from `_filter_and_cap`.
- [ ] **AC5** — An empty traversal list carries `message == f"No {key} visible within your access scope."`; a
      non-empty list has no `message`; `status` stays `"ok"`; the message is the same whether the backend returned no
      rows or the scope hid all of them.
- [ ] **AC6** — The `Returns:` docstrings of `get_managers`, `get_colleagues` and `get_reports` state that only
      employees visible under the caller's access scope are listed and that an empty list carries `message`;
      `wiki/tools/user-employee-toolkits.md` documents the `message` key and the per-call visibility lookup.
- [ ] **AC7** — Every test in the §4 Validation Contract passes; `ruff check` is clean on the changed files.
- [ ] **AC8** — No public symbol, file or dependency beyond §3 Interface Skeletons, §6 Edit Sites and §7 External
      Dependencies.

---

## 6. Codebase Contract

### Verified Imports

```python
from collections.abc import Mapping                      # verified: employee_toolkit.py:3 (add Callable to this line)
from typing import Any, ClassVar                         # verified: employee_toolkit.py:6
from parrot.auth.hierarchy import EmployeeRecord         # verified: employee_toolkit.py:8
from parrot.auth.session_profile import SessionProfile   # verified: employee_toolkit.py:10-16
# tests
from parrot.auth.hierarchy import EmployeeHierarchyService, EmployeeRecord  # verified: test_employee_toolkit.py:7
from parrot.tools.employee_toolkit import AccessScope, EmployeeToolkit      # verified: test_employee_toolkit.py:18
```

### Existing Class Signatures

```python
# packages/ai-parrot/src/parrot/tools/employee_toolkit.py
class AccessScope(str, Enum):                                   # line 21 — ALL, DEPARTMENT, SUBORDINATES, SELF
class EmployeeToolkit(AbstractToolkit):                          # line 40
    tool_prefix = "employee"                                     # line 43
    MAX_RESULTS: ClassVar[int] = 200                             # line 44
    _FORBIDDEN_MESSAGE: ClassVar[str] = "Employee not found or not accessible"  # line 48
    async def _caller_scope(self, caller, permission_context) -> AccessScope:   # line 139
    async def _authorize(self, caller: SessionProfile, scope: AccessScope, target_id: str) -> bool:  # line 184
    async def _load_authorized_target(self, caller, scope, employee) -> tuple[EmployeeRecord | None, dict[str, str] | None]:  # line 272
    async def _filter_and_cap(self, caller: SessionProfile, scope: AccessScope,
                              records: list[EmployeeRecord]) -> tuple[list[dict[str, Any]], bool]:  # line 309
    async def get_managers(self, employee: str, levels: int | None = 1) -> dict:   # line 363
    async def get_colleagues(self, employee: str) -> dict:                         # line 408
    async def get_reports(self, employee: str, depth: int | None = 1) -> dict:     # line 446
    # the toolkit reaches the hierarchy as self._resolver.hierarchy (e.g. line 172, 219, 299)
    # caller id: caller.profile.employee_id (line 207)

# packages/ai-parrot/src/parrot/auth/hierarchy.py
class EmployeeRecord(BaseModel):            # line 16 — frozen; employee_id: str; department: str | None; level: int
class EmployeeHierarchyService:             # line 47
    MAX_DEPTH: ClassVar[int] = 50           # line 55
    async def get_employee(self, employee_id: str) -> EmployeeRecord | None:                      # line 214
    async def get_subordinates(self, employee_id: str, depth: int | None = None) -> list[EmployeeRecord]:  # line 359
    async def reports_to(self, employee_id: str, manager_id: str) -> bool:                        # line 495
    async def same_department(self, employee_id: str, other_id: str) -> bool:                     # line 507
```

### Integration Points

| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| `_visibility_predicate` | `self._resolver.hierarchy.get_subordinates(caller_id, depth=None)` | await, once | `hierarchy.py:359` |
| `_visibility_predicate` | `self._resolver.hierarchy.get_employee(caller_id)` | await, once | `hierarchy.py:214` |
| `_filter_and_cap` | `_visibility_predicate` | await, once per non-empty call | `employee_toolkit.py:309` |
| `_traversal_result` | `get_managers` / `get_colleagues` / `get_reports` success returns | call | `employee_toolkit.py:400`, `438`, `486` |

### Does NOT Exist (Anti-Hallucination)

- ~~`EmployeeHierarchyService.get_subordinate_ids()`~~ / any ids-only hierarchy query — does not exist and is not added
  (§1 Deferred).
- ~~`EmployeeHierarchyService.batch_reports_to()`~~ / ~~`same_department_many()`~~ — do not exist.
- ~~`EmployeeToolkit._visible_ids`~~, ~~`EmployeeToolkit._traversal_result`~~, ~~`EmployeeToolkit._visibility_predicate`~~ —
  do not exist yet; the last two are created by this spec.
- ~~a `message` key on traversal success payloads~~ — not present today (`employee_toolkit.py:400-406`).
- ~~`AccessScope.NONE`~~ — not a member.

### Edit Sites (Blueprint Anchors)

Verified against: `019c29a189`

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/tools/employee_toolkit.py` | MODIFY | `from collections.abc import Mapping` | `employee_toolkit.py:3` | 1 |
| `packages/ai-parrot/src/parrot/tools/employee_toolkit.py` | MODIFY | `    async def _filter_and_cap(` | `employee_toolkit.py:309` | 1 |
| `packages/ai-parrot/src/parrot/tools/employee_toolkit.py` | MODIFY | `            if not await self._authorize(caller, scope, record.employee_id):` | `employee_toolkit.py:331` | 1 |
| `packages/ai-parrot/src/parrot/tools/employee_toolkit.py` | MODIFY | `        visible, truncated = await self._filter_and_cap(caller, scope, superiors)` | `employee_toolkit.py:399` | 1 |
| `packages/ai-parrot/src/parrot/tools/employee_toolkit.py` | MODIFY | `        visible, truncated = await self._filter_and_cap(caller, scope, colleagues)` | `employee_toolkit.py:437` | 1 |
| `packages/ai-parrot/src/parrot/tools/employee_toolkit.py` | MODIFY | `        visible, truncated = await self._filter_and_cap(caller, scope, reports)` | `employee_toolkit.py:485` | 1 |
| `packages/ai-parrot/tests/tools/test_employee_toolkit.py` | MODIFY | `async def test_traversal_filters_out_of_scope_rows() -> None:` | `test_employee_toolkit.py:526` | 1 |
| `packages/ai-parrot/tests/tools/test_employee_toolkit.py` | MODIFY | `async def test_list_truncation_and_no_out_of_scope_truncation_leak() -> None:` | `test_employee_toolkit.py:593` | 1 |
| `wiki/tools/user-employee-toolkits.md` | MODIFY | ``| Employee | `employee_get_managers` | `employee`, `levels=1` | `status: ok`, `managers`, `count`, and `truncated`. |`` | `user-employee-toolkits.md:59` | 1 |
| `wiki/tools/user-employee-toolkits.md` | MODIFY | `- Employee list filtering happens before the 200-row cap, so even the `truncated` flag does not disclose hidden rows.` | `user-employee-toolkits.md:134` | 1 |

---

## 7. Implementation Notes & Constraints

### Patterns to Follow

- Keep the existing warning shape for backend failures: `self.logger.warning("EmployeeToolkit: <op> failed for ...: %s", ..., exc)`
  (`employee_toolkit.py:174-178`, `220-226`).
- Catch `Exception` around the single hierarchy call, exactly as `_authorize` does; never let a backend error escape a
  tool.
- The predicate is a plain closure over a `frozenset[str]` (SUBORDINATES) or the caller's department string
  (DEPARTMENT). It does no I/O.
- Tests add their own records locally and assert `await_count` on the `AsyncMock` hierarchy methods
  (`test_employee_toolkit.py:206-214`).

### Known Risks / Gotchas

- **Equivalence rests on "the target was authorized first".** `_filter_and_cap` is private and only called after
  `_load_authorized_target` succeeded. Any new caller must keep that order, or the `SUBORDINATES` set would include
  rows below an inactive caller. Say so in the `_visibility_predicate` docstring if a task touches its callers.
- **Payload size under SUBORDINATES.** `get_subordinates(caller, None)` returns full rows of the caller's subtree, up to
  50 levels. That is one round-trip in place of N, but a very large subtree carries more bytes. This is accepted; see
  §1 Deferred and §7 Known Shortcuts.
- **Existing exact-dict assertion.** `test_traversal_filters_out_of_scope_rows` compares the whole empty-managers
  payload; M2 must update it, not weaken it.

### External Dependencies

None.

### Known Shortcuts

| Module | Shortcut | Limit | Upgrade when |
|---|---|---|---|
| M1 | full-row `get_subordinates(caller)` used as an id set | one query whose payload grows with the caller's subtree | profiling shows the subtree payload, then add an ids-only hierarchy query |

---

## Decisions

```yaml
schema_version: 1
document_id: tools-employee-toolkit-tech-debt
entries:
  - id: employee-traversal-visibility-per-call
    statement: EmployeeToolkit resolves traversal-row visibility once per tool call (one get_subordinates call under SUBORDINATES, one get_employee call under DEPARTMENT, none otherwise) with a predicate equivalent to _authorize; _authorize remains the single-target check.
    relation: constrains
    about: [tools, auth]
    targets: [sym:packages/ai-parrot/src/parrot/tools/employee_toolkit.py#EmployeeToolkit._filter_and_cap]
    contradicts: []
    supersedes: []
    rationale: "Per-row recursive reports_to / same_department queries made get_reports(depth=None) issue hundreds of sequential round-trips (issue:fab34ad39aeb)."
    rejected_alternatives: ["asyncio.gather over per-row _authorize (still N queries)", "skip filtering only for the authorized target's own subtree (needs the target-to-caller distance to stay within MAX_DEPTH)"]
  - id: employee-empty-result-non-disclosing
    statement: An empty EmployeeToolkit traversal list carries a fixed message that depends only on the list key, never on whether the scope hid rows.
    relation: forbids
    about: [tools, auth]
    targets: [sym:packages/ai-parrot/src/parrot/tools/employee_toolkit.py#EmployeeToolkit.get_managers]
    contradicts: []
    supersedes: []
    rationale: "issue:7d8f4b7a2216: status ok with an empty list misleads the LLM, but signalling that filtering removed rows would disclose out-of-scope employees."
    rejected_alternatives: ["distinct status or hidden-row count when filtering removed rows"]
```

## Consequences

<!-- decision-audit: input_digest=sha256:c643bba6fb7aed323876e5dac3bb41bb0b418e5dba88a43e41a328ca15e3af2f evaluation_digest=sha256:b39d71d82e759d90af0af7d99d028ad14e1e7af253a8523ae28b062fd009dfd4 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- `blast-radius` [advisory]; waived_by: not recorded; participants: adr:spec:tools-employee-toolkit-tech-debt#employee-traversal-visibility-per-call@1; scope: sym:packages/ai-parrot/src/parrot/tools/employee_toolkit.py#EmployeeToolkit._filter_and_cap; message: sym:packages/ai-parrot/src/parrot/tools/employee_toolkit.py#EmployeeToolkit._filter_and_cap impacts 8 dependent(s): sym:packages/ai-parrot/src/parrot/tools/employee_toolkit.py#EmployeeToolkit.get_colleagues, sym:packages/ai-parrot/src/parrot/tools/employee_toolkit.py#EmployeeToolkit.get_managers, sym:packages/ai-parrot/src/parrot/tools/employee_toolkit.py#EmployeeToolkit.get_reports, sym:packages/ai-parrot/tests/tools/test_employee_toolkit.py#test_bounds_validation_and_traversal_dispatch, sym:packages/ai-parrot/tests/tools/test_employee_toolkit.py#test_employee_forbidden_hides_existence, sym:packages/ai-parrot/tests/tools/test_employee_toolkit.py#test_list_truncation_and_no_out_of_scope_truncation_leak, sym:packages/ai-parrot/tests/tools/test_employee_toolkit.py#test_missing_caller_missing_profile_missing_eid_and_backend_errors, sym:packages/ai-parrot/tests/tools/test_employee_toolkit.py#test_traversal_filters_out_of_scope_rows
- `blast-radius` [advisory]; waived_by: not recorded; participants: adr:spec:tools-employee-toolkit-tech-debt#employee-empty-result-non-disclosing@1; scope: sym:packages/ai-parrot/src/parrot/tools/employee_toolkit.py#EmployeeToolkit.get_managers; message: sym:packages/ai-parrot/src/parrot/tools/employee_toolkit.py#EmployeeToolkit.get_managers impacts 4 dependent(s): sym:packages/ai-parrot/tests/tools/test_employee_toolkit.py#test_bounds_validation_and_traversal_dispatch, sym:packages/ai-parrot/tests/tools/test_employee_toolkit.py#test_employee_forbidden_hides_existence, sym:packages/ai-parrot/tests/tools/test_employee_toolkit.py#test_missing_caller_missing_profile_missing_eid_and_backend_errors, sym:packages/ai-parrot/tests/tools/test_employee_toolkit.py#test_traversal_filters_out_of_scope_rows

Diagnostics:
- none

Coverage:
- Subsystems: auth, bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, skills, tools
- Unmapped tags: hierarchy, performance, toolkits
- Targets resolved: 2/2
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
      "auth",
      "bots",
      "clients",
      "config",
      "flows",
      "knowledge-graphindex",
      "knowledge-pageindex",
      "knowledge-wiki",
      "memory",
      "outputs",
      "skills",
      "tools"
    ],
    "targets_resolved": 2,
    "targets_total": 2,
    "unmapped_tags": [
      "hierarchy",
      "performance",
      "toolkits"
    ]
  },
  "diagnostics": [],
  "evaluation_digest": "sha256:b39d71d82e759d90af0af7d99d028ad14e1e7af253a8523ae28b062fd009dfd4",
  "exit_code": 0,
  "findings": [
    {
      "blocking": false,
      "fingerprint": "sha256:9cc9b98dcadd2c902c0bb79b2afecbbc115c9bbdbdd97655a298054dbf9669b4",
      "kind": "blast-radius",
      "message": "sym:packages/ai-parrot/src/parrot/tools/employee_toolkit.py#EmployeeToolkit._filter_and_cap impacts 8 dependent(s): sym:packages/ai-parrot/src/parrot/tools/employee_toolkit.py#EmployeeToolkit.get_colleagues, sym:packages/ai-parrot/src/parrot/tools/employee_toolkit.py#EmployeeToolkit.get_managers, sym:packages/ai-parrot/src/parrot/tools/employee_toolkit.py#EmployeeToolkit.get_reports, sym:packages/ai-parrot/tests/tools/test_employee_toolkit.py#test_bounds_validation_and_traversal_dispatch, sym:packages/ai-parrot/tests/tools/test_employee_toolkit.py#test_employee_forbidden_hides_existence, sym:packages/ai-parrot/tests/tools/test_employee_toolkit.py#test_list_truncation_and_no_out_of_scope_truncation_leak, sym:packages/ai-parrot/tests/tools/test_employee_toolkit.py#test_missing_caller_missing_profile_missing_eid_and_backend_errors, sym:packages/ai-parrot/tests/tools/test_employee_toolkit.py#test_traversal_filters_out_of_scope_rows",
      "participants": [
        {
          "decision_id": "adr:spec:tools-employee-toolkit-tech-debt#employee-traversal-visibility-per-call",
          "revision": 1
        }
      ],
      "rule_version": 1,
      "scope": [
        "sym:packages/ai-parrot/src/parrot/tools/employee_toolkit.py#EmployeeToolkit._filter_and_cap"
      ],
      "waived_by": null
    },
    {
      "blocking": false,
      "fingerprint": "sha256:c9b7d398e5fe508b80823d69f09e85bf608c4150a4bf00d4d5b8226c60c3f37f",
      "kind": "blast-radius",
      "message": "sym:packages/ai-parrot/src/parrot/tools/employee_toolkit.py#EmployeeToolkit.get_managers impacts 4 dependent(s): sym:packages/ai-parrot/tests/tools/test_employee_toolkit.py#test_bounds_validation_and_traversal_dispatch, sym:packages/ai-parrot/tests/tools/test_employee_toolkit.py#test_employee_forbidden_hides_existence, sym:packages/ai-parrot/tests/tools/test_employee_toolkit.py#test_missing_caller_missing_profile_missing_eid_and_backend_errors, sym:packages/ai-parrot/tests/tools/test_employee_toolkit.py#test_traversal_filters_out_of_scope_rows",
      "participants": [
        {
          "decision_id": "adr:spec:tools-employee-toolkit-tech-debt#employee-empty-result-non-disclosing",
          "revision": 1
        }
      ],
      "rule_version": 1,
      "scope": [
        "sym:packages/ai-parrot/src/parrot/tools/employee_toolkit.py#EmployeeToolkit.get_managers"
      ],
      "waived_by": null
    }
  ],
  "input_digest": "sha256:c643bba6fb7aed323876e5dac3bb41bb0b418e5dba88a43e41a328ca15e3af2f",
  "snapshot": {
    "approvals_digest": "6e5b5a5fb07d04ec7e7cdbf3afac1a634711ea195aa4061a8261bcf61b19992f",
    "config_digest": "sha256:a6bce9c0800713c30eaa78146ad0c06399f6ec0e9b083129e494abb6fd073343",
    "inventory": {
      "adr:doc:171b17ccd26bdbd2d71040746b22371a335d364d": "b22c79daae2a187f2091ea23449825e8769e2c07",
      "adr:doc:34394c36f5bf140678b8e17d43c3628e3d2c1440": "3fa15352d0e9ed972bd5de7ac1fd60e06906e60b",
      "adr:doc:666d8f740c695673063f76777db7b7b0e9d95a2e": "47f1bebe56724843f6c0981f67bbba72917b4b0b",
      "adr:doc:87781d348dff80cbfb25c253989a8940badd08d1": "49458f64f4bb614a9ff42750b53d9caa806f81a0",
      "adr:doc:89e808b78adee5c727e047ac239817bfd29e5cfe": "9feeb90ec52cb53395d978a3b946323a7b9072ab",
      "adr:doc:96dabb33251cd210186d7ab5c456ded102a4b025": "b537050f62f77a85b651af8c2595f4dc7fd4cebe",
      "adr:doc:c3c29b415ba46e730ee37c6fc520914a1905d022": "0cd9cc9f082b9d988da023e3886d310f8eed8eae",
      "adr:doc:c6b0e17a26d4b1ae2be8569a33db9a3aeedc0fbd": "804496ec336c99570df5502580ff980a38f56bfc",
      "adr:doc:e7c5ae770b06db3b35cdd4cba93001a58bfa7bef": "394f4656c71618a256427d81350fdc32335fa791"
    },
    "rules_version": 1,
    "structural_revision": "sha256:fdcb6c58ba0b6ca7f467cc448365e0a763542d6dd913bd3da6fd5d921bf86ded",
    "taxonomy_digest": "27e82ce95be2f39f18b60533117a3fe30f38b4a95c87fb24c1911ecf4d2e4bda"
  },
  "status": "pass"
}
```

## 8. Open Questions

- [x] Batch the visibility check or only shortcut the authorized subtree? — *Decided at spec time (Jesus Lara via
      /sdd-fix)*: batch once per call (§2); the subtree shortcut is rejected in `## Decisions`.
- [x] Distinct status/message when filtering removed rows, or document only? — *Decided at spec time*: a fixed
      message on every empty list plus docstrings; a filtering-dependent signal is rejected as a disclosure (§1).

---

## 9. Design Research Cross-Check

> Model: — · Status: skipped (no accepted exploration document; spec authored from ledger issues by `/sdd-fix`)

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

Summary: **0** confirmed · **0** rejected · **0** escalated.

---

## 10. Documentation

- **Policy**: `required`
- **Pages**:
  - `wiki/tools/user-employee-toolkits.md` — update: the `message` key on empty traversal lists (Tools table rows for
    `employee_get_managers` / `_colleagues` / `_reports`) and, under Gotchas, that visibility is resolved with one
    hierarchy lookup per call.
- **API modules**:
  - `parrot.tools.employee_toolkit`

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-10 | Jesus Lara (via /sdd-fix) | Initial spec from issue:fab34ad39aeb and issue:7d8f4b7a2216 |
