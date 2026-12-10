# TASK-6290: Add EmployeeToolkit with scoped authorization

**Feature**: FEAT-999 — Session userdata Layer, UserToolkit and EmployeeToolkit
**Spec**: `sdd/specs/session-userdata-layer.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6287
**Assigned-to**: unassigned

## Context

Implement spec §3 Module 6 for FEAT-999.


## Scope

**Ladder**: R7 · reuses `AbstractToolkit`, M8, `UserInfoService.get_profile_by_email` (`userinfo.py:197`), M2. Does NOT Exist any per-target authorisation for hierarchy queries (query: `grep -rn "does_report_to\|is_manager" packages/*/src --include=*.py`, only `interfaces/hierarchy.py` and `parrot_tools/employees.py`) · est. ~220 LOC

Binding spec row:

| M6: `EmployeeToolkit` | R7 | `AbstractToolkit`, M8, `UserInfoService.get_profile_by_email` (`userinfo.py:197`), M2. Does NOT Exist any per-target authorisation for hierarchy queries (query: `grep -rn "does_report_to\|is_manager" packages/*/src --include=*.py`, only `interfaces/hierarchy.py` and `parrot_tools/employees.py`) | G5, AC12-AC16 | 1 enum, 1 class, 5 tools, scope + authorise helpers | ~220 |

Implement the five employee_* tools, AccessScope, _caller_scope and _authorize. Use session roles union profile.groups, immutable default mapping, replacement scope_groups, manager fallback and SELF otherwise. Resolve email through UserInfoService.get_profile_by_email using the resolver-owned service handle; do not add a new public resolver API.

**NOT in scope**: unrelated refactors, new dependencies, new public APIs beyond the spec,
provider client changes, database migrations, or changes outside the file table.

**Parallelism**: `parallel: true`. Consumes SessionProfile, SessionProfileResolver and caller helpers from TASK-6287; hierarchy APIs from TASK-6286 and employee_id from TASK-6284 are transitive prerequisites. No shared files with TASK-6289.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/tools/employee_toolkit.py` | CREATE | Gate every employee target by caller scope before exposing results. |
| `packages/ai-parrot/tests/tools/test_employee_toolkit.py` | CREATE | authorization matrix, fail-closed errors and non-disclosing results |

## Codebase Contract (Anti-Hallucination)

Verified against `c14e2b5b1b55376f1ecf09827718d2c36d799c36`. Imports supplied by dependencies are explicitly prospective,
not claims that those modules exist on the base branch. Reverify after dependencies land.

### Verified Imports

```python
from enum import Enum
from types import MappingProxyType
from typing import Any, ClassVar, Mapping
from parrot.auth.permission import PermissionContext
from parrot.auth.session_profile import SessionProfile, SessionProfileResolver, bind_tool_caller, tool_caller
from parrot.tools.toolkit import AbstractToolkit
import pytest
from unittest.mock import AsyncMock
from parrot.auth.permission import UserSession
from parrot.auth.userinfo import EmployeeProfile, UserInfoService
from parrot.tools.employee_toolkit import EmployeeToolkit, AccessScope  # created here
```

Standard-library imports are runtime built-ins; `pydantic` and `asyncdb` are already declared
in `packages/ai-parrot/pyproject.toml:54,137`; pytest is declared in root `pyproject.toml:64`.
Retain existing imports in MODIFY files unless this task explicitly removes their last use.

### Existing Signatures to Use

`toolkit.py:513,180-186`: hook receives _permission_context, including None; tool_prefix controls names. `permission.py:139,149`: user_id and roles properties. `userinfo.py:197`: async get_profile_by_email(self, email: str) -> EmployeeProfile | None, ambiguous matches return None. TASK-6287 owns resolver._userinfo and hierarchy handles. TASK-6286 provides get_employee, is_manager, reports_to, same_department, get_relationship and traversal methods. `pbac.py:53`: PBACToolCallGuardrail evaluates tool names, not target arguments.

Verified symbol IDs:
- `sym:packages/ai-parrot/src/parrot/tools/toolkit.py#AbstractToolkit`
- `sym:packages/ai-parrot/src/parrot/tools/toolkit.py#AbstractToolkit._pre_execute`
- `sym:packages/ai-parrot/src/parrot/auth/userinfo.py#UserInfoService.get_profile_by_email`
- `sym:packages/ai-parrot/src/parrot/auth/permission.py#PermissionContext`
- `sym:packages/ai-parrot/src/parrot/bots/guardrails/builtin/pbac.py#PBACToolCallGuardrail`

### Does NOT Exist

