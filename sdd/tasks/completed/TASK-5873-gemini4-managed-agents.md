# TASK-5873: GeminiClient managed-agent invocation and streaming

**Feature**: FEAT-937 — Gemini 4 Native Client (GeminiClient)
**Spec**: `sdd/specs/gemini4-carbon-compat.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-5872
**Assigned-to**: unassigned

## Context

Implement §3 Module 3 of FEAT-937: GeminiClient managed-agent invocation and streaming.
This is one bounded slice of the approved feature. The complete feature remains gated by spec AC 1–AC 9.

## Scope

**Ladder**: R7 · reuses `GoogleGenAIClient` (`get_client`, `_ensure_client`, `close`, `_execute_tool`, `_prepare_tool_json_schema`, `_register_sanitized_name`, `OutputScrubber`, `GenerationBudget`) — verified: `packages/ai-parrot-client-google/src/parrot/clients/google/client.py:110,851,886,1029,1105,1214,2370`; `AbstractClient` (`bind_request_tools`, `reset_request_tools`, `_current_request_tools`, `_get_structured_config`, `_parse_structured_output`, `_resolve_max_tokens`, `_resolve_invoke_model`, `_resolve_invoke_max_tokens`) — verified: `packages/ai-parrot/src/parrot/clients/base.py:1785,1790,1817,1974,2205,2266,2359,2768`; `google-genai>=3.6.1` (`pyproject.toml:39`). No Gemini-4-only Interactions/Managed-Agent client exists: Does NOT Exist `parrot.clients.google.GeminiClient` (query: `rg -n "class GeminiClient" packages/`), `run_managed_agent` (query: `rg -n "def run_managed_agent" packages/`), `aio.environments` (query: `rg -n "aio\.environments" packages/`) · est. ~340 LOC

- Serialize ManagedAgent enums, typed/dict agent_config and environment configuration through public wire dictionaries — preserve Antigravity and Deep Research config variants.
- Validate model overrides from both explicit model and agent_config; send the model inside agent_config instead of a conflicting top-level model — managed requests target agent.
- Propagate environment_id into the structured environment and previous_interaction_id into create; return agent/status/interaction_id/environment_id metadata — callers need stable remote sandbox continuity.
- Reuse request-tool isolation, async media preparation, output scrubbing, budget admission and continuation normalization — managed execution must obey the same client guarantees.
- For stream_managed_agent use the bounded producer queue and cleanup from ask_stream; preserve continuation hops and one terminal AIMessage — server-hosted tools do not remove local stream lifetime concerns.
- Set store=True for background runs and leave environment SDK creation lazy — normal ask/constructor must not provision sandboxes.

**NOT in scope**: Changes to legacy GoogleGenAIClient or AbstractClient, legacy model migrations,
new dependencies, new public APIs beyond the spec skeletons, or files outside this task table.
Module LOC estimates above are for the whole module, not an allowance per slice.

**Parallelism**: TASK-5872 is the preceding writer of gemini4.py/test_gemini4_client.py; managed methods consume the established ask_stream lifecycle and IO models from TASK-5868.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-client-google/src/parrot/clients/google/gemini4.py` | MODIFY | Scoped implementation for this deliverable |
| `packages/ai-parrot-client-google/tests/unit/test_gemini4_client.py` | MODIFY | Scoped tests for this deliverable |

## Codebase Contract (Anti-Hallucination)

Verified against `4ce9b02b2ce4fc7b6d2501c7bb61971ff03ea9f3` after syncing dev on 2026-12-02. Existing-file anchors were re-counted
with `grep -Fxc`. Future MODIFY targets are explicitly dependency-produced, not claimed as present
on this base; re-read/re-count them after dependencies land and update stale task anchors first.

### Verified Imports

```python
from pathlib import Path
from typing import Any, AsyncIterator, Callable, Dict, List, Literal, Optional, Sequence, Tuple, Union
from enum import Enum
import asyncio
import base64
import contextlib
import json
import mimetypes
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
import pytest
from pydantic import BaseModel, Field, model_validator
import asyncio
import contextlib
import json
from pathlib import Path
from typing import Any, AsyncIterator, Dict, List, Literal, Optional, Sequence, Union
from google.genai import errors as genai_errors
from parrot.memory.render import HistoryMessage
from parrot.models import AIMessage, StructuredOutputConfig, CompletionUsage, ToolCall
from parrot.models.responses import InvokeResult
from parrot.exceptions import InvokeError
from parrot.core.exceptions import HumanInteractionInterrupt
from .client import GoogleGenAIClient
from .models import Gemini4Model, ManagedAgent
from .gemini4_io import EnvironmentConfig, InteractionHandle, ManagedAgentConfig, MediaInput
from . import gemini4_io
# Same-module declarations/earlier-task exports: names are fixed by the §3 skeleton;
# verify dependency completion before importing them at implementation time.
```

