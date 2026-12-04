# TASK-6006: Actual Redis concurrency and cross-transport integration evidence

**Feature**: FEAT-953 — AgentTalk HTTP and WebSocket Rate Limiting
**Spec**: `sdd/specs/agent-talk-ratelimit.spec.md`
**Status**: pending
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6004, TASK-6005
**Assigned-to**: unassigned

## Context

Implements the M1-owned actual-Redis evidence file from spec §4. This task waits for both transports because it proves their combined quota, not just the Redis wrapper.

## Scope

**Ladder**: R7 · M1 evidence slice · reuses Redis lifecycle (packages/ai-parrot-server/src/parrot/manager/manager.py:1773) and scope (packages/ai-parrot-server/src/parrot/handlers/scope.py:145); gap N1 · AC2–AC5/AC9 · M1 estimate 250 non-test LOC; this task adds 0 runtime LOC.

Create only the declared Redis integration file. Prove Lua behavior with independent clients and real HTTP/WS applications. Provision a dedicated Redis externally via PARROT_TEST_REDIS_URL; never skip missing durability evidence or flush shared data.

**NOT in scope**: other tasks' deliverables, new runtime APIs/files/dependencies, per-agent overrides,
in-memory fallback, provider token budgets, or a new authentication implementation.

**Parallelism**: TASK-6004 supplies the guarded AgentTalk.post behavior and TASK-6005 supplies guarded StreamHandler WebSocket/installation behavior. Their transitive TASK-6003 dependency supplies the limiter. Own test file only; unique Redis principal keys and separate clients avoid shared-state exclusivity.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/tests/integration/test_agent_rate_limit_redis.py` | CREATE | Actual Redis atomicity, TTL, replay and two-app HTTP/WS tests |

## Codebase Contract (Anti-Hallucination)

Verified authoring base: `84a1816174a170da3d996f655ff08804c95e3ab4`. Dependency-created symbols are explicitly marked;
they do not exist on this base and must be checked after their producer lands.

### Verified Imports

```python
from __future__ import annotations
import asyncio
import os
import uuid
from collections.abc import AsyncIterator
from typing import Any
from unittest.mock import AsyncMock
import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
from redis.asyncio import Redis  # installed import verified; existing client stack, no dependency addition
from parrot.handlers.agent import AgentTalk  # agent.py:139; TASK-6004 integrates admission
from parrot.handlers.stream import StreamHandler  # stream.py:66; TASK-6005 integrates admission
from parrot.handlers.agent_rate_limit import (
    AgentTalkRateLimitConfig, AgentTalkPrincipal, AgentTalkRateLimiter, install_agent_talk_rate_limit,
)  # dependency-created by TASK-6003
```

Standard-library imports are runtime facilities. Pydantic validators/configuration,
aiohttp test utilities and redis.asyncio imports were checked in the installed environment.
No packages may be installed by this task. Relative new-module imports below refer to the
same dependency-created public symbols named here, not pre-existing exports.

### Existing Signatures to Use

- `packages/ai-parrot-server/src/parrot/handlers/agent.py:1586`: real `AgentTalk.post(self)` entry, guarded by TASK-6004; do not replace the entry with a fake guard-only endpoint.
- `packages/ai-parrot-server/src/parrot/handlers/stream.py:484`: `StreamHandler.configure_routes(self, app: web.Application)` mounts `/bots/{bot_id}/stream/ws`, guarded by TASK-6005.
- `packages/ai-parrot-server/src/parrot/manager/manager.py:1792`: existing redis.asyncio client usage; independent tests own their clients and may close those clients only.
- `packages/ai-parrot-server/tests/handlers/test_stream_cli_roundtrip.py:54`: real aiohttp TestServer + stub bot manager fixture pattern.
- TASK-6003 supplies `AgentTalkRateLimiter(redis, config)` and `async acquire(principal) -> AgentTalkRateLimitDecision`; API fixed by spec M1.

### Does NOT Exist

- No test_agent_rate_limit_redis.py or fixture for this quota exists on the authoring base.
- A fake eval implementation is not proof of Redis atomicity.
- No FLUSHDB, new conftest.py, installed Redis service, or new public runtime hook is authorized.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-server/tests/integration/test_agent_rate_limit_redis.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk.post",
    "sym:packages/ai-parrot-server/src/parrot/handlers/stream.py#StreamHandler.configure_routes",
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

1. Create function-scoped dedicated-service fixtures from PARROT_TEST_REDIS_URL — why: proof must use actual Redis and cannot depend on developer production state. Fail clearly when absent; never log URL credentials.
2. Create independent clients/pools and random synthetic principals; track only owned keys for cleanup — why: tests must be parallel-safe without clearing other runs.
3. Race more than N admissions using two limiter instances and assert exactly N allowed — why: event-loop locks or split read/write counters cannot satisfy cross-worker safety.
4. Exercise the original Lua using captured script/key/args against Redis for replay/boundaries — why: copying the algorithm into tests would only test a duplicate. Seed clearly expired/active scores with Redis TIME and assert PTTL bounds, no denial refresh and same-member replay.
5. Mount real AgentTalk and real StreamHandler in two aiohttp apps with trusted synthetic auth/scopes and stub agents — why: the guarantee includes auth-to-quota identity and transport switching. Stub expensive downstream work, not the admission boundary.
6. Verify isolation/reconnect/forged payloads and backend error recovery — why: the quota key and failure policy must remain effective across ingress paths.

### `packages/ai-parrot-server/tests/integration/test_agent_rate_limit_redis.py` (CREATE)

```python
"""Actual Redis and real ingress evidence for FEAT-953; no live LLM calls."""
from __future__ import annotations
import asyncio
import os
import uuid
from collections.abc import AsyncIterator
from typing import Any
from unittest.mock import AsyncMock
import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
from redis.asyncio import Redis
from parrot.handlers.agent import AgentTalk
from parrot.handlers.stream import StreamHandler
from parrot.handlers.agent_rate_limit import (
    AgentTalkRateLimitConfig, AgentTalkPrincipal, AgentTalkRateLimiter, install_agent_talk_rate_limit,
)

