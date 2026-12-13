# TASK-6061: google_coding usage event and terminal AttemptTelemetry on every exit path

**Feature**: FEAT-966 — Antigravity Agent as an sdd-coder Seat & Live E2E Verification
**Spec**: `sdd/specs/antigravity-agent-sdd-coder.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6057, TASK-6059, TASK-6060
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 4, second half (G2, G4, AC-6). `google_coding` attempts have no tokens, no cost and no terminal
telemetry, so the seat summary shows nothing for them. This task feeds every stdout event to `AgyUsageCodec`
(TASK-6059), emits one fail-open `AfterClientCallEvent` per process (the `codex` pattern) and hands one terminal
`AttemptTelemetry` with cost provenance (TASK-6057 fields) to the session host on every exit path.

---

## Scope

**Ladder**: R7 (M4 part 2) · reuses usage-event shape `CodexCodeDispatcher._emit_usage_event` (`codex.py:786`), `_emit_attempt_telemetry` contract (`llm.py:744`) · est. 55 LOC

- Add `set_event_registry_resolver` (same contract as `codex.py:300`); the engine already calls it when present.
- Add `_emit_usage_event(codec, *, run_id, node_id, profile, duration_ms)` and `_emit_attempt_telemetry(telemetry)`.
- In `dispatch()`: one `AgyUsageCodec` per process; `_stream_stdout_events` feeds it; the `finally` emits the usage
  event (only when a process started) and the terminal telemetry (always) — success, non-zero exit, timeout and
  output-validation failure alike.
- Tests in `test_google_coding_dispatcher.py`.

**NOT in scope**: preflight / env / prompt (TASK-6060, done). Pricing-table estimates (never for the CLI seat).
Engine-side copying of the cost (TASK-6058).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/google_coding.py` | MODIFY | resolver setter, usage event, terminal telemetry, codec wiring |
| `packages/ai-parrot/tests/flows/dev_loop/test_google_coding_dispatcher.py` | MODIFY | AC-6 tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.core.events.lifecycle import TraceContext                          # used at dispatchers/codex.py:26
from parrot.core.events.lifecycle.events.client import AfterClientCallEvent    # used at dispatchers/codex.py:27
from parrot.observability.context import usage_attribution                     # used at dispatchers/codex.py:56
from parrot.flows.dev_loop.models.telemetry import AttemptTelemetry            # models/telemetry.py:43 (+ cost fields, TASK-6057)
from parrot.flows.dev_loop.dispatchers.agy_usage import AgyUsageCodec          # created by TASK-6059
```

### Existing Signatures to Use
```python
# dispatchers/codex.py — the pattern to copy
def set_event_registry_resolver(self, resolver: Callable[[str], Optional[Any]]) -> None   # :300
async def _emit_usage_event(self, codec, *, run_id, node_id, profile, duration_ms) -> None  # :786-827
    # returns early when no resolver / registry; with usage_attribution(run_id, seat=node_id):
    #   AfterClientCallEvent(trace_context=TraceContext.new_root(), client_name=..., model=..., duration_ms=...,
    #     input_tokens=..., output_tokens=..., source_type="dispatcher", source_name=..., cache_read_tokens=...,
    #     cache_creation_tokens=..., reasoning_output_tokens=..., source_cost_usd=..., pricing_policy=...)
    #   await registry.emit(event); registry.forward_to_global(event); except Exception: logger.warning(...)

# dispatchers/llm.py
def _emit_attempt_telemetry(self, telemetry: AttemptTelemetry) -> None   # :744
    # host = _SESSION_HOST_CTX.get(); hook = getattr(host, "on_attempt_telemetry", None); hook(telemetry); swallow+debug

# dispatchers/google_coding.py
class GoogleCodingDispatcher:                                                # :264, __init__ :274
    async def dispatch(...)                                                  # :338
        # `async with self._semaphore:` → try: ... process = await self._create_process(...)  (:415) inside
        #   `async with asyncio.timeout(profile.timeout_seconds):`; except FileNotFoundError / TimeoutError;
        #   return_code != 0 → dispatch.failed + raise; _parse_and_validate_result → DispatchOutputValidationError
        #   path; outer `finally:` (:505, after TASK-6060 shifts it a few lines) replays experience and resets
        #   _SESSION_HOST_CTX / _DISPATCH_LABELS_CTX
    async def _stream_stdout_events(self, stdout, *, stream_key, run_id, node_id, experience=None)  # :656
        # loop: event = json.loads(line); `if experience is not None: experience.observe(event)`