Standard-library imports are runtime-provided. pytest is declared in root pyproject.toml,
Pydantic v2 in packages/ai-parrot/pyproject.toml, and google-genai>=3.6.1 in the Google package
manifest. SDK 3.6.1 was inspected locally. Imports of symbols created by this feature are
prospective contracts from the named prerequisite tasks; they are not existing base symbols.

### Existing Signatures to Use

- `packages/ai-parrot-client-google/src/parrot/clients/google/client.py:110` — `class GoogleGenAIClient(AbstractClient, GoogleGeneration, GoogleAnalysis)`.
- `packages/ai-parrot-client-google/src/parrot/clients/google/client.py:193` — `def GoogleGenAIClient.__init__(self, vertexai: bool=False, model_garden: bool=False, reformat_model: Optional[Union[str, GoogleModel]]=None, combined_call_prefixes: Optional[tuple[str, ...]]=None, prompt_schema_prefixes: Optional[tuple[str, ...]]=None, generation_budget: Optional[GenerationBudget]=None, thinking_level: Optional[Union[str, Any]]=None, **kwargs)`.
- `packages/ai-parrot-client-google/src/parrot/clients/google/client.py:886` — `async def GoogleGenAIClient.get_client(self, model: str=None, **kwargs) -> genai.Client`.
- `packages/ai-parrot-client-google/src/parrot/clients/google/client.py:2370` — `async def GoogleGenAIClient._execute_tool(self, tool_name: str, parameters: Dict[str, Any], tool_context: Optional[Dict[str, Any]]=None) -> Any`.
- `packages/ai-parrot-client-google/src/parrot/clients/google/client.py:1105` — `def GoogleGenAIClient._register_sanitized_name(self, original: str) -> str`.
- `packages/ai-parrot-client-google/src/parrot/clients/google/client.py:1214` — `def GoogleGenAIClient._prepare_tool_json_schema(self, schema: dict, *, is_root: bool=True) -> dict`.
- `packages/ai-parrot/src/parrot/clients/base.py:1785` — `def AbstractClient.bind_request_tools(self, tools: Optional[Iterable[Any]]) -> 'Token'`.
- `packages/ai-parrot/src/parrot/clients/base.py:1790` — `def AbstractClient.reset_request_tools(self, token: 'Token') -> None`.
- `packages/ai-parrot/src/parrot/clients/base.py:1817` — `def AbstractClient._current_request_tools(self) -> Dict[str, Any]`.
- `packages/ai-parrot/src/parrot/clients/base.py:1974` — `def AbstractClient._get_structured_config(self, structured_output: Union[type, StructuredOutputConfig, None]) -> Optional[StructuredOutputConfig]`.
- `packages/ai-parrot/src/parrot/clients/base.py:2266` — `def AbstractClient._resolve_max_tokens(self, max_tokens: Optional[int]=None, model: Optional[str]=None, *, for_invoke: bool=False) -> Optional[int]`.
- `packages/ai-parrot/src/parrot/clients/base.py:2768` — `async def AbstractClient._parse_structured_output(self, response_text: str, structured_output: StructuredOutputConfig, *, finish_reason: Any=None, model: Optional[str]=None) -> Any`.
- `packages/ai-parrot/src/parrot/models/responses.py:94` — `class AIMessage(BaseModel)`.
- `packages/ai-parrot/src/parrot/models/basic.py:48` — `class CompletionUsage(BaseModel)`.
- `packages/ai-parrot/src/parrot/models/basic.py:289` — `def CompletionUsage.__add__(self, other: Any) -> 'CompletionUsage'`.
- `packages/ai-parrot/src/parrot/models/basic.py:23` — `class ToolCall(BaseModel)`.
- `packages/ai-parrot/src/parrot/memory/render.py:55` — `class HistoryMessage()`.
- `packages/ai-parrot/src/parrot/core/exceptions.py:12` — `class HumanInteractionInterrupt(ParrotError)`.
- `packages/ai-parrot-client-google/src/parrot/clients/google/budget.py:163` — `async def GenerationBudget.reserve(self, *, request_bytes: int, output_tokens: int) -> None`.
- `packages/ai-parrot/src/parrot/security/redaction.py:183` — `def OutputScrubber.scrub(self, value: Any, tool_name: Optional[str]=None) -> Any`.