@pytest.fixture
async def redis_clients() -> AsyncIterator[tuple[Redis, Redis]]:
    """Own two independent clients to explicit test Redis; clean owned keys only."""
    # FILL IN: URL required, bounded connectivity probe, safe cleanup/close; spec §4 fixtures.

@pytest.mark.asyncio
async def test_redis_concurrent_admission_is_shared(redis_clients: tuple[Redis, Redis]) -> None:
    """Two independent limiter instances admit exactly N of more than N concurrent calls."""
    # FILL IN: gather concurrent requests; assert shared cardinality/capacity and identity isolation.

@pytest.mark.asyncio
async def test_redis_rolling_window_ttl_and_replay(redis_clients: tuple[Redis, Redis]) -> None:
    """Execute original Lua and verify cutoff, TTL, retry delay and UUID replay semantics."""
    # FILL IN: capture actual eval script/args, seeded timestamps, no client-clock algorithm duplicate.

@pytest.mark.asyncio
async def test_http_and_websocket_share_quota_across_apps(redis_clients: tuple[Redis, Redis]) -> None:
    """Real ingress on two apps consumes one canonical principal budget."""
    # FILL IN: real AgentTalk/StreamHandler, trusted auth, fake agents; swap transports/agents/session IDs.

@pytest.mark.asyncio
async def test_backend_failure_blocks_work_and_recovery_retains_quota(redis_clients: tuple[Redis, Redis]) -> None:
    """Injected client failure never dispatches, and restored client still sees consumed slots."""
    # FILL IN: do not stop the shared Redis service; replace only this test's client handle.
```

**Why**: Service fixtures and original-script execution prove the stated distributed behavior; no production API/test-clock injection is needed.


### FILL IN checklist

- [ ] Require explicit test Redis and isolate keys/client ownership.
- [ ] Prove N-capacity race, key isolation, cutoff, TTL and replay with actual Lua.
- [ ] Exercise actual HTTP + WS guarded entries across app instances.
- [ ] Prove fail-closed dispatch and recovery without flushing/restarting shared services.

## Acceptance Criteria

- [ ] AC2/AC4: actual Redis admits exactly N under concurrent independent clients and no extra entry on in-window EVAL replay.
- [ ] Cutoff/expiry, no denied TTL refresh, retry delay and unique same-timestamp members verified.
- [ ] AC3/AC6/AC7: real HTTP and WS share quota across app instances, agents/connections and reconnects; forged payload identities cannot evade it.
- [ ] AC5: failed Redis admission dispatches no work, and recovery preserves existing quota.
- [ ] Missing PARROT_TEST_REDIS_URL fails clearly rather than skips; no production keys or pool lifecycles touched.
- [ ] Focused integration suite passes with explicit service and no real LLM/provider calls.

## Validation Commands

- `pytest packages/ai-parrot-server/tests/integration/test_agent_rate_limit_redis.py -q`

## Test Specification

Run with PARROT_TEST_REDIS_URL exported for an isolated test service. Use small per-test quotas, independent async clients, bounded awaits, trusted synthetic identities and fixed fake-agent output. The original Lua is the system under test; capture eval arguments via a delegating client spy if direct replay is needed.

## Agent Instructions

1. Use `$sdd-start` to provision the FEAT-953 feature worktree; never implement on dev.
2. Read `sdd/specs/agent-talk-ratelimit.spec.md` and verify dependency completion in `sdd/tasks/index/agent-talk-ratelimit.json`.
3. Reverify each source/import anchor, and dependency-created contracts after those tasks land.
4. Implement only this task's declared files from its blueprint and complete the FILL IN checklist.
5. Run its narrow Validation Commands and configured formatting/lint checks. Store evidence under artifacts/logs/FEAT-953/.
6. Commit only scoped implementation files. Complete through `parrot sdd task finalize` with real TaskCompletionEvidence and the exact implementation HEAD.
7. Let finalization own the Completion Note, active-to-completed move and SDD state; do not manually mark completion or use legacy task-close commands.


## Completion Note

BLOCKED (not done) — execution 5bd40999-46d6-4abd-817c-c52060c5f6bc.

- The test file is delivered but NOT merged: branch
  `feat-FEAT-953-agent-talk-ratelimit--TASK-6006-a3-5bd4099946d64abd817cc52060c5f6bc` (head `94fb72d0bc`).
- Task-tier validation failed after 3 attempts (gpt-5.6-terra x2, gpt-5.6-sol x1): the 4 tests fail at fixture setup
  with `PARROT_TEST_REDIS_URL is required for actual Redis rate-limit evidence`. No test Redis was provided.
- Orchestrator smoke run with an in-memory EVAL stand-in: the two ingress tests (HTTP/WebSocket shared quota;
  backend failure and recovery) pass. The two Lua tests (concurrency; window/TTL/replay) have never executed.
  AC9 and the actual-Redis parts of AC2/AC4 are unproven.
- To unblock: export `PARROT_TEST_REDIS_URL` for a dedicated test Redis in the environment that launches the worker
  (the validation process must inherit it) and re-run `parrot sdd launch worker FEAT-953`.
