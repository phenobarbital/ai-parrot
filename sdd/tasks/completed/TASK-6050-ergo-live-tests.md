# TASK-6050: Live Ergo tests (Converse + bedrock-runtime tool round)

**Feature**: FEAT-964 — Amazon Ergo 1.0 as a Bedrock model and sdd-coder code seat
**Spec**: `sdd/specs/amazon-ergo-code-seat.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6047, TASK-6048
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 2 — the requester's "prueba end-to-end con credenciales reales". Two probes:
Ergo through `BedrockConverseClient` with the public id, and one tool-calling round through the
`nova` dispatcher's own client factory and argument builder on the bedrock-runtime route.

The live matrix classifies a wrong id as "unavailable" and **skips**, so a green run would prove
nothing. Ergo probes are therefore strict: "unavailable" fails.

This task writes the tests. They are `real_llm`: they skip without `PARROT_TEST_REAL_LLM=1`, so a
sandboxed worker only validates that they collect. The live run happens on the host in TASK-6052.

---

## Scope

**Ladder**: R2 · reuses `_probe_ask`, `_classify`, the `real_llm` gate (test_bedrock_live_matrix.py:145, :153; tests/conftest.py:41) · est. 0 LOC (test code only)

- Add `STRICT_MODELS`.
- Give `_probe_ask` a keyword-only `strict: bool = False`.
- Append `"ergo-1.0"` to `CONVERSE_MODELS`; pass `strict=(model in STRICT_MODELS)` in the Converse test.
- Add `test_ergo_runtime_openai_tool_round`.

**NOT in scope**: `MANTLE_MODELS` (Ergo is not on Mantle — never add it there); running the tests
live (TASK-6052); the Mantle test function.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/tests/clients/test_bedrock_live_matrix.py` | MODIFY | strict probe, Ergo case, runtime tool round |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
# already in the file:
import asyncio                                                    # line 36
import pytest                                                     # line 41
from parrot.clients.amazon.bedrock import BedrockConverseClient   # line 43
pytestmark = [pytest.mark.real_llm, pytest.mark.asyncio]          # line 46 — applies to every test in the file
# to add inside the new test (lazy, like the dispatcher does):
from parrot.flows.dev_loop.dispatchers import NovaCodeDispatcher  # verified: test_nova_dispatcher.py:4
from parrot.flows.dev_loop.models import NovaCodeDispatchProfile  # verified: test_nova_dispatcher.py:7
```

### Existing Signatures to Use
```python
# packages/ai-parrot/tests/clients/test_bedrock_live_matrix.py
PROMPT = "Reply with exactly one word: PONG"   # line 58
TIMEOUT_SECONDS = 60.0                         # line 60
def _bedrock_bearer_available() -> bool:       # line 96 — True when AWS_NOVA_API_KEY / AWS_BEARER_TOKEN_BEDROCK is set
def _missing_converse_credentials() -> Optional[str]:   # line 105
def _classify(exc: Exception) -> str:          # line 145 — "unavailable" | "error"
async def _probe_ask(client, model: str) -> None:       # line 153
            pytest.skip(f"{model}: not available on this account/region — {detail}")   # line 179
CONVERSE_MODELS = [ ... "nova-2-lite", ... ]   # line 194; "nova-2-lite" at line 217
@pytest.mark.parametrize("model", CONVERSE_MODELS)
async def test_bedrock_converse_model_live(model):   # line 227
    client = BedrockConverseClient()           # line 232
    await _probe_ask(client, model)            # line 233 (the same call also appears in the Mantle test — 2 occurrences)

