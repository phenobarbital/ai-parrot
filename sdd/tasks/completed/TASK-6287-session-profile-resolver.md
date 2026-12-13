# TASK-6287: Resolve and render trusted request-scoped profiles

**Feature**: FEAT-999 — Session userdata Layer, UserToolkit and EmployeeToolkit
**Spec**: `sdd/specs/session-userdata-layer.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6284, TASK-6286
**Assigned-to**: unassigned

## Context

Implement spec §3 Module 2 for FEAT-999.


## Scope

**Ladder**: R7 · reuses `UserInfoService.get_profile` (`userinfo.py:149`), M8, `ambient_permission_context` (`tools/ambient_context.py:32`), `current_context` (`utils/helpers.py:62`), `resolve_user_id` (`auth/session_identity.py:92`), `html.escape` (stdlib). Nothing covers a request-scoped profile snapshot: Does NOT Exist `parrot.auth.session_profile` (query: `grep -rn "SessionProfile\|session_profile" packages/ai-parrot/src/parrot/`) · est. ~210 LOC

Binding spec row:

| M2: Session profile resolver | R7 | `UserInfoService.get_profile` (`userinfo.py:149`), M8, `ambient_permission_context` (`tools/ambient_context.py:32`), `current_context` (`utils/helpers.py:62`), `resolve_user_id` (`auth/session_identity.py:92`), `html.escape` (stdlib). Nothing covers a request-scoped profile snapshot: Does NOT Exist `parrot.auth.session_profile` (query: `grep -rn "SessionProfile\|session_profile" packages/ai-parrot/src/parrot/`) | G1, G2, G3, AC1-AC7 | 3 models, 1 resolver, 5 functions | ~210 |

Implement M2 models, resolver and five functions. Keep the module snapshot and tool caller in ContextVars; never store identity/profile on service, bot or toolkit instances. Add M2/M8 lazy exports in one task.

**NOT in scope**: unrelated refactors, new dependencies, new public APIs beyond the spec,
provider client changes, database migrations, or changes outside the file table.

**Parallelism**: `parallel: true`. Consumes EmployeeProfile.employee_id from TASK-6284 and EmployeeRecord/EmployeeHierarchyService from TASK-6286. Sole writer of auth/__init__.py exports for both M2 and M8.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/auth/session_profile.py` | CREATE | Keep trusted identity and profile/hierarchy snapshots in task-local state. |
| `packages/ai-parrot/src/parrot/auth/__init__.py` | MODIFY | Expose M2 and M8 through the existing lazy export map. |
| `packages/ai-parrot/tests/auth/test_session_profile.py` | CREATE | trusted identity, context isolation, snapshot reuse and escaped rendering |

## Codebase Contract (Anti-Hallucination)

Verified against `c14e2b5b1b55376f1ecf09827718d2c36d799c36`. Imports supplied by dependencies are explicitly prospective,
not claims that those modules exist on the base branch. Reverify after dependencies land.

### Verified Imports

```python
import asyncio
import html
import logging
from contextvars import ContextVar
from pydantic import BaseModel, ConfigDict, field_validator
from parrot.auth.permission import PermissionContext
from parrot.auth.userinfo import EmployeeProfile, UserInfoService
from parrot.auth.hierarchy import EmployeeRecord, EmployeeHierarchyService
from parrot.auth.session_identity import resolve_user_id
from parrot.tools.ambient_context import ambient_permission_context
from parrot.utils.helpers import current_context
import pytest
from unittest.mock import AsyncMock
from parrot.auth.permission import UserSession
from parrot.auth.session_profile import SessionProfileResolver, UserdataConfig, render_userdata  # created here
```

Standard-library imports are runtime built-ins; `pydantic` and `asyncdb` are already declared
in `packages/ai-parrot/pyproject.toml:54,137`; pytest is declared in root `pyproject.toml:64`.
Retain existing imports in MODIFY files unless this task explicitly removes their last use.

### Existing Signatures to Use

`userinfo.py:149`: await get_profile(user_id); employee_id added by TASK-6284. `permission.py:139,149`: pctx.user_id -> str, pctx.roles -> frozenset[str]. `session_identity.py:92`: resolve_user_id(request, session=None) -> str | None. `ambient_context.py:32`: ambient_permission_context() -> Any. `helpers.py:62`: current_context() -> Optional[RequestContext]; request may be None. `auth/__init__.py:31-43,81-98`: string module map and __all__; no eager import. TASK-6286 provides get_superiors(eid, levels=2), get_colleagues(eid), get_direct_reports(eid).

