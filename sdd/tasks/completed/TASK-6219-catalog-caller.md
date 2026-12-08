# TASK-6219: Caller identity and fail-closed PBAC clearance

**Feature**: FEAT-988 — Data Catalog

**Spec**: `sdd/specs/data-catalog.spec.md`

**Status**: done

**Priority**: high

**Estimated effort**: M (2–4h)

**Depends-on**: TASK-6218

**Assigned-to**: unassigned


## Context


Implement spec module(s) M2 for the default-deny data catalog. The approved spec is authoritative; this task supplies bounded implementation and verification instructions.


## Scope


**Ladder**: R7 · reuses `PermissionContext` — verified: `packages/ai-parrot/src/parrot/auth/permission.py:88`; `_pctx_var` — verified: `packages/ai-parrot/src/parrot/auth/context.py:33`; `PolicyEvaluator.check_access` call shape — verified: `packages/ai-parrot/src/parrot/auth/dataset_guard.py:327`; `to_eval_context` — verified: `permission.py:240`. Does NOT Exist `CallerScope` (query: `grep -rn "CallerScope\|bind_caller" packages/*/src`) · est. ~130 LOC — M2: caller scope and clearance

Implement frozen CallerScope, request-local binding, fallback to _pctx_var, and PbacClearanceResolver. Keep the RequestScope adapter duck-typed so core does not import server at runtime. A bound anonymous caller must not resurrect a previous authenticated context.

**NOT in scope**: other tasks’ implementation files, clients/base.py, new dependencies, changing RequestScope, or broad refactoring.

**Parallelism**: Caller identity and fail-closed PBAC clearance: TASK-6218: consume packages/ai-parrot/src/parrot/datacatalog/models.py, packages/ai-parrot/src/parrot/datacatalog/__init__.py.


## Files to Create / Modify


| File | Action | Description |

|---|---|---|

| `packages/ai-parrot/src/parrot/datacatalog/caller.py` | CREATE | Scoped module deliverable |

| `packages/ai-parrot/tests/datacatalog/test_caller.py` | CREATE | Acceptance tests |


## Codebase Contract (Anti-Hallucination)


Verified against checkout `c9e8ca8bc2`. Existing symbols below were reread; feature outputs are explicitly labeled, not claimed to exist.


### Verified Imports


```python
from __future__ import annotations
```
stdlib, or installed dependency verified in pyproject.toml and existing import sites

```python
import logging
```
standard library / installed project dependency

```python
from collections.abc import Iterable
```
stdlib, or installed dependency verified in pyproject.toml and existing import sites

```python
from contextvars import ContextVar
```
stdlib, or installed dependency verified in pyproject.toml and existing import sites

```python
from dataclasses import dataclass, field
```
stdlib, or installed dependency verified in pyproject.toml and existing import sites

```python
from typing import Any, Protocol, TYPE_CHECKING
```
stdlib, or installed dependency verified in pyproject.toml and existing import sites

```python
from parrot.auth.context import _pctx_var
```
verified current source `packages/ai-parrot/src/parrot/auth/context.py`

```python
from parrot.auth.permission import PermissionContext, to_eval_context
```
verified current source `packages/ai-parrot/src/parrot/auth/permission.py`

```python
from .models import Confidentiality
```
declared feature output `packages/ai-parrot/src/parrot/datacatalog/models.py`; available after its producer dependency

```python
from parrot.handlers.scope import RequestScope
```
verified current source `packages/ai-parrot-server/src/parrot/handlers/scope.py`

```python
import pytest
```
standard library / installed project dependency

```python
from unittest.mock import AsyncMock, MagicMock
```
stdlib, or installed dependency verified in pyproject.toml and existing import sites

```python
from parrot.datacatalog.caller import CallerScope, PbacClearanceResolver, bind_caller, current_caller
```
declared feature output `packages/ai-parrot/src/parrot/datacatalog/caller.py`; available after its producer dependency

```python
from parrot.auth.permission import PermissionContext, UserSession
```
verified current source `packages/ai-parrot/src/parrot/auth/permission.py`

```python
from navigator_auth.abac.policies.resources import ResourceType
```
auth/dataset_guard.py:318; use DATASOURCE

```python
from navigator_auth.abac.policies.environment import Environment
```
auth/dataset_guard.py:319

```python
from navigator_auth.abac.policies.evaluator import PolicyEvaluator, PolicyLoader
```
auth/pbac.py:126; existing optional navigator-auth dependency


### Existing Signatures to Use


- `packages/ai-parrot/src/parrot/auth/permission.py:88` — `class PermissionContext()`; symbol `sym:packages/ai-parrot/src/parrot/auth/permission.py#PermissionContext`.

- `packages/ai-parrot/src/parrot/auth/permission.py:22` — `class UserSession()`; symbol `sym:packages/ai-parrot/src/parrot/auth/permission.py#UserSession`.