# From TASK-6048 (must be done first):
# NovaCodeDispatcher._create_mantle_client("nova:global.amazon.ergo-1.0") -> BedrockMantleClient on
#   https://bedrock-runtime.<region>.amazonaws.com/openai/v1
# NovaCodeDispatcher._completion_args(profile, tools) -> dict without "temperature" for Ergo, max_tokens >= 8192
# BedrockMantleClient._chat_completion(model=..., messages=..., use_tools=True, **args) — the call
#   NovaCodeDispatcher._chat_completion makes (dispatchers/nova.py:202; test_nova_dispatcher.py:68-87)
```

### Does NOT Exist
- ~~Ergo on bedrock-mantle~~ — never add it to `MANTLE_MODELS`.
- ~~`STRICT_MODELS`~~, ~~`_probe_ask(..., strict=...)`~~, ~~`test_ergo_runtime_openai_tool_round`~~ — created here.
- ~~a pytest fixture providing a dispatcher in this file~~ — construct `NovaCodeDispatcher(max_concurrent=1, redis_url="redis://localhost:6379/15", stream_ttl_seconds=60)` inline (no Redis call happens for a direct `_chat_completion`).

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/tests/clients/test_bedrock_live_matrix.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/nova.py#NovaCodeDispatcher._create_mantle_client",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/nova.py#NovaCodeDispatcher._completion_args"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- The runtime test never skips on an "unavailable" error; it skips only when no Bedrock bearer
  token is configured (`_bedrock_bearer_available()` is False).
- Close the client in `finally` (`await client.close()`), as `_probe_ask` does — otherwise each case
  leaks an aiohttp session.

---

## Implementation Blueprint

### Steps (in order)
1. Add `STRICT_MODELS` and the `strict` parameter — *why*: AC2 forbids a silent SKIP for Ergo.
2. Add the Converse case — *why*: proves the public id resolves and answers.
3. Add the runtime tool round — *why*: AC3, through the production factory and arguments.
4. Run the Validation Command (it must collect and skip cleanly without the opt-in).

### `packages/ai-parrot/tests/clients/test_bedrock_live_matrix.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'async def _probe_ask(client, model: str) -> None:' test_bedrock_live_matrix.py)
# BEFORE — insert above `async def _probe_ask(client, model: str) -> None:` (line 153)
# Models whose probe must FAIL rather than skip on an "unavailable" error (FEAT-964): a wrong id or a
# missing entitlement would otherwise turn the requested end-to-end test into a silent SKIP.
STRICT_MODELS: frozenset[str] = frozenset({"ergo-1.0", "global.amazon.ergo-1.0"})


# and REPLACE the signature line with:
async def _probe_ask(client, model: str, *, strict: bool = False) -> None:
# and update its docstring: with strict=True an "unavailable" classification raises AssertionError.
```
```python
# occurrences: 1 (verified: grep -c '            pytest.skip(f"{model}: not available on this account/region — {detail}")' ...)
# REPLACE that line (line 179) with:
            if strict:
                raise AssertionError(f"{model}: unavailable but required (strict) — {detail}") from exc
            pytest.skip(f"{model}: not available on this account/region — {detail}")
```
```python
# occurrences: 1 (verified: grep -c '    "nova-2-lite",' test_bedrock_live_matrix.py)
# AFTER — insert below `    "nova-2-lite",` (line 217)
    # Amazon Ergo 1.0 (FEAT-964) — inference-profile only; translate() adds "global.".
    "ergo-1.0",
```
```python
# occurrences: 2 for `    await _probe_ask(client, model)` — disambiguate with the line above it:
#   `    client = BedrockConverseClient()` (occurrences: 1, line 232)
# REPLACE the two lines
#     client = BedrockConverseClient()
#     await _probe_ask(client, model)
# with
    client = BedrockConverseClient()
    await _probe_ask(client, model, strict=model in STRICT_MODELS)