Verified symbol IDs:
- `sym:packages/ai-parrot/src/parrot/auth/userinfo.py#UserInfoService.get_profile`
- `sym:packages/ai-parrot/src/parrot/auth/userinfo.py#EmployeeProfile`
- `sym:packages/ai-parrot/src/parrot/auth/permission.py#PermissionContext`
- `sym:packages/ai-parrot/src/parrot/auth/session_identity.py#resolve_user_id`
- `sym:packages/ai-parrot/src/parrot/tools/ambient_context.py#ambient_permission_context`
- `sym:packages/ai-parrot/src/parrot/utils/helpers.py#current_context`

### Does NOT Exist

- SessionProfile, UserdataConfig and parrot.auth.session_profile do not exist on the base branch.
- PermissionContext.employee_id does not exist; resolve the profile first.
- RequestContext.user_id is not an authenticated identity source.
- There is no profile-field OutputScrubber API; use the declared allowlist and html.escape.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/auth/session_profile.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot/src/parrot/auth/__init__.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/auth/test_session_profile.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/auth/userinfo.py#UserInfoService.get_profile",
    "sym:packages/ai-parrot/src/parrot/auth/userinfo.py#EmployeeProfile",
    "sym:packages/ai-parrot/src/parrot/auth/permission.py#PermissionContext",
    "sym:packages/ai-parrot/src/parrot/auth/session_identity.py#resolve_user_id",
    "sym:packages/ai-parrot/src/parrot/tools/ambient_context.py#ambient_permission_context",
    "sym:packages/ai-parrot/src/parrot/utils/helpers.py#current_context"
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

1. Implement coercion and trusted resolution — because untrusted ask kwargs must never select a profile.
2. Implement snapshot reuse/enrichment and fail-soft hierarchy gathering — because prompt/tool consumers need one request snapshot.
3. Render allowlisted fields and escape every value — because profile strings can contain XML delimiters.
4. Add lazy exports and isolation/failure tests — because public imports and concurrent requests must remain safe.

### `packages/ai-parrot/src/parrot/auth/session_profile.py` (CREATE)



```python
"""Trusted request-scoped profiles and escaped userdata rendering (FEAT-999)."""
import asyncio
import html
import logging
from contextvars import ContextVar
from pydantic import BaseModel, ConfigDict, field_validator
from parrot.auth.permission import PermissionContext
from parrot.auth.userinfo import EmployeeProfile, UserInfoService
from parrot.auth.hierarchy import EmployeeRecord, EmployeeHierarchyService
from parrot.auth.session_identity import resolve_user_id
from parrot.tools.ambient_context import ambient_permission_context
from parrot.utils.helpers import current_context
DEFAULT_USERDATA_FIELDS: tuple[str, ...] = (
    "display_name", "email", "title", "job_code", "department_code", "worker_type",
)
class UserdataConfig(BaseModel):
    """Validated opt-in userdata configuration; disabled by default."""
    model_config = ConfigDict(frozen=True, extra="forbid")
    enabled: bool = False
    fields: tuple[str, ...] = DEFAULT_USERDATA_FIELDS
    hierarchy: bool = False
    @classmethod
    def coerce(cls, value: "UserdataConfig | dict | bool | None") -> "UserdataConfig":
        """Normalize configuration, rejecting unknown keys and profile field names."""
        # FILL IN: exact coercion and fields validator, per M2; raise ValidationError.
        raise NotImplementedError
class HierarchySummary(BaseModel):
    """Manager, director and peer/report counts for the authenticated subject."""
    model_config = ConfigDict(frozen=True)
    manager: EmployeeRecord | None = None
    director: EmployeeRecord | None = None
    colleagues_count: int = 0
    direct_reports_count: int = 0
class SessionProfile(BaseModel):
    """Request snapshot shared by prompt rendering and tool calls."""
    model_config = ConfigDict(frozen=True)
    user_id: str
    profile: EmployeeProfile
    hierarchy: HierarchySummary | None = None
_snapshot: ContextVar[SessionProfile | None] = ContextVar("parrot_session_profile", default=None)
_caller: ContextVar[PermissionContext | None] = ContextVar("parrot_tool_caller", default=None)
def resolve_session_user_id(permission_context: PermissionContext | None = None) -> str | None:
    """Resolve explicit context, ambient context, then authenticated bound request."""
    # FILL IN: first trusted identity only; never RequestContext.user_id or request input; AC1.
    raise NotImplementedError
def current_session_profile(user_id: str) -> SessionProfile | None:
    """Return this task's snapshot only when its subject equals user_id."""
    snapshot = _snapshot.get()
    return snapshot if snapshot is not None and snapshot.user_id == user_id else None
def bind_tool_caller(permission_context: PermissionContext | None) -> None:
    """Replace this task's tool caller, including with None."""
    _caller.set(permission_context)
def tool_caller() -> PermissionContext | None:
    """Return the tool caller bound in this task."""
    return _caller.get()
class SessionProfileResolver:
    """Own backend handles only; keep every user's snapshot in task context."""
    def __init__(self, userinfo: UserInfoService | None = None,
                 hierarchy: EmployeeHierarchyService | None = None) -> None:
        """Use injected services or lazy defaults without loading user data."""
        self.logger = logging.getLogger(__name__)
        self._userinfo = userinfo if userinfo is not None else UserInfoService()
        self._hierarchy = hierarchy
    @property
    def hierarchy(self) -> EmployeeHierarchyService:
        """Construct the hierarchy service only on its first use."""
        if self._hierarchy is None:
            self._hierarchy = EmployeeHierarchyService()
        return self._hierarchy
    async def resolve(self, permission_context: PermissionContext | None = None, *,
                      include_hierarchy: bool = False) -> SessionProfile | None:
        """Reuse a matching sufficient snapshot; resolve or enrich it fail-soft otherwise."""
        # FILL IN: trusted uid, snapshot, asyncio.gather, logging and fallback; AC1/4/6/7/10.
        raise NotImplementedError
def render_userdata(snapshot: SessionProfile, config: UserdataConfig) -> str:
    """Render configured fields in order and hierarchy lines with html.escape values."""
    # FILL IN: skip empty values; render zero counts; return empty if nothing remains; AC5/6.
    raise NotImplementedError
```

