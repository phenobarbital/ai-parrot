# TASK-6004: AgentTalk HTTP admission boundary and regression tests

**Feature**: FEAT-953 — AgentTalk HTTP and WebSocket Rate Limiting
**Spec**: `sdd/specs/agent-talk-ratelimit.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (1–2h)
**Depends-on**: TASK-6003
**Assigned-to**: unassigned

## Context

Implements spec §3 M2. Authorized POST attempts must be admitted after PBAC and before upload parsing, continuations or stream preparation.

## Scope

**Ladder**: R7 · M2 · reuses AgentTalk.post (packages/ai-parrot-server/src/parrot/handlers/agent.py:1586); gap N2 · G1/G3–G5, AC3/AC6/AC9 · est. 5 non-test LOC.

Add the one shared guard call/import. Create HTTP behavior tests proving early rejection, one admission on every POST route/mode, normal output compatibility and unchanged GET/PATCH. Do not change conversation identity or lower execution helpers.

**NOT in scope**: other tasks' deliverables, new runtime APIs/files/dependencies, per-agent overrides,
in-memory fallback, provider token budgets, or a new authentication implementation.

**Parallelism**: TASK-6003 supplies enforce_agent_talk_rate_limit from packages/ai-parrot-server/src/parrot/handlers/agent_rate_limit.py. Owns agent.py and its HTTP test file only; independent of WebSocket edits.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | Import and call guard once after PBAC before upload |
| `packages/ai-parrot-server/tests/handlers/test_agenttalk_rate_limit.py` | CREATE | HTTP accounting, rejection ordering and compatibility tests |

## Codebase Contract (Anti-Hallucination)

Verified authoring base: `84a1816174a170da3d996f655ff08804c95e3ab4`. Dependency-created symbols are explicitly marked;
they do not exist on this base and must be checked after their producer lands.

### Verified Imports

```python
from __future__ import annotations
from unittest.mock import AsyncMock, Mock
import pytest
from aiohttp import web
from aiohttp.test_utils import make_mocked_request
from parrot.handlers.agent import AgentTalk  # handlers/agent.py:139
from parrot.handlers.agent_rate_limit import enforce_agent_talk_rate_limit  # TASK-6003, spec M1
# Runtime relative import is equivalent to the dependency import above:
from .agent_rate_limit import enforce_agent_talk_rate_limit
```

Standard-library imports are runtime facilities. Pydantic validators/configuration,
aiohttp test utilities and redis.asyncio imports were checked in the installed environment.
No packages may be installed by this task. Relative new-module imports below refer to the
same dependency-created public symbols named here, not pre-existing exports.

### Existing Signatures to Use

- `packages/ai-parrot-server/src/parrot/handlers/agent.py:139`: `AgentTalk(SafeUploadMixin, BaseView)` with `@is_authenticated()` and `@user_session()`.
- `packages/ai-parrot-server/src/parrot/handlers/agent.py:1586`: `async def post(self)`; PBAC return at 1638–1639, handle_upload at 1642, continuation at 1667 and background task at 1681.
- `packages/ai-parrot-server/src/parrot/handlers/agent.py:979`: `_get_user_session` accepts payload user_id; do not use it to identify quota.
- `packages/ai-parrot-server/tests/unit/test_agenttalk_auth_required_stream.py:20` uses object.__new__(AgentTalk) and mock response helpers; reuse its testing style without editing that file.
- TASK-6003 creates `async def enforce_agent_talk_rate_limit(request: web.Request) -> None` (M1 skeleton).

### Does NOT Exist

- N2: no rate_limit/RateLimit match in agent.py on authoring base.
- There is no HTTP-only quota or refund API; use the shared dependency exactly once.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-server/src/parrot/handlers/agent.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/tests/handlers/test_agenttalk_rate_limit.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk",
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk.post",
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._get_user_session"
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

1. Re-count the post anchor, preserve decorators and existing PBAC — why: auth denials must precede quota admission.
2. Import the M1 guard and await it after PBAC success and before handle_upload — why: overload rejection must not parse uploads, resolve agents or create tasks.
3. Test rejected and admitted POST modes, unchanged GET/PATCH and response formats — why: a convenient lower-level insertion would double-charge or miss a branch.

### `packages/ai-parrot-server/src/parrot/handlers/agent.py` (MODIFY)

```python
# Anchor:     async def post(self):
# verified: packages/ai-parrot-server/src/parrot/handlers/agent.py:1586; occurrences: 1 (grep -Fc).
# Add alongside handler imports:
from .agent_rate_limit import enforce_agent_talk_rate_limit

