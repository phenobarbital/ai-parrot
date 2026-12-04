# TASK-6003: Shared Redis quota, configuration and trusted principal

**Feature**: FEAT-953 — AgentTalk HTTP and WebSocket Rate Limiting
**Spec**: `sdd/specs/agent-talk-ratelimit.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: none
**Assigned-to**: unassigned

## Context

Implements spec §3 M1 runtime and unit-test slice. The single admission API is consumed by both transport tasks. Redis integration evidence and documentation are separate deliverables.

## Scope

**Ladder**: R7 · M1 · reuses shared Redis (packages/ai-parrot-server/src/parrot/manager/manager.py:1773), scope (packages/ai-parrot-server/src/parrot/handlers/scope.py:145), Pydantic (packages/ai-parrot/pyproject.toml:54); gap N1 · G1–G5, AC1–AC5/AC8–AC10 · est. 250 non-test LOC for M1, this task owns its runtime slice.

Implement exactly the seven public declarations in M1: three models, one limiter class, installer, principal resolver and enforcement guard. Implement spec §2 env/lifecycle, trusted scope/JWT identity, Redis rolling-window script, one-second timeout, safe error responses and disabled fast path. Add deterministic unit tests; do not create the integration test or wiki page here.

**NOT in scope**: other tasks' deliverables, new runtime APIs/files/dependencies, per-agent overrides,
in-memory fallback, provider token budgets, or a new authentication implementation.

**Parallelism**: No dependencies: creates agent_rate_limit.py and its unit suite using existing scope/session helpers and the borrowed Redis client. Declared files only; no shared pool lifecycle or external mutations.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/agent_rate_limit.py` | CREATE | M1 runtime module |
| `packages/ai-parrot-server/tests/unit/test_agent_rate_limit.py` | CREATE | M1 unit behavior tests; preserve module docstring for documentation task |

## Codebase Contract (Anti-Hallucination)

Verified authoring base: `84a1816174a170da3d996f655ff08804c95e3ab4`. Dependency-created symbols are explicitly marked;
they do not exist on this base and must be checked after their producer lands.

### Verified Imports

```python
from __future__ import annotations
import asyncio
import hashlib
import json
import logging
import os
import uuid
from typing import Any
from unittest.mock import AsyncMock
import pytest
from aiohttp import web  # handlers/agent.py:18
from aiohttp.test_utils import make_mocked_request  # installed aiohttp import verified
from navigator_session import get_session  # handlers/agent.py:24; voice_ws.py:105
from pydantic import BaseModel, ConfigDict, Field, field_validator  # installed imports verified; core manifest:54
from parrot.auth.session_identity import resolve_user_id  # core auth/session_identity.py:92
from parrot.handlers.scope import get_scope_resolver, has_installed_resolver  # handlers/scope.py:140,145
# The following imports are created by THIS task, not existing on the base:
from parrot.handlers.agent_rate_limit import (
    AgentTalkRateLimitConfig, AgentTalkPrincipal, AgentTalkRateLimitDecision,
    AgentTalkRateLimiter, install_agent_talk_rate_limit,
    resolve_agent_talk_principal, enforce_agent_talk_rate_limit,
)
```

Standard-library imports are runtime facilities. Pydantic validators/configuration,
aiohttp test utilities and redis.asyncio imports were checked in the installed environment.
No packages may be installed by this task. Relative new-module imports below refer to the
same dependency-created public symbols named here, not pre-existing exports.

### Existing Signatures to Use

- `packages/ai-parrot-server/src/parrot/handlers/scope.py:145`: `get_scope_resolver(app: Any) -> ScopeResolver`; its `resolve(request)` returns `RequestScope(user_id, tenant, groups, ...)` (`:40`, `:73`). Installed/legacy/default precedence is already defined.
- `packages/ai-parrot-server/src/parrot/handlers/scope.py:140`: `has_installed_resolver(app: Any) -> bool`.
- `packages/ai-parrot/src/parrot/auth/session_identity.py:92`: `resolve_user_id(request: Any, session: Any = None) -> str | None`; validates presence, normalizes to string but is not a malformed-claim validator.
- `packages/ai-parrot-server/src/parrot/handlers/scope.py:97`: default resolver swallows session exceptions; explicitly load/validate first so failure is not an unscoped bypass.
- `packages/ai-parrot-server/src/parrot/manager/manager.py:1773`: `_register_shared_redis(self) -> None` publishes app['redis']; never close that borrowed client.
- `packages/ai-parrot-server/src/parrot/handlers/voice_ws.py:105`: `await get_session(request, user.raw_payload, new=False)` is the hydration precedent.
- Installed `redis/commands/core.py:5662`: async client awaits `eval(script, numkeys, *keys_and_args)`.


### Does NOT Exist