### Async SDK surface (locally inspected google-genai 3.6.1)

- `await sdk.aio.interactions.create(*, automatic_continuation=None, timeout=None, **body)` returns Interaction or AsyncStream.
- `await sdk.aio.interactions.get(id, *, include_input=None, stream=False, timeout=None)`; `cancel(id)` and `delete(id)` are async.
- `await sdk.aio.environments.create(**kwargs)` and `delete(**kwargs)` are async public wrappers.
- `await sdk.aio.environments.files.upload(*, path, file, environment_id=None, mime_type=None, overwrite=None)`.
- `await sdk.aio.environments.files.download(*, path, environment_id=None)` returns bytes; `files.list(**kwargs)` is async.
- `genai_errors.ContinuationInterruptedError(message, *, partial_interaction=None, continuation_token=None, interaction_id=None, continuation_ids=None)` preserves partial state.
- Pass public wire dictionaries; never import private `_gaos` or the SDK's internal HTTP implementation.

### Stream parser contract (added at orchestration)

- `parse_sse_event` (gemini4_io.py, TASK-5868 + review fix 190a4744fb): a function call streams as a `step.start` entry `{call_id, name, arguments, index}` in `ParsedSSEEvent.function_calls`, followed by `step.delta` entries `{index, arguments_delta}`. Concatenate the fragments per `index` and JSON-decode them as that call's arguments (keep the initial `arguments` when no fragment arrives) before executing the tool.

### Client contract (added at orchestration)

- `GeminiClient` (gemini4.py, TASK-5869 + review fix d8e6834bbf): resolve function tools with `self._resolve_function_sources(tools)` gated by `use_tools if use_tools is not None else bool(tools) or self.enable_tools`; send every `function_result.result` through `self._wire_tool_result(...)`; the structured `response_format` is `self._build_response_format(...)` (SDK `TextResponseFormat` shape). `InvokeError` is already imported from `parrot.exceptions`. Validate new wire dictionaries against the SDK types in tests.

### Does NOT Exist

