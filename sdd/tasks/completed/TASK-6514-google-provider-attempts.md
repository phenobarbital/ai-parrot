# TASK-6514: Google chat and stream provider attempts

**Feature**: FEAT-1037 — Agent Turn Performance Metrics
**Spec**: `sdd/specs/agent-turn-performance-metrics.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: L (4-8h)
**Depends-on**: TASK-6513
**Assigned-to**: unassigned

---

## Context

Spec §2 ("Use actual Google send attempts for both regular chat and stream, including first
request, tool continuation, final synthesis, repair and failures. Count a stream once per attempt
regardless of chunks") and §3 Module 3. `ClientRoundEvent` alone cannot reconstruct all
generations (it skips single-round calls and can arrive after return), so each actual SDK send in
`GoogleGenAIClient` reports through `_record_provider_attempt` (TASK-6513), and logical rounds are
counted where the response is classified.

---

## Scope

**Ladder**: R7 · reuses round emission (`clients/base.py:782`) and the Google send sites (spec §6) · est. 65 LOC (M3 Google share)

- Time and record each SDK send at the seven verified sites:

  | Site | Line | Role | Notes |
  |---|---|---|---|
  | initial chat send | 4307 | `primary` | inside the retry loop: `retry=True` when `retry_count > 0` |
  | tool continuation | 2959 | `primary` | one per continuation send |
  | final synthesis | 3130 | `primary` | |
  | structured reformat (non-stream) | 4570 | `repair` | |
  | stream send | 5207 | `primary` | ONE attempt per `send_message_stream` call, never per chunk |
  | stream synthesis | 5473 | `primary` | once per call |
  | structured reformat (stream) | 5590 | `repair` | |

- A send that raises still records its attempt (elapsed until the error), then re-raises unchanged.
- Count logical rounds where the response is classified: `llm_rounds += 1` per successful primary
  generation (including the final answer); `tool_rounds += 1` when that response requests tools.
  A retried send is the SAME logical generation (no extra `llm_rounds`).
- Never issue an extra request for telemetry; never change usage/`ClientRoundEvent` emission.
- Add `test_provider_roles` Google cases + the `test_verizon_replay` integration case.

**NOT in scope**: other providers (Known Shortcut, spec §7); the 1813/6297/6624/6783/6867/6885/7076
send sites (other code paths not named by the spec — leave them; if they run inside a turn, coverage
stays as recorded).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-client-google/src/parrot/clients/google/client.py` | MODIFY | Record attempts and rounds at the seven sites |
| `packages/ai-parrot-client-google/tests/unit/test_gemini_multiround_usage.py` | MODIFY | Google role/round tests and Verizon replay |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.clients.google import GoogleGenAIClient  # verified: test_gemini_multiround_usage.py:18
from parrot.core.events.lifecycle.events import ClientRoundEvent, AfterClientCallEvent  # verified: test_gemini_multiround_usage.py:19-24
from parrot.observability.turn import capture_turn_performance, current_turn_recorder  # created by TASK-6509
```

### Existing Signatures to Use
```python
# TASK-6513 (dependency) — on AbstractClient:
def _record_provider_attempt(self, *, role: str, elapsed_ms: float, retry: bool) -> None

# packages/ai-parrot-client-google/src/parrot/clients/google/client.py (imports `time` already)
class GoogleGenAIClient(AbstractClient, GoogleGeneration, GoogleAnalysis):  # line 111
    async def _handle_multiturn_function_calls(self, chat, initial_response, all_tool_calls, ..., max_retries: int = 3, ...)  # line 2569 (occurrences: 1)
    async def _ask_stream_with_request_tools(self, prompt: str, ...) -> AsyncIterator[Union[str, AIMessage]]:  # line 4946 (occurrences: 1)