- N1: no agent_rate_limit module or its seven declarations yet (rg over server src/tests returned no matches).
- No app-wide/in-memory limiter with the accepted distributed policy exists.
- Payload user_id and request conversation IDs are not trusted quota principals.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-server/src/parrot/handlers/agent_rate_limit.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot-server/tests/unit/test_agent_rate_limit.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/handlers/scope.py#get_scope_resolver",
    "sym:packages/ai-parrot-server/src/parrot/handlers/scope.py#has_installed_resolver",
    "sym:packages/ai-parrot-server/src/parrot/handlers/scope.py#RequestScope",
    "sym:packages/ai-parrot-server/src/parrot/handlers/scope.py#ScopeResolver.resolve",
    "sym:packages/ai-parrot/src/parrot/auth/session_identity.py#resolve_user_id",
    "sym:packages/ai-parrot-server/src/parrot/manager/manager.py#BotManager._register_shared_redis"
  ]
}
```

## Implementation Notes

Use the shared activated environment; worktree imports must use
`PYTHONPATH=packages/ai-parrot-server/src:packages/ai-parrot/src`. Never run `uv sync`
in the worktree. Save logs under the primary checkout's `artifacts/logs/FEAT-953/`.
Use async I/O, existing aiohttp/Pydantic/Redis facilities, black and ruff. No dependency
changes or edits outside this task's file table. Preserve other workers' changes.
Blueprint FILL IN markers are planning instructions; remove every one from completed code.
No Delegation Contract is emitted: implementation branches/test bodies remain for the worker.


## Implementation Blueprint

### Steps (in order)

1. Create immutable models and env parsing — why: invalid settings must fail deterministically even when disabled.
2. Resolve trusted principal with custom scope authority, explicit session error detection and validated-token fallback — why: body IDs and silent tenant fallback would bypass quotas. Preserve cancellation and scope HTTP denials.
3. Implement one Redis TIME/ZSET EVAL with canonical hashed tuple key, UUID replay check and one-second bound — why: all workers must admit against the same atomic state. Retried same UUID within window must not add or extend TTL.
4. Install idempotently; enforce disabled/no-entry/enabled/error paths exactly as §2 — why: a missing installer cannot silently defeat opt-in protection.
5. Implement unit matrix in the second block — why: every security/config/backend branch needs observable behavior without requiring live Redis. Leave actual Lua/concurrency proof to integration evidence.

### `packages/ai-parrot-server/src/parrot/handlers/agent_rate_limit.py` (CREATE)

```python
"""Shared, opt-in Redis admission for AgentTalk HTTP and chat WebSocket."""
from __future__ import annotations
import asyncio
import hashlib
import json
import logging
import os
import uuid
from typing import Any
from aiohttp import web
from navigator_session import get_session
from pydantic import BaseModel, ConfigDict, Field, field_validator
from parrot.auth.session_identity import resolve_user_id
from parrot.handlers.scope import get_scope_resolver, has_installed_resolver

logger = logging.getLogger(__name__)
# FILL IN: private Lua script and serialization/env/error helpers; spec §2, AC1–AC5.

class AgentTalkRateLimitConfig(BaseModel):
    """Immutable validated opt-in quota."""
    model_config = ConfigDict(frozen=True, extra="forbid")
    enabled: bool = False
    requests: int = Field(default=60, ge=1, le=10000)
    window_seconds: int = Field(default=60, ge=1, le=86400)
    # FILL IN: before validators reject booleans/fractions and accept decimal env integers.

class AgentTalkPrincipal(BaseModel):
    """Trusted immutable user and optional tenant; reject malformed identity."""
    model_config = ConfigDict(frozen=True, extra="forbid")
    user_id: str
    tenant: str | None
    # FILL IN: nonempty user validation and exact tenant contract; spec AC3/AC8.

class AgentTalkRateLimitDecision(BaseModel):
    """Allowed means retry_after=0; denied means retry_after>=1."""
    model_config = ConfigDict(frozen=True, extra="forbid")
    allowed: bool
    retry_after: int
    # FILL IN: validate backend reply and decision invariants without coercing malformed data.

class AgentTalkRateLimiter:
    """Borrow an async Redis client; never own/close it."""
    def __init__(self, redis: Any, config: AgentTalkRateLimitConfig) -> None:
        """Retain validated policy and the borrowed client."""
        self._redis = redis
        self._config = config
        self.logger = logging.getLogger(__name__)
    async def acquire(self, principal: AgentTalkPrincipal) -> AgentTalkRateLimitDecision:
        """Perform one bounded atomic admission; propagate errors and cancellation."""
        # FILL IN: Redis TIME/ZSET Lua + UUID replay + wait_for(1s); spec AC2/AC4/AC5.

def install_agent_talk_rate_limit(app: web.Application) -> None:
    """Idempotently validate env and install; enabled without Redis fails setup."""
    # FILL IN: app key, frozen settings, disabled None; no Redis I/O; spec AC1.

async def resolve_agent_talk_principal(request: web.Request) -> AgentTalkPrincipal:
    """Resolve trusted scope/JWT; reject missing/conflicting identity and scope outages."""
    # FILL IN: exact §2 precedence, session failure handling and pinned principal; AC3/AC8.