- EmployeeToolkit, AccessScope and parrot.tools.employee_toolkit do not yet exist.
- PBAC argument-level target checks do not exist; implement target checks in this toolkit.
- There is no core name-discovery registration for this toolkit; instantiate it directly.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/tools/employee_toolkit.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot/tests/tools/test_employee_toolkit.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/tools/toolkit.py#AbstractToolkit",
    "sym:packages/ai-parrot/src/parrot/tools/toolkit.py#AbstractToolkit._pre_execute",
    "sym:packages/ai-parrot/src/parrot/auth/userinfo.py#UserInfoService.get_profile_by_email",
    "sym:packages/ai-parrot/src/parrot/auth/permission.py#PermissionContext",
    "sym:packages/ai-parrot/src/parrot/bots/guardrails/builtin/pbac.py#PBACToolCallGuardrail"
  ]
}
```

## Implementation Notes

Use the shared virtualenv from the main checkout. In the implementation worktree set
`PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-tools/src:packages/ai-parrot-server/src`
so tests import the worktree. Keep logs under `artifacts/logs/FEAT-999/`.
Use black (120 columns), ruff on changed Python files, strict type hints, Google docstrings,
and async I/O. Blueprint gaps are planning markers: remove all unfinished placeholders
from completed implementation files. Do not copy ellipses or FILL IN markers into a final commit.
No Delegation Contract is signed: the remaining test bodies and behavior checks need implementation judgment.

## Implementation Blueprint

### Steps (in order)

1. Resolve the caller and group mapping — because trusted identity and configured scope must precede data exposure.
2. Resolve every requested target and authorize it fail-closed — because unknown and denied targets must be indistinguishable.
3. Apply the same rules to both relationship operands and list visibility — because hierarchy traversal must not bypass scope.
4. Test scope/error/existence cases and generated names — because PBAC handles tool names while the toolkit handles targets.

### `packages/ai-parrot/src/parrot/tools/employee_toolkit.py` (CREATE)



```python
"""Employee directory tools with per-target authorization (FEAT-999)."""
from enum import Enum
from types import MappingProxyType
from typing import Any, ClassVar, Mapping
from parrot.auth.permission import PermissionContext
from parrot.auth.session_profile import SessionProfile, SessionProfileResolver, bind_tool_caller, tool_caller
from parrot.tools.toolkit import AbstractToolkit

class AccessScope(str, Enum):
    """Visibility granted to an authenticated employee-directory caller."""
    ALL = "all"
    DEPARTMENT = "department"
    SUBORDINATES = "subordinates"
    SELF = "self"
class EmployeeToolkit(AbstractToolkit):
    """Organisation directory and hierarchy, limited to what the caller may see."""
    tool_prefix = "employee"
    MAX_RESULTS: ClassVar[int] = 200
    DEFAULT_SCOPE_GROUPS: ClassVar[Mapping[str, AccessScope]] = MappingProxyType(
        {"superuser": AccessScope.ALL, "admin": AccessScope.ALL}
    )
    def __init__(self, resolver: SessionProfileResolver | None = None,
                 scope_groups: Mapping[str, AccessScope] | None = None, **kwargs: Any) -> None:
        """Configure backend handles and an optional replacement group-to-scope map."""
        super().__init__(**kwargs)
        self._resolver = resolver if resolver is not None else SessionProfileResolver()
        self._scope_groups = MappingProxyType(dict(
            self.DEFAULT_SCOPE_GROUPS if scope_groups is None else scope_groups
        ))
    async def _pre_execute(self, tool_name: str, /, **kwargs: Any) -> None:
        """Replace the task-local caller, including with None."""
        bind_tool_caller(kwargs.get("_permission_context"))
    async def _caller_scope(self, caller: SessionProfile,
                            permission_context: PermissionContext | None) -> AccessScope:
        """Resolve mapped group scope, else manager/subordinate scope, else self."""
        # FILL IN: roles union profile.groups, widest configured scope; AC12/13/15.
        raise NotImplementedError
    async def _authorize(self, caller: SessionProfile, scope: AccessScope, target_id: str) -> bool:
        """Authorize the target; any backend error denies."""
        # FILL IN: ALL/DEPARTMENT/SUBORDINATES/SELF rules; AC12/13/15.
        raise NotImplementedError
    async def get_info(self, employee: str) -> dict:
        """Return basic information for a visible employee id or email."""
        # FILL IN: resolve target, authorize and serialize; AC14.
        raise NotImplementedError
    async def get_managers(self, employee: str, levels: int | None = 1) -> dict:
        """Return a visible employee's managers with positive bounded levels."""
        # FILL IN: target authorization, bounds and capped results; AC12-16.
        raise NotImplementedError
    async def get_colleagues(self, employee: str) -> dict:
        """Return colleagues visible under the caller's scope."""
        # FILL IN: target authorization, scoped result serialization and cap; AC12-16.
        raise NotImplementedError
    async def get_reports(self, employee: str, depth: int | None = 1) -> dict:
        """Return reports for a visible employee within the caller's scope."""
        # FILL IN: target authorization, depth and capped results; AC12-16.
        raise NotImplementedError
    async def get_relationship(self, employee: str, other_employee: str) -> dict:
        """Return a relationship only when both employees are visible."""
        # FILL IN: resolve and authorize both before exposing the relationship; AC14/15.
        raise NotImplementedError