```
```python
# APPEND at end of file
async def test_ergo_runtime_openai_tool_round():
    """Ergo completes one tool-calling round on bedrock-runtime through the nova seat's own
    client factory and completion arguments (FEAT-964 AC3). Never skips on an unavailable error."""
    if not _bedrock_bearer_available():
        pytest.skip("no Bedrock API key (AWS_NOVA_API_KEY or AWS_BEARER_TOKEN_BEDROCK)")
    from parrot.flows.dev_loop.dispatchers import NovaCodeDispatcher
    from parrot.flows.dev_loop.models import NovaCodeDispatchProfile

    dispatcher = NovaCodeDispatcher(max_concurrent=1, redis_url="redis://localhost:6379/15", stream_ttl_seconds=60)
    profile = NovaCodeDispatchProfile(model="global.amazon.ergo-1.0", max_tokens=8192, temperature=0.2)
    tools = [
        {
            "type": "function",
            "function": {
                "name": "get_weather",
                "description": "Return the weather for a city.",
                "parameters": {
                    "type": "object",
                    "properties": {"city": {"type": "string"}},
                    "required": ["city"],
                },
            },
        }
    ]
    args = dispatcher._completion_args(profile, tools)
    assert "temperature" not in args and args["max_tokens"] >= 8192
    client = dispatcher._create_mantle_client(profile.llm)
    assert "bedrock-runtime" in client.base_url
    try:
        # FILL IN: response = await asyncio.wait_for(dispatcher._chat_completion(client=client,
        #   model="global.amazon.ergo-1.0", messages=[{"role": "user", "content": "What is the
        #   weather in Paris? Use the tool."}], args=args), timeout=TIMEOUT_SECONDS); any exception
        #   fails the test (no skip). Assert exactly one tool call named get_weather whose JSON
        #   arguments parse and contain "city", and finish_reason == "tool_calls". Read the message
        #   with dispatcher._response_message(response) and dispatcher._message_tool_calls(message)
        #   (dispatchers/llm.py:2404, :2420) — bounded by AC3.
        ...
    finally:
        await client.close()
```
**Why**: the test exercises exactly the code a real Ergo seat runs, so a pass is evidence for the seat,
not just for the endpoint.

### FILL IN checklist
- [ ] The request/assert block of `test_ergo_runtime_openai_tool_round` — bounded by AC3.

---

## Acceptance Criteria

- [ ] AC2 (written; proven live in TASK-6052): the Converse case for `ergo-1.0` is strict.
- [ ] AC3 (written; proven live in TASK-6052): `test_ergo_runtime_openai_tool_round` asserts one well-formed tool call.
- [ ] Without `PARROT_TEST_REAL_LLM=1` the file collects and every test skips; `ruff check` clean.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/clients/test_bedrock_live_matrix.py -q`

> This file is entirely `real_llm`, so it cannot be in the spec's Validation Contract; without the
> opt-in this command proves only that it collects and skips. The live proof is TASK-6052 Step 1.

---

## Test Specification

The test itself is the deliverable — see the blueprint.

---

## Agent Instructions

1. Work in the feature worktree; confirm TASK-6047 and TASK-6048 are `done`.
2. Verify the anchors; implement; complete the FILL IN.
3. Run the Validation Command with `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-client-amazon/src`.
   Do NOT set `PARROT_TEST_REAL_LLM` in a sandbox — the live run is TASK-6052, on the host.
4. Commit the one file; close the task; fill the Completion Note.

---

## Completion Note

**Completed by**: sdd-worker orchestrator (execution 7a605853-e48a-4989-b388-a71a95356196)
**Date**: 2026-12-04
**Notes**: Code written by gpt-5.6-luna (codex, attempt fef8d8f255084ae8b8a3966230f55014; 3 attempts, 546s),
delivery 28c6e8c1db, adopted verbatim after review as 8be6a16157. The engine reported `validation_failed`
because every test in the file is `real_llm` and the task gate deselects that marker (pytest exit 5) —
ledger issue:5d5d7ac36a3f. Checked by hand: without `PARROT_TEST_REAL_LLM` the file collects and 31 tests
skip, both Ergo cases are listed, ruff is clean. Merge validation 7a605853:chunk2:merge exit 0 (this file:
31 deselected). Review coder-review:856754f5a92efea2923fd209. Closed with `close_task.sh` instead of
`finalize` because the TASK-6051 review fix had already moved HEAD past this commit when the review was recorded.
**AC2 / AC3 are not proven**: the live run is TASK-6052, on the host.

**Deviations from spec**: none

**After the feature code review**: the delivery could not have passed live — the runtime tool round never
readied the lazily created SDK client (the blueprint omitted it too). Fixed in e6f0133116 and checked offline:
with a fake key and a dead local URL the call now fails with a connection error, not `AttributeError`.
The skip without a bearer token (task constraint) versus the spec's "never skips" is filed in the ledger.