- GoogleGenAIClient.run_managed_agent does not exist; private SDK _gaos imports and server-side agent CRUD are out of scope.
- No changes to `parrot/` at repository root: source belongs under `packages/<dist>/src/`.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-client-google/src/parrot/clients/google/gemini4.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-client-google/tests/unit/test_gemini4_client.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-client-google/src/parrot/clients/google/client.py#GoogleGenAIClient",
    "sym:packages/ai-parrot-client-google/src/parrot/clients/google/client.py#GoogleGenAIClient.__init__",
    "sym:packages/ai-parrot-client-google/src/parrot/clients/google/client.py#GoogleGenAIClient.get_client",
    "sym:packages/ai-parrot-client-google/src/parrot/clients/google/client.py#GoogleGenAIClient._execute_tool",
    "sym:packages/ai-parrot-client-google/src/parrot/clients/google/client.py#GoogleGenAIClient._register_sanitized_name",
    "sym:packages/ai-parrot-client-google/src/parrot/clients/google/client.py#GoogleGenAIClient._prepare_tool_json_schema",
    "sym:packages/ai-parrot/src/parrot/clients/base.py#AbstractClient.bind_request_tools",
    "sym:packages/ai-parrot/src/parrot/clients/base.py#AbstractClient.reset_request_tools",
    "sym:packages/ai-parrot/src/parrot/clients/base.py#AbstractClient._current_request_tools",
    "sym:packages/ai-parrot/src/parrot/clients/base.py#AbstractClient._get_structured_config",
    "sym:packages/ai-parrot/src/parrot/clients/base.py#AbstractClient._resolve_max_tokens",
    "sym:packages/ai-parrot/src/parrot/clients/base.py#AbstractClient._parse_structured_output",
    "sym:packages/ai-parrot/src/parrot/models/responses.py#AIMessage",
    "sym:packages/ai-parrot/src/parrot/models/basic.py#CompletionUsage",
    "sym:packages/ai-parrot/src/parrot/models/basic.py#CompletionUsage.__add__",
    "sym:packages/ai-parrot/src/parrot/models/basic.py#ToolCall",
    "sym:packages/ai-parrot/src/parrot/memory/render.py#HistoryMessage",
    "sym:packages/ai-parrot/src/parrot/core/exceptions.py#HumanInteractionInterrupt",
    "sym:packages/ai-parrot-client-google/src/parrot/clients/google/budget.py#GenerationBudget.reserve",
    "sym:packages/ai-parrot/src/parrot/security/redaction.py#OutputScrubber.scrub"
  ]
}
```

## Implementation Notes

Follow the exact §3 signatures, field defaults and return types; private implementation helpers
may remain local to the declared module, but no additional public symbol/file/dependency is allowed.
All network operations are async. Use self.logger for client diagnostics without credential/payload
leaks. Complete implementations contain no FILL IN markers or placeholders. Preserve existing tests.


## Implementation Blueprint

### Steps (in order)

1. Serialize ManagedAgent enums, typed/dict agent_config and environment configuration through public wire dictionaries — preserve Antigravity and Deep Research config variants.
2. Validate model overrides from both explicit model and agent_config; send the model inside agent_config instead of a conflicting top-level model — managed requests target agent.
3. Propagate environment_id into the structured environment and previous_interaction_id into create; return agent/status/interaction_id/environment_id metadata — callers need stable remote sandbox continuity.
4. Reuse request-tool isolation, async media preparation, output scrubbing, budget admission and continuation normalization — managed execution must obey the same client guarantees.
5. For stream_managed_agent use the bounded producer queue and cleanup from ask_stream; preserve continuation hops and one terminal AIMessage — server-hosted tools do not remove local stream lifetime concerns.
6. Set store=True for background runs and leave environment SDK creation lazy — normal ask/constructor must not provision sandboxes.

### `packages/ai-parrot-client-google/src/parrot/clients/google/gemini4.py` (MODIFY)

```python
# Planned anchor after TASK-5869: class GeminiClient(GoogleGenAIClient):
# occurrences: expected 1 AFTER dependency; currently file absent on base.
# Re-read and grep -Fxc after dependency lands; refresh this anchor before editing.
# Insert managed-agent methods inside GeminiClient.
    async def run_managed_agent(
        self,
        prompt: str,
        *,
        agent: Union[str, ManagedAgent] = ManagedAgent.ANTIGRAVITY,
        agent_config: Optional[Union[ManagedAgentConfig, Dict[str, Any]]] = None,
        model: Optional[Union[str, Gemini4Model]] = None,
        environment: Optional[Union[str, EnvironmentConfig]] = "remote",
        environment_id: Optional[str] = None,
        previous_interaction_id: Optional[str] = None,
        system_instruction: Optional[str] = None,
        files: Optional[List[Union[str, Path]]] = None,
        media: Optional[Sequence[MediaInput]] = None,
        tools: Optional[List[Dict[str, Any]]] = None,
        background: bool = False,
        max_total_tokens: Optional[int] = None,
        timeout: Optional[float] = None
    ) -> AIMessage:
        """Invoke a Google Managed Agent (Antigravity / Deep Research) asynchronously."""
        # FILL IN: implement per task steps and AC 2, AC 5.
    async def stream_managed_agent(
        self,
        prompt: str,
        *,
        agent: Union[str, ManagedAgent] = ManagedAgent.ANTIGRAVITY,
        agent_config: Optional[Union[ManagedAgentConfig, Dict[str, Any]]] = None,
        model: Optional[Union[str, Gemini4Model]] = None,
        environment: Optional[Union[str, EnvironmentConfig]] = "remote",
        environment_id: Optional[str] = None,
        previous_interaction_id: Optional[str] = None,
        system_instruction: Optional[str] = None,
        files: Optional[List[Union[str, Path]]] = None,
        media: Optional[Sequence[MediaInput]] = None,
        tools: Optional[List[Dict[str, Any]]] = None,
        max_total_tokens: Optional[int] = None,
        timeout: Optional[float] = None
    ) -> AsyncIterator[Union[str, AIMessage]]:
        """Stream text deltas and terminal ``AIMessage`` from a Google Managed Agent."""
        # FILL IN: implement per task steps and AC 2, AC 5.
