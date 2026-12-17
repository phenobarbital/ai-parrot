# TASK-6512: AgentTalk turn boundary and Server-Timing header

**Feature**: FEAT-1037 — Agent Turn Performance Metrics
**Spec**: `sdd/specs/agent-turn-performance-metrics.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6511
**Assigned-to**: unassigned

---

## Context

Spec §2 Overview ("For AgentTalk start just before leasing the scoped agent, including queueing and
cold construction") and "New Public Interfaces" (resolved: `Server-Timing` on non-streaming
AgentTalk responses when enabled). The HTTP handler OWNS the recorder (`boundary="agent_talk"`),
so the bot's `measured_turn` (TASK-6511) borrows it and emits nothing itself; the handler emits
through the target bot's `_emit_turn_performance`.

---

## Scope

**Ladder**: R7 · reuses HTTP lease `AgentTalk._run_agent_request` (`handlers/agent.py:2422`) · est. 40 LOC (M2 HTTP share)

- In `AgentTalk._run_agent_request`, when `getattr(agent, "collect_turn_performance", False)`:
  - open `capture_turn_performance(boundary="agent_talk")` BEFORE `_lease_scoped_agent`;
  - time the lease as `scoped_setup_ms` (includes queueing and cold construction);
  - the early 429/503 returns are still measured and finish once (status `failed` for ≥500,
    FILL IN mapping for 429);
  - after the body returns: set `recorder.streaming = response.prepared` (a prepared
    `StreamResponse` already sent its headers), finish, then — only when NOT prepared — set
    `response.headers["Server-Timing"] = server_timing_header(summary)`;
  - emit once via `target._emit_turn_performance(summary)` (target = leased bot or shared agent).
- Disabled: the method behaves exactly as today (no recorder, no header).
- Add `test_turn_scope` HTTP cases + the `test_agenttalk_stream_summary` integration cases.

**NOT in scope**: changing response bodies, SSE frames, error codes or status (spec §2);
catalog timing inside `_post_with_agent` (TASK-6515).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | Own the turn around lease + run; Server-Timing |
| `packages/ai-parrot-server/tests/manager/test_scoped_bot_lifecycle.py` | MODIFY | HTTP turn-scope and stream-summary tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.handlers.agent import AgentTalk  # verified: packages/ai-parrot-server/src/parrot/handlers/agent.py:384
from parrot.bots.abstract import AbstractBot  # verified: packages/ai-parrot/src/parrot/bots/abstract.py:325
from parrot.observability.turn import capture_turn_performance, server_timing_header  # created by TASK-6509
```

### Existing Signatures to Use
```python
# packages/ai-parrot-server/src/parrot/handlers/agent.py
class AgentTalk(SafeUploadMixin, BaseView):   # line 384
    async def _run_agent_request(self, agent: AbstractBot, *, runner: Optional[Callable[[AbstractBot], Awaitable[web.Response]]] = None, **kwargs: Any) -> web.Response:  # line 2422 (anchor '    async def _run_agent_request(' occurrences: 1)
        # body: lease via self._lease_scoped_agent(...) inside try; ScopedBotLimitError -> 429 json_response;
        # ScopedBotBuildError -> 503 json_response; target = entry.bot if entry else agent;
        # try: return await self._run_locked(target, runner=runner, **kwargs) finally: release_scoped_bot(entry)
    async def _run_locked(self, agent, *, runner=None, **kwargs) -> web.Response:  # line 2470
    async def _lease_scoped_agent(self, agent, *, user_id, user_session, is_user_bot) -> "ScopedBotEntry | None":  # line 2495

# TASK-6511 (dependency):
AbstractBot.collect_turn_performance: bool = False
async def AbstractBot._emit_turn_performance(self, performance: TurnPerformanceMetrics) -> None

# aiohttp: web.StreamResponse.prepared -> bool (True once headers were sent); web.Response.headers is mutable before prepare.

# packages/ai-parrot-server/tests/manager/test_scoped_bot_lifecycle.py — stub bot (lines 20-40), fixture stub_bot_factory
async def test_build_order_clone_override_first(stub_bot_factory):  # line 90 (occurrences: 1)
```