# sdd_coder/engine.py:3941-3946 — the engine calls set_event_registry_resolver on any dispatcher exposing it
```

### Does NOT Exist
- ~~`AfterClientCallEvent` / `set_event_registry_resolver` in `dispatchers/google_coding.py`~~ — added here
- ~~`GoogleCodingDispatcher._emit_attempt_telemetry`~~ — added here (the method exists only on `LLMCodeDispatcher`;
  do NOT make `GoogleCodingDispatcher` inherit from it)
- ~~`AgyUsageCodec.pricing_policy()`~~ — it has none; compute the policy here (see Key Constraints)

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/google_coding.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/flows/dev_loop/test_google_coding_dispatcher.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/google_coding.py#GoogleCodingDispatcher.dispatch",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/google_coding.py#GoogleCodingDispatcher._stream_stdout_events",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/codex.py#CodexCodeDispatcher._emit_usage_event",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/llm.py#LLMCodeDispatcher._emit_attempt_telemetry"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Exactly ONE `AfterClientCallEvent` per `agy` process; none when no process started (preflight refusal,
  `FileNotFoundError`). Fail-open: telemetry never changes a dispatch result.
- Exactly ONE `on_attempt_telemetry` call per `dispatch()` that reached the semaphore — in the `finally`.
- `client_name="agy"`, `source_type="dispatcher"`, `source_name="agy"`, `pricing_policy="subscription"` unless
  `codec.source_cost_usd is not None` (then `"billed"`).
- Terminal telemetry: `resolved_model=codec.resolved_model or profile.model`, `turns=codec.turns`,
  `terminal="failed"` with `error_class=type(exc).__name__` when an exception is propagating (use
  `sys.exc_info()` as `llm.py:696-707` does), provider tokens from `codec.result()` (`None` when absent),
  `total_cost_usd, cost_source, cost_coverage = codec.cost_fields()`.
- `_stream_stdout_events` gains a keyword-only `usage: Optional[AgyUsageCodec] = None` and calls
  `usage.observe(event)` next to `experience.observe(event)`.

---

## Implementation Blueprint

### Steps (in order)
1. `__init__`: `self._event_registry_resolver: Optional[Callable[[str], Optional[Any]]] = None`; add the setter.
2. Add `_emit_usage_event` and `_emit_attempt_telemetry` (copy the two reference bodies, renamed fields).
3. In `dispatch()`: create `codec = AgyUsageCodec()` and `t0 = time.perf_counter()` next to `collector`; pass
   `usage=codec` to `_stream_stdout_events`; in the existing outer `finally`, before the experience replay,
   emit usage (when `process is not None`) then terminal telemetry — *why*: the outer `finally` is the one block
   every exit path crosses.
4. Tests.

### `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/google_coding.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '    async def _stream_stdout_events(' dispatchers/google_coding.py)
# INSERT — two methods directly above `    async def _stream_stdout_events(` (verified: google_coding.py:656)
    def set_event_registry_resolver(self, resolver: Callable[[str], Optional[Any]]) -> None:
        """Wire a ``run_id -> EventRegistry`` lookup for harvested usage (same contract as codex.py:300)."""
        self._event_registry_resolver = resolver

    async def _emit_usage_event(
        self,
        codec: AgyUsageCodec,
        *,
        run_id: str,
        node_id: str,
        profile: GoogleCodingDispatchProfile,
        duration_ms: float,
    ) -> None:
        """One fail-open AfterClientCallEvent per agy process (shape: codex.py:786-827)."""
        if self._event_registry_resolver is None:
            return
        registry = self._event_registry_resolver(run_id)
        if registry is None:
            return
        try:
            usage = codec.result()
            with usage_attribution(run_id, seat=node_id):
                event = AfterClientCallEvent(
                    trace_context=TraceContext.new_root(),
                    client_name="agy",
                    model=codec.resolved_model or profile.model or "",
                    duration_ms=duration_ms,
                    # FILL IN: token fields from `usage` exactly as codex.py does (None when usage is None)
                    source_type="dispatcher",
                    source_name="agy",
                    source_cost_usd=codec.source_cost_usd,
                    pricing_policy="billed" if codec.source_cost_usd is not None else "subscription",
                )
                await registry.emit(event)
                registry.forward_to_global(event)
        except Exception:  # noqa: BLE001 — telemetry must never break dispatch
            self.logger.warning("Failed to emit AfterClientCallEvent for run=%s node=%s", run_id, node_id, exc_info=True)

    def _emit_attempt_telemetry(self, telemetry: AttemptTelemetry) -> None:
        """Hand terminal telemetry to the bound session host's optional on_attempt_telemetry (llm.py:744 contract)."""
        # FILL IN: copy LLMCodeDispatcher._emit_attempt_telemetry's body verbatim