# Verbatim send lines (fixed-string grep counts against HEAD 885535afa8):
current_response = await chat.send_message(next_prompt_parts, config=current_config)   # line 2959, occurrences: 1
current_response = await chat.send_message(synthesis_prompt, config=current_config)    # line 3130, occurrences: 1
response = await chat.send_message(message=prompt, config=final_config)                # line 4307, occurrences: 1 (retry loop; log "Error during initial chat.send_message (attempt %d/%d)" at 4379)
async for chunk in await chat.send_message_stream(current_message_content):            # line 5207, occurrences: 1
async for chunk in await chat.send_message_stream(synthesis_message):                  # line 5473, occurrences: 1
structured_response = await self.client.aio.models.generate_content(                   # occurrences: 3 (lines 1813, 4570, 5590) — AMBIGUOUS
_reformat_start = time.perf_counter()                                                  # occurrences: 2 (lines 1803, 4569) — AMBIGUOUS

# packages/ai-parrot-client-google/tests/unit/test_gemini_multiround_usage.py
class TestGeminiMultiroundUsage:   # line 95 (occurrences: 1); helpers _mock_response(...), _make_client(responses), _capture(client, EventCls)
```

### Does NOT Exist
- ~~`GoogleGenAIClient._record_provider_attempt` override~~ — use the inherited base method; do not override.
- ~~a per-chunk attempt counter~~ — streams count once per send call (AC3).
- ~~`ClientRoundEvent` for single-round calls~~ — it is not emitted for no-tool calls; do not derive `llm_rounds` from it.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot-client-google/src/parrot/clients/google/client.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-client-google/tests/unit/test_gemini_multiround_usage.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-client-google/src/parrot/clients/google/client.py#GoogleGenAIClient",
    "sym:packages/ai-parrot-client-google/src/parrot/clients/google/client.py#GoogleGenAIClient._handle_multiturn_function_calls",
    "sym:packages/ai-parrot-client-google/src/parrot/clients/google/client.py#GoogleGenAIClient._ask_stream_with_request_tools"
  ]
}
```

---

## Implementation Blueprint

### Steps (in order)
1. Add a small private helper on `GoogleGenAIClient` to classify a response into rounds — *why*: the same rule applies at four primary sites.
2. Wrap each non-ambiguous send with timing + `_record_provider_attempt` — *why*: one attempt per SDK send.
3. Disambiguate the two reformat sites by context and tag them `repair` — *why*: schema repairs are distinct (AC4).
4. Tests — *why*: AC3 fixtures (no-tool = 1 generation; three-call and two-call counts; hundreds of chunks = 1 attempt).

### `packages/ai-parrot-client-google/src/parrot/clients/google/client.py` (MODIFY)
```python
# Pattern for each unambiguous send (example: line 2959, occurrences: 1):
                        _attempt_started = time.perf_counter()
                        try:
                            current_response = await chat.send_message(next_prompt_parts, config=current_config)
                        finally:
                            self._record_provider_attempt(
                                role="primary",
                                elapsed_ms=(time.perf_counter() - _attempt_started) * 1000,
                                retry=False,
                            )
                        self._record_generation_round(current_response)

# Helper (place right above `    async def _handle_multiturn_function_calls(` — occurrences: 1, line 2569):
    def _record_generation_round(self, response: Any) -> None:
        """Count one logical primary generation, and a tool round when it requests tools (FEAT-1037)."""
        from parrot.observability.turn import current_turn_recorder

        recorder = current_turn_recorder()
        if recorder is None:
            return
        recorder.add("llm_rounds", 1)
        # FILL IN: detect function calls on the response the same way the surrounding code does
        # (reuse its existing function-call extraction, do not re-parse payload text) and add tool_rounds 1 — bounded by AC3

# Line 4307 (retry loop): retry=retry_count > 0 — FILL IN: confirm the loop variable name and that it is 0 on the first attempt.
# Lines 5207 / 5473 (streams): start the timer before `await chat.send_message_stream(...)`, record ONCE after the
#   `async for` finishes or raises (finally around the whole loop); classify the round once from the aggregated stream result.
# FILL IN: disambiguate — reformat sites. Quote 2–3 lines of context to make each unique:
#   non-stream reformat: `_reformat_start = time.perf_counter()` at 4569 followed by
#     `structured_response = await self.client.aio.models.generate_content(` at 4570 and `model=reformat_model,`
#     (NOT the 1803/1813 pair, which is another path)
#   stream reformat: the `generate_content(` at 5590 followed by `model=reformat_model,` inside the stream method
#   Record both with role="repair", retry=False; do not count llm_rounds for them — bounded by AC4
```
**Why**: timing in `finally` records failed attempts too (spec "including … failures") without
touching usage/round-event code; the round helper is the only place `llm_rounds`/`tool_rounds`
change, so retries never inflate the logical count (spec §2).

### `packages/ai-parrot-client-google/tests/unit/test_gemini_multiround_usage.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'class TestGeminiMultiroundUsage:' test_gemini_multiround_usage.py)
# APPEND at end of file
from parrot.observability.turn import capture_turn_performance  # noqa: E402


class TestGeminiTurnPerformance:
    """FEAT-1037 test_provider_roles (Google) and test_verizon_replay."""

    @pytest.mark.asyncio
    async def test_no_tool_chat_is_one_generation(self):
        # FILL IN: _make_client([_mock_response(text="hi", ...)]) inside capture -> llm_rounds 1, provider_attempts 1, tool_rounds 0
        ...

    @pytest.mark.asyncio
    async def test_three_call_fixture(self):
        # FILL IN: reuse test_multiround_accumulates_usage responses -> llm_rounds 3, tool_rounds 2, provider_attempts 3;
        # usage totals identical to the existing assertions (450/60)
        ...

    @pytest.mark.asyncio
    async def test_verizon_replay(self):
        # FILL IN: calculation + formatting + final text + one auxiliary -> 3 primary generations, 2 tool rounds;
        # removing formatting -> 2 generations (spec §4 integration)
        ...

    @pytest.mark.asyncio
    async def test_stream_counts_once_per_attempt(self):
        # FILL IN: hundreds of chunks -> provider_attempts 1 for that send
        ...

    @pytest.mark.asyncio
    async def test_retry_same_generation(self):
        # FILL IN: first send raises a retryable error then succeeds -> provider_attempts 2, retries 1, llm_rounds 1
        ...
```

### FILL IN checklist
- [ ] `_record_generation_round` tool detection — AC3
- [ ] retry flag at 4307 — spec §2
- [ ] stream sites: one attempt per send — AC3
- [ ] reformat sites disambiguated, role `repair` — AC4
- [ ] all test bodies

---

## Acceptance Criteria

- [ ] No-tool chat = 1 primary generation; three-call and two-call fixtures count correctly (AC3)
- [ ] Streams count one attempt per send regardless of chunks (AC3)
- [ ] Retries and repairs distinct; usage and `ClientRoundEvent` unchanged (AC4)
- [ ] Existing tests in the file still pass; `ruff check` clean

---

## Validation Commands

- `pytest packages/ai-parrot-client-google/tests/unit/test_gemini_multiround_usage.py -q`

---

## Test Specification

See `TestGeminiTurnPerformance` above.

---

## Agent Instructions

1. Work in the feature worktree; confirm TASK-6513 is `done`.
2. Re-grep every send line (they move often); mark in-progress in the per-spec index.
3. Implement; validate with `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-client-google/src`.
4. Commit only the listed files; `parrot sdd task close TASK-6514 agent-turn-performance-metrics verified`.

---

## Completion Note


- Task: TASK-6514
- Feature: agent-turn-performance-metrics
- Implementation SHA: acc1d6f1419c8f6f95d1fa6be5020cf965716dc4
- Closed at (UTC): 2026-12-17T00:13:01+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: n/a · Tokens: n/a |