**Why**: Keep trusted identity and profile/hierarchy snapshots in task-local state.

### `packages/ai-parrot/src/parrot/auth/__init__.py` (MODIFY)

Anchor `    "UserInfoService": "parrot.auth.userinfo",` — occurrences: 1; verified at `packages/ai-parrot/src/parrot/auth/__init__.py:43` (literal line search; re-check before editing).

Anchor `    "UserInfoService",` — occurrences: 1; verified at `packages/ai-parrot/src/parrot/auth/__init__.py:98` (literal line search; re-check before editing).

```python
# AFTER the UserInfoService entry in _LAZY_ATTRS, insert:
"UserdataConfig": "parrot.auth.session_profile",
"HierarchySummary": "parrot.auth.session_profile",
"SessionProfile": "parrot.auth.session_profile",
"SessionProfileResolver": "parrot.auth.session_profile",
"resolve_session_user_id": "parrot.auth.session_profile",
"current_session_profile": "parrot.auth.session_profile",
"bind_tool_caller": "parrot.auth.session_profile",
"tool_caller": "parrot.auth.session_profile",
"render_userdata": "parrot.auth.session_profile",
"EmployeeRecord": "parrot.auth.hierarchy",
"EmployeeHierarchyService": "parrot.auth.hierarchy",
# AFTER UserInfoService in __all__, insert the same names:
"UserdataConfig",
"HierarchySummary",
"SessionProfile",
"SessionProfileResolver",
"resolve_session_user_id",
"current_session_profile",
"bind_tool_caller",
"tool_caller",
"render_userdata",
"EmployeeRecord",
"EmployeeHierarchyService",
```

**Why**: Expose M2 and M8 through the existing lazy export map.

### `packages/ai-parrot/tests/auth/test_session_profile.py` (CREATE)