async def enforce_agent_talk_rate_limit(request: web.Request) -> None:
    """No-op when disabled/admitted; raise safe 429/503/401 or preserve scope denials."""
    # FILL IN: missing installation is not bypass; errors/headers per §2; AC1/AC5.
```

**Why**: Keep the API fixed to M1. Branches are bounded by spec §2; private helpers may express those contracts, but no backend abstraction is added.

### `packages/ai-parrot-server/tests/unit/test_agent_rate_limit.py` (CREATE)

```python
"""Behavioral unit coverage for FEAT-953 shared admission."""
from __future__ import annotations
import asyncio
import json
from unittest.mock import AsyncMock
import pytest
from aiohttp import web
from aiohttp.test_utils import make_mocked_request
from parrot.handlers.agent_rate_limit import (
    AgentTalkRateLimitConfig, AgentTalkPrincipal, AgentTalkRateLimitDecision,
    AgentTalkRateLimiter, install_agent_talk_rate_limit,
    resolve_agent_talk_principal, enforce_agent_talk_rate_limit,
)

def test_config_validation(monkeypatch: pytest.MonkeyPatch) -> None:
    """Validate environment/model bounds, booleans, fractions and defaults."""
    # FILL IN: §4 configuration/setup matrix, including frozen models.

@pytest.mark.asyncio
async def test_disabled_has_no_backend_or_identity_io(monkeypatch: pytest.MonkeyPatch) -> None:
    """Disabled policy is backward-compatible even without identity/backend wiring."""
    # FILL IN: fail-on-call spies for Redis/session/scope; absent-key behavior too.

@pytest.mark.asyncio
async def test_trusted_principal_matrix(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify scope precedence, JWT fallback, conflict/malformed IDs and error handling."""
    # FILL IN: AC3/AC8; both token/session failure and absent-session cases.

@pytest.mark.asyncio
async def test_atomic_call_contract_and_rejections(monkeypatch: pytest.MonkeyPatch) -> None:
    """Observe single-key EVAL, hashed identity, unique members and safe error mapping."""
    # FILL IN: key equality/isolation, replay member stability, malformed replies, timeout, cancellation.
```

**Why**: Use fail-on-call spies and explicit response assertions; fake Redis tests do not claim to prove Lua atomicity.


### FILL IN checklist

- [ ] Complete validators/env parser and strict Redis reply validation.
- [ ] Complete exact identity precedence, default/custom session handling and JWT conflict detection.
- [ ] Implement rolling-window Lua with bounded expiry and replay-safe member handling.
- [ ] Cover configuration, missing installation, disabled I/O, safe JSON errors and cancellation.

## Acceptance Criteria

- [ ] Spec AC1–AC5/AC8 are implemented at M1 API level; all seven public signatures match.
- [ ] No body/query identity fallback; tenant None is distinct from named global; malformed signed IDs rejected before string coercion.
- [ ] One awaited Redis operation per enabled admission; no refund/retry/fallback/client close; UUID preserved across underlying command replay.
- [ ] HTTP exceptions expose only fixed errors and proper retry/cache headers; cancellation propagates.
- [ ] Unit tests pass and complete files contain no planning stubs; black/ruff pass.

## Validation Commands

- `pytest packages/ai-parrot-server/tests/unit/test_agent_rate_limit.py -q`

## Test Specification

Cover config bounds/type rejection; immutable models; installer idempotence; disabled/missing installation; session/custom scope errors; JWT-only canonical identity and mixed-credential conflicts; key collision resistance; Redis reply validation/timeouts/cancellation. Actual Redis evidence is not asserted here.

## Agent Instructions

1. Use `$sdd-start` to provision the FEAT-953 feature worktree; never implement on dev.
2. Read `sdd/specs/agent-talk-ratelimit.spec.md` and verify dependency completion in `sdd/tasks/index/agent-talk-ratelimit.json`.
3. Reverify each source/import anchor, and dependency-created contracts after those tasks land.
4. Implement only this task's declared files from its blueprint and complete the FILL IN checklist.
5. Run its narrow Validation Commands and configured formatting/lint checks. Store evidence under artifacts/logs/FEAT-953/.
6. Commit only scoped implementation files. Complete through `parrot sdd task finalize` with real TaskCompletionEvidence and the exact implementation HEAD.
7. Let finalization own the Completion Note, active-to-completed move and SDD state; do not manually mark completion or use legacy task-close commands.


## Completion Note


- Task: TASK-6003
- Feature: agent-talk-ratelimit
- Implementation SHA: 2075b3d2a02efe1dd130cf5ebda797a65e5e0763
- Closed at (UTC): 2026-12-04T00:45:07+00:00
- Fix commits: 2075b3d2a02efe1dd130cf5ebda797a65e5e0763

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| review_fixes | installed-state handling and token claim validation; feedback coder-feedback:16749b1fd7731c2d282c6f44, coder-feedback:1b445b134f923ab21feb33e7; verification: unit file 7 passed |
| seat_summary | Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra · Attempts: 1 · Duration: 434s · Tokens: n/a |
