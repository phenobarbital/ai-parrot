# TASK-6289: Add UserToolkit over the request snapshot

**Feature**: FEAT-999 — Session userdata Layer, UserToolkit and EmployeeToolkit
**Spec**: `sdd/specs/session-userdata-layer.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6287
**Assigned-to**: unassigned

## Context

Implement spec §3 Module 5 for FEAT-999.


## Scope

**Ladder**: R7 · reuses `AbstractToolkit` (`tools/toolkit.py`), `_pre_execute` hook (`toolkit.py:513`), M2, M8. Does NOT Exist `parrot.tools.user_toolkit` (query: `ls packages/ai-parrot/src/parrot/tools/ \| grep -i user`) · est. ~140 LOC

Binding spec row:

| M5: `UserToolkit` | R7 | `AbstractToolkit` (`tools/toolkit.py`), `_pre_execute` hook (`toolkit.py:513`), M2, M8. Does NOT Exist `parrot.tools.user_toolkit` (query: `ls packages/ai-parrot/src/parrot/tools/ \| grep -i user`) | G4, AC9-AC11 | 1 class, 5 tools, 1 hook | ~140 |

Implement five public methods and _pre_execute. Subject identity comes only through the resolver, even with userdata disabled. Return the exact M5 unavailable messages, invalid status for nonpositive depth/levels, and truncated=true when a list exceeds 200. No caller/snapshot on self.

**NOT in scope**: unrelated refactors, new dependencies, new public APIs beyond the spec,
provider client changes, database migrations, or changes outside the file table.

**Parallelism**: `parallel: true`. Consumes SessionProfileResolver, bind_tool_caller and tool_caller from TASK-6287; EmployeeHierarchyService from TASK-6286 is already a transitive prerequisite. Files are disjoint from TASK-6290.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/tools/user_toolkit.py` | CREATE | Expose five separately named self-scoped tools without identity parameters. |
| `packages/ai-parrot/tests/tools/test_user_toolkit.py` | CREATE | self scope, reuse, errors, truncation and generated tool schemas |

## Codebase Contract (Anti-Hallucination)

Verified against `c14e2b5b1b55376f1ecf09827718d2c36d799c36`. Imports supplied by dependencies are explicitly prospective,
not claims that those modules exist on the base branch. Reverify after dependencies land.

### Verified Imports

```python
from typing import Any, ClassVar
from parrot.auth.session_profile import SessionProfileResolver, bind_tool_caller, tool_caller
from parrot.tools.toolkit import AbstractToolkit
import pytest
from unittest.mock import AsyncMock
from parrot.tools.user_toolkit import UserToolkit  # created here
from parrot.auth.userinfo import EmployeeProfile
from parrot.auth.permission import PermissionContext, UserSession
```

Standard-library imports are runtime built-ins; `pydantic` and `asyncdb` are already declared
in `packages/ai-parrot/pyproject.toml:54,137`; pytest is declared in root `pyproject.toml:64`.
Retain existing imports in MODIFY files unless this task explicitly removes their last use.

### Existing Signatures to Use

`toolkit.py:366,513,544,685`: AbstractToolkit.__init__(**kwargs), async _pre_execute(self, tool_name: str, /, **kwargs) -> None, get_tools(), list_tool_names(). `ToolkitTool._execute:180-186` always injects _permission_context, including None. TASK-6287 resolver.resolve(pctx, include_hierarchy=False), .hierarchy, bind_tool_caller(pctx), tool_caller(). TASK-6286 supplies get_superiors/get_colleagues/get_subordinates/get_direct_reports.

Verified symbol IDs:
- `sym:packages/ai-parrot/src/parrot/tools/toolkit.py#AbstractToolkit`
- `sym:packages/ai-parrot/src/parrot/tools/toolkit.py#AbstractToolkit._pre_execute`
- `sym:packages/ai-parrot/src/parrot/auth/userinfo.py#EmployeeProfile`

### Does NOT Exist

- parrot.tools.user_toolkit and UserToolkit do not exist until this task.
- A core TOOL_REGISTRY name for this toolkit is not provided; construct it directly.
- PermissionContext.employee_id does not exist; resolve the profile first.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/tools/user_toolkit.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot/tests/tools/test_user_toolkit.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/tools/toolkit.py#AbstractToolkit",
    "sym:packages/ai-parrot/src/parrot/tools/toolkit.py#AbstractToolkit._pre_execute",
    "sym:packages/ai-parrot/src/parrot/auth/userinfo.py#EmployeeProfile"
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

1. Bind each call via ContextVar — because the toolkit instance serves multiple users.
2. Resolve the profile once and reuse hierarchy service methods — because prompt/tool data must agree.
3. Normalize backend errors and bound lists — because tools must not raise or produce unbounded output.
4. Test generated tool schemas and concurrent calls — because PBAC gates distinct user_* tool names.

### `packages/ai-parrot/src/parrot/tools/user_toolkit.py` (CREATE)



