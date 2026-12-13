# TASK-6390: Fix the stale invoke test and cover thinking forwarding and reformat sites

**Feature**: FEAT-1012 — GoogleGenAIClient Bounded Thinking Budget Policy
**Spec**: `sdd/specs/google-thinking-budget-policy.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

PR #2359 changed `invoke(structured=False)` on Flash models from "provider default" to `thinking_budget=0`, but left
`tests/clients/test_invoke_max_tokens.py` expecting `None`. That test fails on `dev` today. The same PR wired
`thinking_budget` through `ask`, `ask_stream` and `invoke` and changed the three reformat sites without any test.
This task closes residual **R2** (spec §3 "Delivery Status").

---

## Scope

**Ladder**: R6 · reuses `_make_fake_response`, `_SampleTool`, `_RichOutput` (`packages/ai-parrot-client-google/tests/unit/test_gemini4_capabilities.py:26,36,45`) · est. 110 LOC (tests only)

- Correct the `("gemini-3.5-flash", False, False)` row and its comment in `TestGoogleInvokeThinkingBudget`.
- Add an explicit `thinking_budget` override test next to it.
- Cover `thinking_budget` forwarding in `ask()`, `ask_stream()` and `invoke()` (single-call and two-call paths).
- Cover `ThinkingLevel.MINIMAL` at the three reformat sites with `reformat_model="gemini-3.5-flash-lite"`.

**NOT in scope**: any production code. If a new test fails against the shipped client, stop and report it in the
Completion Note instead of editing `client.py` (TASK-6389 owns that file). `question()` tests belong to TASK-6389.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `tests/clients/test_invoke_max_tokens.py` | MODIFY | Correct the stale row, add the explicit-budget test |
| `packages/ai-parrot-client-google/tests/unit/test_gemini4_capabilities.py` | MODIFY | Forwarding and reformat coverage |

---

## Codebase Contract (Anti-Hallucination)

Verified against `cd106a0163` on 2026-12-12. The mock shapes and code paths below were run in a prototype: every
scenario listed in the blueprint passed against the shipped client.

### Verified Imports
```python
# Already imported by test_gemini4_capabilities.py — add nothing:
from types import SimpleNamespace  # :6
from unittest.mock import AsyncMock, MagicMock  # :8
import pytest  # :10
from google.genai import types  # :11
from parrot.clients.google import GoogleGenAIClient, GoogleModel  # :14
```

### Existing Signatures to Use
```python
# packages/ai-parrot-client-google/tests/unit/test_gemini4_capabilities.py
class _RichOutput(BaseModel): ...  # line 26 — fields: title: str, items: list = []
class _SampleTool(AbstractTool): ...  # line 36 — name "sample_lookup"
def _make_fake_response(text: str = "", function_calls: list | None = None, sig: bytes | None = None): ...  # line 45

# tests/clients/test_invoke_max_tokens.py
def _google_client(model="gemini-3.1-pro-preview"): ...  # line 612
class TestGoogleInvokeThinkingBudget: ...  # line 638

# packages/ai-parrot-client-google/src/parrot/clients/google/client.py
async def _reformat_to_structured(self, text: str, output_config: Union[type, Any], *, temperature=None, max_tokens=None, generation_budget=None, history=None) -> Any: ...  # line 1713
def _invoke_thinking_config(self, model: str, *, structured: bool, thinking_level=None, thinking_budget=None): ...  # line 603
```

Where each path puts the config (verified by running it):

| Call | Read the config from |
|---|---|
| `ask()` | `chat.send_message.call_args.kwargs["config"]` |
| `ask_stream()` | `sdk.aio.chats.create.call_args.kwargs["config"]` |
| `invoke()` single call | `sdk.aio.models.generate_content.call_args.kwargs["config"]` |
| `invoke()` two-call tool phase | `chat.send_message.call_args_list[0].kwargs["config"]` |
| any reformat site | `sdk.aio.models.generate_content.call_args.kwargs` (`model` and `config`) |

The two-phase paths need a model **without** combined tools + schema support: use `gemini-3.8-flash`.
`gemini-3.6-flash` is whitelisted in `_default_combined_call_prefixes` and would skip the code under test.

### Does NOT Exist
- ~~`bind_sdk_client` in `test_gemini4_capabilities.py`~~ — that fixture belongs to the root `tests/clients/` suite.
- ~~A public `reformat()` method~~ — the helper is `_reformat_to_structured`; `ask` and `ask_stream` also inline their own site.
- ~~`GoogleGenAIClient._normalize_thinking_budget`~~ — the shipped validator is `_validate_thinking_budget`.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "tests/clients/test_invoke_max_tokens.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-client-google/tests/unit/test_gemini4_capabilities.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-client-google/src/parrot/clients/google/client.py#GoogleGenAIClient._invoke_thinking_config",
    "sym:packages/ai-parrot-client-google/src/parrot/clients/google/client.py#GoogleGenAIClient._reformat_to_structured"
  ]
}
```