```

**Why**: Gate every employee target by caller scope before exposing results.

### `packages/ai-parrot/tests/tools/test_employee_toolkit.py` (CREATE)



```python
"""FEAT-999: authorization matrix, fail-closed errors and non-disclosing results."""
import pytest
from unittest.mock import AsyncMock
from parrot.tools.employee_toolkit import EmployeeToolkit, AccessScope
from parrot.auth.permission import PermissionContext, UserSession
from parrot.auth.session_profile import SessionProfileResolver
from parrot.auth.userinfo import EmployeeProfile

@pytest.mark.asyncio
async def test_employee_scope_resolution() -> None:
    """Verify employee scope resolution."""
    # FILL IN: arrange isolated fakes and assert the behavior in Test Specification.
    raise NotImplementedError

@pytest.mark.asyncio
async def test_employee_authorize() -> None:
    """Verify employee authorize."""
    # FILL IN: arrange isolated fakes and assert the behavior in Test Specification.
    raise NotImplementedError

@pytest.mark.asyncio
async def test_employee_forbidden_hides_existence() -> None:
    """Verify employee forbidden hides existence."""
    # FILL IN: arrange isolated fakes and assert the behavior in Test Specification.
    raise NotImplementedError

@pytest.mark.asyncio
async def test_employee_email_resolution() -> None:
    """Verify employee email resolution."""
    # FILL IN: arrange isolated fakes and assert the behavior in Test Specification.
    raise NotImplementedError

@pytest.mark.asyncio
async def test_employee_relationship_both_visible() -> None:
    """Verify employee relationship both visible."""
    # FILL IN: arrange isolated fakes and assert the behavior in Test Specification.
    raise NotImplementedError
```

**Why**: authorization matrix, fail-closed errors and non-disclosing results

### FILL IN checklist

- [ ] Complete scope precedence and fail-closed target resolution/authorization.
- [ ] Complete consistent result envelopes, visibility checks and never-raise behavior.
- [ ] Complete authorization matrix, email, relationship and truncation tests.

## Acceptance Criteria

- [ ] AC12/13: defaults admin/superuser ALL; managers SUBORDINATES; others SELF; custom DEPARTMENT mapping replaces defaults.
- [ ] AC14: unknown/out-of-scope targets return exactly forbidden/Employee not found or not accessible.
- [ ] AC15: authorization and identity/backend failures never grant broader access; no raw exception reaches the LLM.
- [ ] AC16: five employee_* tools; no argument-level PBAC assumption or policy-engine changes.
- [ ] Both relationship operands must pass scope checks; list responses cannot expose employees outside the caller scope.
- [ ] Email lookups use get_profile_by_email and employee_id; lists cap at 200 with truncation; depth/levels follow M5.
- [ ] Complete every declared file; no unfinished placeholders; changed Python passes black/ruff.

## Validation Commands

- `pytest packages/ai-parrot/tests/tools/test_employee_toolkit.py -q`

## Test Specification

Test every scope against self, subordinate, unrelated, same/different department and unknown target. Include profile groups plus session roles, empty/custom replacement mappings, email missing/ambiguous, backend failures in scope detection and authorization, exact forbidden response equality, both relationship operand orderings, invalid bounds, missing employee_id, >200 truncation and generated tool names. Exercise traversal returning out-of-scope rows, so visibility cannot be bypassed by choosing a visible root.

## Agent Instructions

1. Use `$sdd-start TASK-6290` and the FEAT-999 feature worktree; do not implement on `dev`.
2. Read the spec, confirm dependencies are done, and reverify the Codebase Contract and anchors.
3. Implement only the declared paths, completing the bounded blueprint gaps.
4. Run the Validation Commands and applicable formatting/lint checks; retain test evidence.
5. Commit scoped implementation changes, then use `parrot sdd task finalize` with real
   TaskCompletionEvidence and the implementation HEAD. The finalizer owns the Completion Note
   and active-to-completed move; do not manually move the task or fabricate verification.

## Completion Note


- Task: TASK-6290
- Feature: session-userdata-layer
- Implementation SHA: cba21d26d63d3c7c082020e66ceb82155a0954f3
- Closed at (UTC): 2026-12-09T17:43:15+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: agy · Backend: google_coding · Model: gemini-4-neon-high · Attempts: 1 · Duration: 359.8s · Tokens: 159k/43k |