```

**Why**: This block fixes the spec-declared shape and edit boundary. Complete only the task
behavior described above; preserve predecessor implementations and unrelated existing code.

### `packages/ai-parrot-client-google/tests/unit/test_gemini4_client.py` (MODIFY)

```python
# Planned anchor after TASK-5869: async def test_gemini_client_ask_multiturn_tools_and_structured(monkeypatch: pytest.MonkeyPatch) -> None:
# occurrences: expected 1 AFTER dependency; currently file absent on base.
# Re-read and grep -Fxc after dependency lands; refresh this anchor before editing.
# Append managed-agent regressions reusing the event/SDK fixtures.
@pytest.mark.asyncio
async def test_gemini_client_managed_agent_antigravity_and_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify the task acceptance criteria with deterministic local fixtures."""
    # FILL IN: assertions and fixtures from Test Specification; no live provider calls.
```

**Why**: This block fixes the spec-declared shape and edit boundary. Complete only the task
behavior described above; preserve predecessor implementations and unrelated existing code.

### FILL IN checklist

- [ ] `packages/ai-parrot-client-google/src/parrot/clients/google/gemini4.py` — complete the scoped behavior and assertions, bounded by the acceptance criteria below.
- [ ] `packages/ai-parrot-client-google/tests/unit/test_gemini4_client.py` — complete the scoped behavior and assertions, bounded by the acceptance criteria below.
- [ ] Reverify dependency-produced symbols/anchors before edits; keep all §3 signature defaults unchanged.
- [ ] Remove all blueprint gaps from final code and run the task validation commands.

## Acceptance Criteria

- [ ] Antigravity, Deep Research and explicit string agent IDs reach aio.interactions.create with correct native config.
- [ ] Typed and dict configs reject inactive model overrides and preserve max_total_tokens/system_instruction.
- [ ] Both methods preserve sandbox continuity and async request scoping; streaming and background behavior match §3.
- [ ] Task-specific validation passes; Python changes pass black (120 columns) and ruff check.
- [ ] Only declared files change; no unfinished placeholders or regressions to existing APIs (AC 8, AC 9).

## Validation Commands

- `pytest packages/ai-parrot-client-google/tests/unit/test_gemini4_client.py -q`

## Test Specification

Test all ManagedAgent enum variants, raw agent string, typed/dict configurations, invalid model inside dict, environment="remote" and persistent environment_id, previous_interaction_id, background store, max tokens, system instruction, async stream cancellation and continuation metadata.

Run inside the feature worktree with the shared environment activated and
`PYTHONPATH=packages/ai-parrot-client-google/src:packages/ai-parrot/src` so imports select this branch.
Save logs in `artifacts/logs/FEAT-937/` as repository rules require. Never run uv sync in a worktree.
The feature-wide cached contract is separate from this task's own validation commands.

## Agent Instructions

1. Use `$sdd-start TASK-5873` to provision/use the implementation worktree; never implement on dev.
2. Read the spec and confirm dependencies are done in `sdd/tasks/index/gemini4-carbon-compat.json`.
3. Verify imports/signatures/anchors, update the task contract if dependencies changed them, then implement only the declared files.
4. Run this task's validation commands and formatting/lint checks. Stage only scoped files and commit.
5. Finalize with `parrot sdd task finalize`, real TaskCompletionEvidence and the exact implementation HEAD;
   inspect and commit the resulting SDD state. Do not manually move the task or write its Completion Note.

### Redaction and stream contract (added after TASK-5871 review)

- Redaction is opt-in: use `self._maybe_scrub(value, tool_name=...)`, never `self._scrubber.scrub` directly (spec: only when `enable_redaction` is True).
- The SDK stream is an `AsyncStream` with `close()` and no `aclose()`: close it with `async with self._closing_stream(stream)`.
- Shape test fakes after the installed SDK classes; read the class before relying on a method.

## Completion Note


- Task: TASK-5873
- Feature: gemini4-carbon-compat
- Implementation SHA: 237cb2c4972fd10b44f946bd6115ce4510ecee54
- Closed at (UTC): 2026-12-02T18:17:49+00:00
- Fix commits: 237cb2c4972fd10b44f946bd6115ce4510ecee54

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 646.1s · Tokens: n/a · Feedback: coder-feedback:e32db461fa8f3ed38f0110e1 (fixed in 237cb2c4972f, 26 tests passed) |