# Inside post(), preserve the existing PBAC guard and attach BEFORE the upload try:
        if pbac_denied is not None:
            return pbac_denied

        await enforce_agent_talk_rate_limit(self.request)
        # Existing try / handle_upload and all downstream code remain in place.
# FILL IN: apply only these edits; bounded by AC6, never add lower-level charges.
```

**Why**: The class-level post method is the common entry for all covered POST attempts; exceptions are raised before stream preparation.

### `packages/ai-parrot-server/tests/handlers/test_agenttalk_rate_limit.py` (CREATE)

```python
"""HTTP admission boundaries for FEAT-953."""
from __future__ import annotations
from unittest.mock import AsyncMock, Mock
import pytest
from aiohttp import web
from aiohttp.test_utils import make_mocked_request
from parrot.handlers.agent import AgentTalk

@pytest.mark.asyncio
async def test_http_rejects_before_upload_or_dispatch(monkeypatch: pytest.MonkeyPatch) -> None:
    """429/503/401 cannot reach upload, agent work, resume, background task or streaming."""
    # FILL IN: parameterize rejection, assert fixed envelope/headers and zero downstream calls.

@pytest.mark.asyncio
async def test_http_post_accounting_and_pbac_order(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every authorized POST attempt is charged once; pre-guard PBAC denial is uncharged."""
    # FILL IN: JSON/multipart/stream/method/background/upload-only/HITL, malformed and unknown bot cases.

@pytest.mark.asyncio
async def test_http_success_and_uncovered_methods_unchanged(monkeypatch: pytest.MonkeyPatch) -> None:
    """Disabled/admitted output is unchanged and GET/PATCH do not consume quota."""
    # FILL IN: safe fake-agent responses, JSON/chunked/trailer compatibility; no live provider.
```

**Why**: Exercise behavior at post(), not a source-string-only assertion or a new mock-only guard path.


### FILL IN checklist

- [ ] Add guard at the exact common entry.
- [ ] Complete rejection ordering and all POST accounting branches.
- [ ] Verify disabled/admitted formats and GET/PATCH behavior.

## Acceptance Criteria

- [ ] AC6: rejection occurs after PBAC but before uploads/tasks/streams and invokes no agent work.
- [ ] All authorized POST modes count once; post-admission failures do not refund.
- [ ] GET/PATCH, decorators, PBAC and successful response formats remain unchanged.
- [ ] Only declared files changed; focused tests and black/ruff pass.

## Validation Commands

- `pytest packages/ai-parrot-server/tests/handlers/test_agenttalk_rate_limit.py -q`

## Test Specification

Use AsyncMock spies at upload/resolution/continuation boundaries. Include streaming rejection before prepare and background rejection before create_task. Test forged body user/tenant/session values against the shared guard; existing wide regression operands are cached at feature level, not copied here.

## Agent Instructions

1. Use `$sdd-start` to provision the FEAT-953 feature worktree; never implement on dev.
2. Read `sdd/specs/agent-talk-ratelimit.spec.md` and verify dependency completion in `sdd/tasks/index/agent-talk-ratelimit.json`.
3. Reverify each source/import anchor, and dependency-created contracts after those tasks land.
4. Implement only this task's declared files from its blueprint and complete the FILL IN checklist.
5. Run its narrow Validation Commands and configured formatting/lint checks. Store evidence under artifacts/logs/FEAT-953/.
6. Commit only scoped implementation files. Complete through `parrot sdd task finalize` with real TaskCompletionEvidence and the exact implementation HEAD.
7. Let finalization own the Completion Note, active-to-completed move and SDD state; do not manually mark completion or use legacy task-close commands.


## Completion Note


- Task: TASK-6004
- Feature: agent-talk-ratelimit
- Implementation SHA: 8b9881c8c65da4ef40121dfab004eaa2779c28e6
- Closed at (UTC): 2026-12-04T00:57:01+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra · Attempts: 1 · Duration: 345s · Tokens: n/a |
| task_commit | fdbd02d902 (merged by 13d8adbb84) |