### Does NOT Exist
- ~~`Server-Timing`~~ — no handler sets it today (verified `rg -n Server-Timing packages/*/src` → none).
- ~~`AgentTalk._turn_recorder`~~ or any recorder stored on the handler/bot — state lives only in the ContextVar.
- ~~a `stream` flag in `_run_agent_request` kwargs to decide streaming~~ — use `response.prepared` instead.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot-server/src/parrot/handlers/agent.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/tests/manager/test_scoped_bot_lifecycle.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._run_agent_request",
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk"
  ]
}
```

---

## Implementation Blueprint

### Steps (in order)
1. Split `_run_agent_request`: keep the existing body as `_run_agent_request_unmeasured` (private, same signature) and make `_run_agent_request` the measuring wrapper — *why*: the disabled path calls the original body unchanged (AC1) and the diff stays reviewable.
2. Time the lease into `scoped_setup_ms` — *why*: spec "include cold setup once, even before the bot exists".
3. Set the header only for unprepared responses — *why*: a streaming response already sent headers.
4. Tests — *why*: `test_turn_scope` HTTP part and `test_agenttalk_stream_summary`.

### `packages/ai-parrot-server/src/parrot/handlers/agent.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF '    async def _run_agent_request(' agent.py) — line 2422
# RENAME the existing method to `_run_agent_request_unmeasured` (body unchanged), then insert ABOVE it:
    async def _run_agent_request(
        self,
        agent: AbstractBot,
        *,
        runner: Optional[Callable[[AbstractBot], Awaitable[web.Response]]] = None,
        **kwargs: Any,
    ) -> web.Response:
        """Run one request, measuring the whole turn when the agent opts in (FEAT-1037).

        Disabled agents take the unmeasured path unchanged. Enabled ones own one recorder from just
        before the lease to the terminal response; non-streaming responses get a Server-Timing header.
        """
        if not getattr(agent, "collect_turn_performance", False):
            return await self._run_agent_request_unmeasured(agent, runner=runner, **kwargs)
        from parrot.observability.turn import capture_turn_performance, server_timing_header

        response: Optional[web.StreamResponse] = None
        recorder = None
        try:
            with capture_turn_performance(boundary="agent_talk", streaming=False) as recorder:
                response = await self._run_agent_request_unmeasured(agent, runner=runner, **kwargs)
                recorder.streaming = bool(getattr(response, "prepared", False))
                # FILL IN: finish with "failed" when response.status >= 500 (e.g. the 503 build failure),
                # else "success" (decide 429: "failed") — bounded by AC1 "emit once on success, error or cancellation"
        finally:
            summary = recorder.summary if recorder is not None else None
            if summary is not None:
                if response is not None and not getattr(response, "prepared", False):
                    response.headers["Server-Timing"] = server_timing_header(summary)
                # FILL IN: emit via the bot that ran the turn (leased instance when one was used, else `agent`);
                # the leased entry is released inside the unmeasured method, so emit on `agent` unless a
                # reference is captured there — bounded by spec "invoke on_turn_performance" + AC5 (sink failure contained)
                await agent._emit_turn_performance(summary)
        return response

# Inside `_run_agent_request_unmeasured`, wrap ONLY the lease call to time it:
#     _lease_started = time.perf_counter()
#     entry = await self._lease_scoped_agent(...)
#     ... and in a finally after the lease attempt:
#     rec = current_turn_recorder();  rec and rec.add("scoped_setup_ms", (time.perf_counter() - _lease_started) * 1000)
# agent.py already imports `time` (verified: grep -cE '^import time' agent.py → 1). FILL IN: import current_turn_recorder
# lazily from parrot.observability.turn — bounded by AC1 (disabled path: rec is None, zero cost)
```
**Why**: owning the recorder here makes AgentTalk the outermost boundary, so the bot's
`measured_turn` borrows and the turn is emitted exactly once (AC1). Headers can only be set before
`prepare()`, hence the `prepared` check (resolved open question).

### `packages/ai-parrot-server/tests/manager/test_scoped_bot_lifecycle.py` (MODIFY)
```python
# APPEND at end of file (after TASK-6511's TestTurnScopeDirect)
class TestAgentTalkTurnSummary:
    """FEAT-1037 test_turn_scope (HTTP) and test_agenttalk_stream_summary."""

    @pytest.mark.asyncio
    async def test_non_stream_response_has_server_timing(self):
        # FILL IN: enabled agent, plain web.Response -> header present, starts with "app;dur=", no ids
        ...

    @pytest.mark.asyncio
    async def test_disabled_has_no_header_and_no_emission(self):
        ...

    @pytest.mark.asyncio
    async def test_streamed_response_has_no_header_one_summary(self):
        # FILL IN: prepared StreamResponse, many chunks, early close -> one summary, streaming=True, no header
        ...

    @pytest.mark.asyncio
    async def test_503_before_dispatch_measured_once(self):
        # FILL IN: ScopedBotBuildError -> 503 unchanged body/status, one summary status "failed", scoped_setup_ms set
        ...
```

### FILL IN checklist
- [ ] status mapping (≥500 failed, 429, cancellation) — AC1
- [ ] emission target bot — spec §2 / AC5
- [ ] lease timing into `scoped_setup_ms` — spec §2
- [ ] all test bodies

---

## Acceptance Criteria

- [ ] Enabled AgentTalk emits exactly one summary per request (success, 4xx/5xx, cancellation) — AC1
- [ ] Non-streaming responses carry `Server-Timing` with only measured durations; streaming and disabled never — AC1/AC2
- [ ] Response bodies, SSE frames, status codes unchanged
- [ ] `ruff check` clean; existing tests pass

---

## Validation Commands

- `pytest packages/ai-parrot-server/tests/manager/test_scoped_bot_lifecycle.py -q`

---

## Test Specification

See `TestAgentTalkTurnSummary` above.

---

## Agent Instructions

1. Work in the feature worktree; confirm TASK-6511 is `done`.
2. Verify the contract; mark in-progress in the per-spec index.
3. Implement; validate with `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-server/src`.
4. Commit only the listed files; `parrot sdd task close TASK-6512 agent-turn-performance-metrics verified`.

---

## Completion Note


- Task: TASK-6512
- Feature: agent-turn-performance-metrics
- Implementation SHA: 97dab358f6836d285d3d42d7f9cfd82e57e70571
- Closed at (UTC): 2026-12-17T00:18:24+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: n/a · Tokens: n/a |