```python
"""Self-scoped employee profile and hierarchy tools (FEAT-999)."""
from typing import Any, ClassVar
from parrot.auth.session_profile import SessionProfileResolver, bind_tool_caller, tool_caller
from parrot.tools.toolkit import AbstractToolkit

class UserToolkit(AbstractToolkit):
    """Information about the authenticated user and their place in the organisation."""
    tool_prefix = "user"
    MAX_RESULTS: ClassVar[int] = 200
    def __init__(self, resolver: SessionProfileResolver | None = None, **kwargs: Any) -> None:
        """Use a supplied request resolver or lazy backend defaults."""
        super().__init__(**kwargs)
        self._resolver = resolver if resolver is not None else SessionProfileResolver()
    async def _pre_execute(self, tool_name: str, /, **kwargs: Any) -> None:
        """Replace the current task's caller for every tool invocation."""
        bind_tool_caller(kwargs.get("_permission_context"))
    async def get_my_profile(self) -> dict:
        """Return the authenticated user's EmployeeProfile as JSON."""
        # FILL IN: resolve(tool_caller()) and model_dump(mode="json"); AC9/10/11.
        raise NotImplementedError
    async def get_my_managers(self, levels: int | None = 1) -> dict:
        """Return managers upwards: one direct manager, None the bounded chain."""
        # FILL IN: validate levels, resolve employee_id, query, cap and serialize; M5.
        raise NotImplementedError
    async def get_my_colleagues(self) -> dict:
        """Return employees sharing the authenticated user's direct manager."""
        # FILL IN: same trusted resolver and hierarchy service; M5 results/errors.
        raise NotImplementedError
    async def get_my_reports(self, depth: int | None = 1) -> dict:
        """Return reports to depth, or the bounded subtree when depth is None."""
        # FILL IN: depth validation, backend query, cap and serialize; M5.
        raise NotImplementedError
    async def get_my_hierarchy(self) -> dict:
        """Return the same manager/director/count summary used by userdata."""
        # FILL IN: resolve(tool_caller(), include_hierarchy=True); AC10/11.
        raise NotImplementedError
```

**Why**: Expose five separately named self-scoped tools without identity parameters.

### `packages/ai-parrot/tests/tools/test_user_toolkit.py` (CREATE)



```python
"""FEAT-999: self scope, reuse, errors, truncation and generated tool schemas."""
import pytest
from unittest.mock import AsyncMock
from parrot.tools.user_toolkit import UserToolkit
from parrot.auth.session_profile import SessionProfileResolver, bind_tool_caller
from parrot.auth.userinfo import EmployeeProfile
from parrot.auth.permission import PermissionContext, UserSession

@pytest.mark.asyncio
async def test_user_toolkit_no_session() -> None:
    """Verify user toolkit no session."""
    # FILL IN: arrange isolated fakes and assert the behavior in Test Specification.
    raise NotImplementedError

@pytest.mark.asyncio
async def test_user_toolkit_reuses_snapshot() -> None:
    """Verify user toolkit reuses snapshot."""
    # FILL IN: arrange isolated fakes and assert the behavior in Test Specification.
    raise NotImplementedError

@pytest.mark.asyncio
async def test_user_toolkit_levels_depth() -> None:
    """Verify user toolkit levels depth."""
    # FILL IN: arrange isolated fakes and assert the behavior in Test Specification.
    raise NotImplementedError
```

**Why**: self scope, reuse, errors, truncation and generated tool schemas

### FILL IN checklist

- [ ] Complete result serialization, validation and fail-soft handling using the M5 exact messages.
- [ ] Complete snapshot/tool-name/schema/concurrency tests.

## Acceptance Criteria

- [ ] AC9/10/11: no tool identity argument; same snapshot as prompt; works without enabling userdata.
- [ ] AC16: user_get_my_profile/user_get_my_managers/user_get_my_colleagues/user_get_my_reports/user_get_my_hierarchy are separate tools.
- [ ] No identity: unavailable/No session user identified; no profile: unavailable/Profile not found.
- [ ] Missing employee_id or hierarchy backend failure: unavailable/Hierarchy not available; never raises.
- [ ] None depth/levels means bounded full traversal, nonpositive values return invalid, results cap at 200 with truncation.
- [ ] Complete every declared file; no unfinished placeholders; changed Python passes black/ruff.

## Validation Commands

- `pytest packages/ai-parrot/tests/tools/test_user_toolkit.py -q`

## Test Specification

Test every method for missing caller/profile and backend error. Bind the real resolver snapshot before calling get_my_profile and assert no second get_profile call. Verify profile JSON identity, summary reuse/enrichment, levels/depth 1/2/None/0/-1, >200 truncation, independent concurrent contexts, clearing caller with None, and exactly five generated user_* tools whose schemas have no identity argument.

## Agent Instructions

1. Use `$sdd-start TASK-6289` and the FEAT-999 feature worktree; do not implement on `dev`.
2. Read the spec, confirm dependencies are done, and reverify the Codebase Contract and anchors.
3. Implement only the declared paths, completing the bounded blueprint gaps.
4. Run the Validation Commands and applicable formatting/lint checks; retain test evidence.
5. Commit scoped implementation changes, then use `parrot sdd task finalize` with real
   TaskCompletionEvidence and the implementation HEAD. The finalizer owns the Completion Note
   and active-to-completed move; do not manually move the task or fabricate verification.

## Completion Note


- Task: TASK-6289
- Feature: session-userdata-layer
- Implementation SHA: cba21d26d63d3c7c082020e66ceb82155a0954f3
- Closed at (UTC): 2026-12-09T17:43:13+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 427.3s · Tokens: n/a |