```
Add `Callable` to the `typing` import and the four imports from the Verified Imports block (top of module; none
of them imports a provider SDK).

```python
# in dispatch(), existing outer `finally:` (the one that replays experience; `            finally:` at
#   google_coding.py:505 on dev, occurrences of that 12-space line: 1) — INSERT first:
            finally:
                if process is not None:
                    await self._emit_usage_event(
                        codec, run_id=run_id, node_id=node_id, profile=profile,
                        duration_ms=(time.perf_counter() - t0) * 1000,
                    )
                # FILL IN: build AttemptTelemetry per "Key Constraints" (terminal/error_class from sys.exc_info(),
                #   tokens from codec.result(), cost from codec.cost_fields()) and call self._emit_attempt_telemetry
                #   — bounded by AC-6 "one per exit path"
                ...  # existing experience replay + context resets follow unchanged
```
**Why**: shapes are fixed by spec M4; `_emit_usage_event` is guarded by `process is not None` because a refused or
missing binary consumed nothing.

### `packages/ai-parrot/tests/flows/dev_loop/test_google_coding_dispatcher.py` (MODIFY — append)
```python
async def test_usage_event_emitted_once(dispatcher, brief, monkeypatch) -> None:
    """One AfterClientCallEvent per process, on success and on non-zero exit."""
    # FILL IN: fake registry with AsyncMock emit + MagicMock forward_to_global; set_event_registry_resolver(lambda _: reg);
    #   stream with a usage-bearing result event; assert emit awaited once; repeat with return code 1


async def test_terminal_telemetry_on_every_exit(dispatcher, brief, monkeypatch) -> None:
    """Success, failure, timeout, invalid output each call on_attempt_telemetry once."""
    # FILL IN: session_host double exposing on_attempt_telemetry; four cases; missing usage ->
    #   total_cost_usd None and cost_source == "quota/unavailable"
```

### FILL IN checklist
- [ ] token fields of the usage event — copy codex.py
- [ ] `_emit_attempt_telemetry` body — copy llm.py:744
- [ ] terminal telemetry construction in `finally` — bounded by AC-6
- [ ] two tests — bounded by AC-6

---

## Acceptance Criteria

- [ ] AC-6: exactly one `AfterClientCallEvent` per `agy` process and one terminal `AttemptTelemetry` on every exit
      path; missing usage/cost is `None` with `cost_source="quota/unavailable"`
- [ ] All existing `test_google_coding_dispatcher.py` tests still pass
- [ ] `ruff check` clean

---

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/test_google_coding_dispatcher.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/test_cli_dispatcher_usage_events.py -q`

---

## Test Specification

`test_usage_event_emitted_once`, `test_terminal_telemetry_on_every_exit` (spec §4 M4 rows).

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug antigravity-agent-sdd-coder --feature-id FEAT-966`).
2. Confirm TASK-6057, TASK-6059 and TASK-6060 are `done` in `sdd/tasks/index/antigravity-agent-sdd-coder.json`.
3. Verify the Codebase Contract (re-read `dispatch()` — TASK-6060 added the preflight call to it).
4. Implement from the blueprint, complete every `# FILL IN:`.
5. Run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src`; commit only the listed files.
6. Close with `parrot sdd task close TASK-6061 antigravity-agent-sdd-coder verified` and fill in the Completion Note.

---

## Completion Note


- Task: TASK-6061
- Feature: antigravity-agent-sdd-coder
- Implementation SHA: 3ddbb7d6a8da38695d8128bbb8ce81aa96da1fc2
- Closed at (UTC): 2026-12-04T21:05:16+00:00
- Fix commits: 3ddbb7d6a8da38695d8128bbb8ce81aa96da1fc2

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 388.1s · Tokens: n/a |

Review fix 3ddbb7d6a8: out-of-range stream values no longer break the dispatch finally block (coder-feedback:07d9bc79b68d388bb0a79694).