---

## Implementation Notes

- The two files live in different suites (root `tests/` and the Google package). Run them as two commands.
- For the `ask`/`ask_stream` reformat sites, assert that `_reformat_to_structured` was **not** awaited. Otherwise the
  test would pass through the helper and leave the inline site uncovered.
- The main response must be plain prose (`"plain prose"`): text that starts with `{` takes the fast path and never
  reformats.

---

## Implementation Blueprint

### Steps (in order)
1. Correct the stale row — *why*: it is the failure currently on `dev`, and AC5 fixes the expected value.
2. Add the explicit-budget test — *why*: the spec's Integration Points ask for override coverage in this suite.
3. Add the `_wired_client` helper and the two test classes — *why*: AC6 has no regression protection today.

### `tests/clients/test_invoke_max_tokens.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF '# Free-form on a full-size model: leave the provider default alone.' <file>)
# REPLACE the two consecutive lines at :649-650
            # Free-form Flash is switched off too: the provider default cost ~4.5s of reasoning (FEAT-1012).
            ("gemini-3.5-flash", False, True),
```
```python
# occurrences: 1 (verified: grep -cF 'async def test_structured_invoke_disables_thinking(self, bind_sdk_client):' <file>)
# BEFORE — insert above `async def test_structured_invoke_disables_thinking(self, bind_sdk_client):` (verified: :663)
    @pytest.mark.parametrize("structured", [True, False])
    def test_explicit_budget_overrides_thinking_off(self, structured):
        client = _google_client("gemini-3.5-flash")
        cfg = client._invoke_thinking_config("gemini-3.5-flash", structured=structured, thinking_budget=2048)
        assert cfg is not None and cfg.thinking_budget == 2048

```
**Why**: `expect_off=True` already asserts `thinking_budget == 0`, so only the row changes. The Pro row stays `False`.

### `packages/ai-parrot-client-google/tests/unit/test_gemini4_capabilities.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'class TestNativeJsonSchemaForGemini4:' <file>)
# BEFORE — insert above `class TestNativeJsonSchemaForGemini4:` (verified: :162)
def _wired_client(text: str = "ok", *, with_tool: bool = False, **kwargs):
    """Return ``(client, sdk, chat)``; the chat answers ``text`` and generate_content answers valid JSON."""
    client = GoogleGenAIClient(api_key="fake", **kwargs)
    if with_tool:
        client.register_tool(_SampleTool())

    async def _stream():
        yield _make_fake_response(text)

    chat = MagicMock()
    chat.send_message = AsyncMock(return_value=_make_fake_response(text))
    chat.send_message_stream = AsyncMock(side_effect=lambda *args, **kw: _stream())
    sdk = MagicMock()
    sdk.aio.chats.create = MagicMock(return_value=chat)
    sdk.aio.models.generate_content = AsyncMock(return_value=_make_fake_response('{"title": "T", "items": []}'))
    client.get_client = AsyncMock(return_value=sdk)
    return client, sdk, chat


class TestThinkingBudgetForwarding:
    """A per-call ``thinking_budget`` reaches the SDK config on every text entry point (FEAT-1012)."""

    @pytest.mark.asyncio
    async def test_ask_forwards_budget(self) -> None:
        client, _sdk, chat = _wired_client()
        await client.ask("hi", model="gemini-3.6-flash", use_tools=False, thinking_budget=1024)
        cfg = chat.send_message.call_args.kwargs["config"].thinking_config
        assert cfg.thinking_budget == 1024
        assert cfg.include_thoughts is False

    @pytest.mark.asyncio
    async def test_ask_stream_forwards_budget(self) -> None:
        # FILL IN: consume ask_stream() with the same arguments and make the same two assertions on
        # sdk.aio.chats.create.call_args.kwargs["config"] — bounded by AC1

    @pytest.mark.asyncio
    async def test_invoke_forwards_budget_single_call(self) -> None:
        # FILL IN: invoke("hi", model="gemini-3.6-flash", thinking_budget=512) — bounded by AC1

    @pytest.mark.asyncio
    async def test_invoke_forwards_budget_two_call(self) -> None:
        client, _sdk, chat = _wired_client('{"title": "T", "items": []}', with_tool=True)
        result = await client.invoke(
            "hi", output_type=_RichOutput, model="gemini-3.8-flash", use_tools=True, thinking_budget=512
        )
        assert result.output.title == "T"
        cfg = chat.send_message.call_args_list[0].kwargs["config"]
        assert cfg.response_schema is None  # proves the tool phase of the two-call path
        assert cfg.thinking_config.thinking_budget == 512