- `packages/ai-parrot/src/parrot/auth/permission.py:240` — `def to_eval_context(context: 'PermissionContext') -> 'EvalContext'`; symbol `sym:packages/ai-parrot/src/parrot/auth/permission.py#to_eval_context`.

- `packages/ai-parrot/src/parrot/auth/context.py:33` — `_pctx_var: contextvars.ContextVar["PermissionContext | None"] = (`; symbol `sym:packages/ai-parrot/src/parrot/auth/context.py#_pctx_var`.

- `packages/ai-parrot/src/parrot/auth/dataset_guard.py:56` — `class DatasetPolicyGuard()`; symbol `sym:packages/ai-parrot/src/parrot/auth/dataset_guard.py#DatasetPolicyGuard`.

- `packages/ai-parrot-server/src/parrot/handlers/scope.py:40` — `class RequestScope()`; symbol `sym:packages/ai-parrot-server/src/parrot/handlers/scope.py#RequestScope`.


### Does NOT Exist


- `parrot.catalog` and `ResourceType.CATALOG` are not catalog APIs; do not invent them.

- A named connection registry is not provided. Resolve declared environment variable names only.

- Feature-created files and methods in this task do not exist in the verified baseline; follow the CREATE blocks and producer dependencies.

- `RequestScope.tenants` is not present before FEAT-989; core callers must not import server runtime modules.


## Complexity Contract


```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/datacatalog/caller.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot/tests/datacatalog/test_caller.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/auth/permission.py#PermissionContext",
    "sym:packages/ai-parrot/src/parrot/auth/permission.py#UserSession",
    "sym:packages/ai-parrot/src/parrot/auth/permission.py#to_eval_context",
    "sym:packages/ai-parrot/src/parrot/auth/context.py#_pctx_var",
    "sym:packages/ai-parrot/src/parrot/auth/dataset_guard.py#DatasetPolicyGuard",
    "sym:packages/ai-parrot-server/src/parrot/handlers/scope.py#RequestScope"
  ]
}
```


## Implementation Notes


Use async I/O and existing logging. Preserve existing behavior behind the explicit trusted sentinel; configuration never grants that sentinel. Dependencies are already in the workspace; do not install new libraries. Planning FILL IN markers are permitted here only; completed implementation must contain no placeholders.


## Implementation Blueprint


### Steps (in order)


1. Verify dependency outputs and the anchors below — because code may have moved after decomposition.

2. Apply each declared file block, preserving existing method arguments and return shapes — because callers rely on those contracts.

3. Complete the task-specific scope and acceptance cases — because both successful and denied paths must be observable.

4. Run only the listed validation commands with package PYTHONPATH set for the worktree — because the shared venv points at the main checkout.


### `packages/ai-parrot/src/parrot/datacatalog/caller.py` (CREATE)


Whole-file starting point; complete each FILL IN before implementation completion.

```python
"""Request-local catalog caller and fail-closed clearance."""
from __future__ import annotations
import logging
from collections.abc import Iterable
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any, Protocol, TYPE_CHECKING
from parrot.auth.context import _pctx_var
from parrot.auth.permission import PermissionContext, to_eval_context
from .models import Confidentiality
if TYPE_CHECKING:
    from parrot.handlers.scope import RequestScope

@dataclass(frozen=True)
class CallerScope:
    """Membership set and a narrowing active tenant."""
    user_id: str | None
    tenants: frozenset[str]
    active_tenant: str | None = None
    groups: frozenset[str] = frozenset()
    roles: frozenset[str] = frozenset()
    is_superuser: bool = False
    permission_context: PermissionContext | None = field(default=None, compare=False, hash=False)

    def __post_init__(self) -> None:
        """Normalize collections and reject malformed membership claims."""
        # FILL IN: normalization and retained invalid active tenant, M2.
        raise NotImplementedError

    @property
    def anonymous(self) -> bool:
        """Whether the scope has no authenticated user."""
        return self.user_id is None

    def effective_tenants(self, grant_tenant: str | None = None) -> frozenset[str]:
        """Return membership narrowed by the grant or request active tenant."""
        # FILL IN: M2 active-tenant precedence; never widen membership.
        raise NotImplementedError

    @classmethod
    def from_permission_context(cls, pctx: PermissionContext | None) -> CallerScope:
        """Build from session programs, roles and groups; absent session is anonymous."""
        # FILL IN: M2 principal-as-tenant exclusion and malformed-claim handling.
        raise NotImplementedError

    @classmethod
    def from_request_scope(cls, scope: RequestScope, pctx: PermissionContext | None = None) -> CallerScope:
        """Adapt the FEAT-989 scope without importing the server at runtime."""
        return cls(scope.user_id, scope.tenants, scope.tenant, scope.groups,
                   is_superuser=scope.is_superuser, permission_context=pctx)

    @classmethod
    def anonymous_caller(cls, tenants: Iterable[str] = ()) -> CallerScope:
        """Use only configured tenant membership for an anonymous caller."""
        return cls(None, frozenset(tenants))

_caller: ContextVar[CallerScope | None] = ContextVar("catalog_caller", default=None)
def bind_caller(pctx: PermissionContext | None) -> None:
    """Replace caller state on every tool call, including anonymous calls."""
    _caller.set(CallerScope.from_permission_context(pctx))
def current_caller(anonymous_tenants: Iterable[str] = ()) -> CallerScope:
    """Resolve bound caller, permission ContextVar, then configured anonymous scope."""
    # FILL IN: M2 precedence; preserve configured tenants for anonymous calls.
    raise NotImplementedError

class ClearanceResolver(Protocol):
    async def clearance(self, caller: CallerScope) -> Confidentiality:
        """Return the caller's highest allowed confidentiality level."""
        ...
class PbacClearanceResolver:
    """Use the shared evaluator, returning PUBLIC on every failure."""
    def __init__(self, evaluator: Any) -> None:
        self._evaluator = evaluator
        self.logger = logging.getLogger(__name__)
    async def clearance(self, caller: CallerScope) -> Confidentiality:
        """Check datasource catalog resources from highest clearance down."""
        # FILL IN: lazy navigator-auth imports, to_eval_context and M2 fail-closed checks.
        raise NotImplementedError
```