```python
"""FEAT-999: trusted identity, context isolation, snapshot reuse and escaped rendering."""
import pytest
import asyncio
from unittest.mock import AsyncMock
from parrot.auth.session_profile import SessionProfileResolver, UserdataConfig, render_userdata
from parrot.auth.userinfo import EmployeeProfile, UserInfoService
from parrot.auth.permission import PermissionContext, UserSession

def test_userdata_config_coerce() -> None:
    """Verify userdata config coerce."""
    # FILL IN: arrange isolated fakes and assert the behavior in Test Specification.
    raise NotImplementedError

@pytest.mark.asyncio
async def test_resolve_user_id_order() -> None:
    """Verify resolve user id order."""
    # FILL IN: arrange isolated fakes and assert the behavior in Test Specification.
    raise NotImplementedError

@pytest.mark.asyncio
async def test_snapshot_reused_same_user() -> None:
    """Verify snapshot reused same user."""
    # FILL IN: arrange isolated fakes and assert the behavior in Test Specification.
    raise NotImplementedError

@pytest.mark.asyncio
async def test_snapshot_not_shared_across_users() -> None:
    """Verify snapshot not shared across users."""
    # FILL IN: arrange isolated fakes and assert the behavior in Test Specification.
    raise NotImplementedError

@pytest.mark.asyncio
async def test_snapshot_isolated_between_tasks() -> None:
    """Verify snapshot isolated between tasks."""
    # FILL IN: arrange isolated fakes and assert the behavior in Test Specification.
    raise NotImplementedError

@pytest.mark.asyncio
async def test_resolve_fail_soft() -> None:
    """Verify resolve fail soft."""
    # FILL IN: arrange isolated fakes and assert the behavior in Test Specification.
    raise NotImplementedError

@pytest.mark.asyncio
async def test_hierarchy_summary() -> None:
    """Verify hierarchy summary."""
    # FILL IN: arrange isolated fakes and assert the behavior in Test Specification.
    raise NotImplementedError

def test_render_userdata_allowlist_and_escape() -> None:
    """Verify render userdata allowlist and escape."""
    # FILL IN: arrange isolated fakes and assert the behavior in Test Specification.
    raise NotImplementedError

@pytest.mark.asyncio
async def test_profile_bridge_associate_id() -> None:
    """Verify the real profile service maps the hierarchy key with bound user-id SQL."""
    # FILL IN: local fake DB; E100/NULL/absent associate_id, SELECT and parameter assertions; AC2.
    raise NotImplementedError
```

**Why**: trusted identity, context isolation, snapshot reuse and escaped rendering

### Profile bridge regression (same test file)

In `test_session_profile.py`, also exercise the real `UserInfoService.get_profile` with a local fake asyncdb connection, patterned on the existing service tests. Assert E100/NULL/absent associate_id mapping, SELECT inclusion and bound user_id. This validates AC2 without modifying a test file outside the spec §6 Edit Sites.

### FILL IN checklist

- [ ] Finish config validator/coercion, trusted resolution, snapshot/enrichment and rendering.
- [ ] Complete isolated tests with AsyncMock services; do not access a live DB.

## Acceptance Criteria

- [ ] AC1, AC4: explicit pctx precedes ambient then authenticated RequestContext.request; no untrusted fallback.
- [ ] AC5: validated field allowlist, order preserved, empty values skipped, every rendered value escaped.
- [ ] AC6/7: hierarchy is lazy and gathered concurrently; backend errors log warnings and degrade to profile-only/None.
- [ ] AC10: same-user sufficient snapshot reuses the loaded profile; different users never reuse it.
- [ ] bind_tool_caller(None) clears prior caller state; frozen models and lazy exports match the spec.
- [ ] Complete every declared file; no unfinished placeholders; changed Python passes black/ruff.

## Validation Commands

- `pytest packages/ai-parrot/tests/auth/test_session_profile.py -q`

## Test Specification

Use per-test fresh task contexts so snapshots cannot contaminate tests. Exercise explicit/ambient/request ordering, forged ask/user_id/body/query/header inputs, absent identity/profile, concurrent users, same-user cache reuse, hierarchy enrichment without reloading the already-loaded profile, backend exceptions, counts including zero, field validation and closing-tag escaping. Verify clearing tool caller with None and lazy auth exports.

## Agent Instructions

1. Use `$sdd-start TASK-6287` and the FEAT-999 feature worktree; do not implement on `dev`.
2. Read the spec, confirm dependencies are done, and reverify the Codebase Contract and anchors.
3. Implement only the declared paths, completing the bounded blueprint gaps.
4. Run the Validation Commands and applicable formatting/lint checks; retain test evidence.
5. Commit scoped implementation changes, then use `parrot sdd task finalize` with real
   TaskCompletionEvidence and the implementation HEAD. The finalizer owns the Completion Note
   and active-to-completed move; do not manually move the task or fabricate verification.

## Completion Note


- Task: TASK-6287
- Feature: session-userdata-layer
- Implementation SHA: 0c9c74a99fd679452054882f9dcc627a73cd0921
- Closed at (UTC): 2026-12-09T17:32:22+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 · Duration: 349.2s · Tokens: 3180k/16k |