```
```python
# Directly below the class above, still before `class TestNativeJsonSchemaForGemini4:`
class TestReformatThinkingOff:
    """Every reformat site sends MINIMAL to a model that rejects ``thinking_budget=0`` (FEAT-1012)."""

    @staticmethod
    def _assert_minimal(sdk: MagicMock) -> None:
        call = sdk.aio.models.generate_content.call_args.kwargs
        assert call["model"] == "gemini-3.5-flash-lite"
        assert call["config"].thinking_config.thinking_level == types.ThinkingLevel.MINIMAL
        assert call["config"].thinking_config.thinking_budget is None

    @pytest.mark.asyncio
    async def test_reformat_helper(self) -> None:
        # FILL IN: _wired_client(reformat_model="gemini-3.5-flash-lite"), await
        # client._reformat_to_structured("a is one", _RichOutput), then _assert_minimal — bounded by AC6

    @pytest.mark.asyncio
    @pytest.mark.parametrize("stream", [False, True])
    async def test_two_phase_inline_sites(self, stream: bool) -> None:
        client, sdk, _chat = _wired_client("plain prose", with_tool=True, reformat_model="gemini-3.5-flash-lite")
        client._reformat_to_structured = AsyncMock(wraps=client._reformat_to_structured)
        kwargs = {"model": "gemini-3.8-flash", "use_tools": True, "structured_output": _RichOutput}
        # FILL IN: consume ask_stream("hi", **kwargs) when stream, else await ask("hi", **kwargs) — bounded by AC6
        client._reformat_to_structured.assert_not_awaited()
        self._assert_minimal(sdk)
```
**Why this shape**: `_wired_client` covers the four call shapes with one mock, so each test states only what it checks.
`AsyncMock(wraps=...)` keeps the helper working while proving that the inline site ran instead.

### FILL IN checklist
- [ ] `test_ask_stream_forwards_budget` — body; bounded by AC1
- [ ] `test_invoke_forwards_budget_single_call` — body; bounded by AC1
- [ ] `test_reformat_helper` — body; bounded by AC6
- [ ] `test_two_phase_inline_sites` — the stream / non-stream call; bounded by AC6

---

## Acceptance Criteria

- [ ] `tests/clients/test_invoke_max_tokens.py` passes completely (AC5, AC7)
- [ ] Forwarding is asserted for `ask`, `ask_stream` and both `invoke` paths (AC1)
- [ ] All three reformat sites are asserted to send `ThinkingLevel.MINIMAL` (AC6)
- [ ] No production file changes
- [ ] `ruff check` reports no new finding in either file

---

## Validation Commands

- `pytest tests/clients/test_invoke_max_tokens.py -q`
- `pytest packages/ai-parrot-client-google/tests/unit/test_gemini4_capabilities.py -q`

Run with `PYTHONPATH=packages/ai-parrot-client-google/src:packages/ai-parrot/src`.

---

## Test Specification

The task is the test specification: see the blueprint. Nine new test cases and one corrected row.

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug google-thinking-budget-policy --feature-id FEAT-1012`).
2. Run the first validation command before editing: exactly one test must fail,
   `test_thinking_config_selection[gemini-3.5-flash-False-False]`.
3. Implement from the blueprint and complete every `# FILL IN:` marker.
4. Commit only the two files listed above, then close the task with
   `parrot sdd task close TASK-6390 google-thinking-budget-policy verified`.

---

## Completion Note


- Task: TASK-6390
- Feature: google-thinking-budget-policy
- Implementation SHA: 15830e984dce2fb604592bf8857ff3abfeed73b1
- Closed at (UTC): 2026-12-12T00:53:15+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi · Backend: nova · Model: moonshotai.kimi-k2.5 · Attempts: 1 · Duration: 190.6s · Tokens: 693665 in / 3642 out |