**Why**: This creates the declared module/test boundary without adding another public abstraction.


### `packages/ai-parrot/tests/datacatalog/test_caller.py` (CREATE)


Whole-file starting point; complete each FILL IN before implementation completion.

```python
"""Focused FEAT-988 acceptance tests; use local fixtures and recording I/O fakes."""
import pytest
from unittest.mock import AsyncMock, MagicMock
from parrot.datacatalog.caller import CallerScope, PbacClearanceResolver, bind_caller, current_caller
from parrot.auth.permission import PermissionContext, UserSession

@pytest.mark.asyncio
async def test_caller_from_permission_context() -> None:
    """Exercise the same-named spec case and its denial/error boundaries."""
    # FILL IN: arrange local fixtures, call real boundary, assert values and denied I/O.
    raise NotImplementedError

@pytest.mark.asyncio
async def test_effective_tenants_active_only_narrows() -> None:
    """Exercise the same-named spec case and its denial/error boundaries."""
    # FILL IN: arrange local fixtures, call real boundary, assert values and denied I/O.
    raise NotImplementedError

@pytest.mark.asyncio
async def test_current_caller_fallbacks() -> None:
    """Exercise the same-named spec case and its denial/error boundaries."""
    # FILL IN: arrange local fixtures, call real boundary, assert values and denied I/O.
    raise NotImplementedError

@pytest.mark.asyncio
async def test_pbac_clearance_levels_and_fail_closed() -> None:
    """Exercise the same-named spec case and its denial/error boundaries."""
    # FILL IN: arrange local fixtures, call real boundary, assert values and denied I/O.
    raise NotImplementedError
```

**Why**: This creates the declared module/test boundary without adding another public abstraction.


### FILL IN checklist


- [ ] `packages/ai-parrot/src/parrot/datacatalog/caller.py` — complete the scoped behavior and edge cases described above; bounded by this task’s acceptance criteria.

- [ ] `packages/ai-parrot/tests/datacatalog/test_caller.py` — complete the scoped behavior and edge cases described above; bounded by this task’s acceptance criteria.


## Acceptance Criteria


- [ ] AC 4–7: programs membership, principal-as-tenant rejection, active tenant narrowing and PUBLIC failure behavior.

- [ ] Normalize sets; reject string collections and non-string members; test independent concurrent contexts.

- [ ] Check datasource:read on datasource:catalog:<level> from restricted down; never use dataset resources.


## Validation Commands


- `pytest packages/ai-parrot/tests/datacatalog/test_caller.py -q`


## Test Specification


Use the blueprint cases and the acceptance matrix above. Record denied backend calls, not only returned text. Use local fixtures; preserve existing regression assertions. For policy tests, load the actual sample through the installed evaluator. Test logs belong in artifacts/logs/.


## Agent Instructions


1. Provision the feature worktree with `parrot sdd worktree ensure`; implement only the files in this task.

2. Verify all Depends-on tasks are done and any explicit external prerequisite is present.

3. Recheck Codebase Contract and anchor counts before editing; refresh the task contract if dependencies changed a file.

4. Use black (120 columns), ruff and the listed validation commands; preserve unrelated changes.

5. Commit implementation and task state; finalize through `parrot sdd task finalize` with real TaskCompletionEvidence and the implementation HEAD. Do not manually move the task or fabricate completion evidence.


## Completion Note



- Task: TASK-6219
- Feature: data-catalog
- Implementation SHA: 3b80a38b552626342474232cc6a86a159e7b7a94
- Closed at (UTC): 2026-12-08T02:42:10+00:00
- Fix commits: 3b80a38b552626342474232cc6a86a159e7b7a94

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 451.4s · Tokens: n/a · feedback coder-feedback:a35b84bce17a2d556ae96f0e (configured anonymous tenants fix; 23 passed) |
