# TASK-5753: Route beta payloads and context-window batches correctly

**Feature**: FEAT-911 — Anthropic SDK upgrade and Claude Fable 5.2 in AnthropicClient
**Spec**: `sdd/specs/anthropic-upgrade.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-5752
**Assigned-to**: unassigned

## Context

Implement spec §3 M4. Stable SDK Messages methods reject betas/fallbacks; batch betas belong on the envelope, never request params.

## Scope

- Add BETA_PAYLOAD_KEYS and _messages_resource; choose beta only for truthy beta/fallback payloads and an available beta namespace.
- Otherwise remove both beta-only keys, warn once naming dropped keys when present, and select stable messages.
- Sanitize then select the resource in _sdk_create/_sdk_stream, preserving asynchronous create and synchronous stream-context creation.
- Move context_1m beta out of batch request params into beta.messages.batches.create(betas=..., requests=...). Preserve ordinary batch behavior.

**NOT in scope**: Other FEAT-911 modules, shared AbstractClient changes, unrelated refactors, live provider tests, or default-model changes.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py` | MODIFY | Messages dispatch and batch envelope |
| `packages/ai-parrot-client-anthropic/tests/unit/test_sdk_dispatch.py` | CREATE | Offline endpoint-selection and batch-shape tests |

## Codebase Contract (Anti-Hallucination)

Verified against `2d4165d9cc` on `dev`, 2026-11-30. Refresh locations/anchors after dependency tasks land;
preserve their changes. Existing references below are read-only unless listed in the target table.

### Verified Imports

```python
from typing import Any, AsyncIterator, Dict, List, Literal, Optional, Sequence, Union  # stdlib; client.py:3
from types import SimpleNamespace  # stdlib; verified import
from unittest.mock import AsyncMock, MagicMock  # stdlib; existing multiround tests:16
import pytest  # existing multiround tests:15
from parrot.clients.anthropic import AnthropicClient  # package __init__.py:1
from parrot.clients.anthropic.models import ClaudeModel  # models.py:4
from parrot.models.responses import AIMessage  # responses.py:94
```
```python
from parrot.clients.base import BatchRequest  # base.py dataclass; runtime signature verified
```

### Existing Signatures to Use

`packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py:387`: `async def _sdk_create(self, payload: dict)`; `:391`: `def _sdk_stream(self, payload: dict)`; `:1232`: `async def batch_ask(self, requests: List[BatchRequest], context_1m: bool = False) -> List[AIMessage]`.
`BatchRequest(custom_id: str, params: Dict[str, Any]) -> None` was verified by inspect.signature. Installed SDK 2.6.0 stable AsyncMessages.create/stream have neither betas nor fallbacks; beta methods have both. TASK-5752 changes the sanitizer in this same file, so preserve that implementation.

Reuse the SDK mocking shape from `packages/ai-parrot-client-anthropic/tests/unit/test_claude_multiround_usage.py:51`: replace the backend build_client with AsyncMock and translate_model with identity, so _ensure_client does not create a real transport. Use SimpleNamespace(beta=None, messages=...) for the missing-beta case; an unconstrained MagicMock invents a beta attribute. Mock stream context managers, text_stream and get_final_message; no network, sleep or real_llm tests.

### Does NOT Exist

- _messages_resource and BETA_PAYLOAD_KEYS are introduced here.
- Stable messages.create/stream do not accept betas or fallbacks.
- The dispatch test file does not exist yet.

### Exact Contract Symbols

- `sym:packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py#AnthropicClient`
- `sym:packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py#AnthropicClient._sdk_create`
- `sym:packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py#AnthropicClient._sdk_stream`
- `sym:packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py#AnthropicClient.batch_ask`
- `sym:packages/ai-parrot/src/parrot/clients/base.py#BatchRequest`

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-client-anthropic/tests/unit/test_sdk_dispatch.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py#AnthropicClient",
    "sym:packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py#AnthropicClient._sdk_create",
    "sym:packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py#AnthropicClient._sdk_stream",
    "sym:packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py#AnthropicClient.batch_ask",
    "sym:packages/ai-parrot/src/parrot/clients/base.py#BatchRequest"
  ]
}
```

## Implementation Notes

**Parallelism**: TASK-5752 modifies the same client.py and its _sanitize_payload_for_model implementation; this task preserves those edits while replacing _sdk_create/_sdk_stream.

Use the shared main-checkout virtualenv without modifying it. In the feature worktree, set
`PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-client-anthropic/src:packages/ai-parrot-client-amazon/src`
before validation so changed namespace packages resolve from the worktree. Keep logs under `artifacts/logs/`.
Format changed Python with black (120 columns), lint with ruff, and keep every completed file free of blueprint placeholders.
Blueprint fragments are scoped edits, not replacements for the rest of an existing file.

## Implementation Blueprint

### Steps (in order)

1. Implement resource selection after the existing sanitizer — beta selection must see the actual payload that will be sent.
2. Make stream selection return the SDK context manager without awaiting it — ask_stream uses async with on this return value.
3. Construct copied batch params and remove beta-only fields there — provider batch params cannot accept them and input requests must remain unchanged.
4. Select the batch resource for context_1m and keep polling/results behavior compatible — avoid an unrelated batch lifecycle rewrite.
5. Test fake endpoints and batch capture — prove unsupported SDK keywords never reach stable methods.

### `packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py` (MODIFY)

- `async def _sdk_create(self, payload: dict):` — `packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py:387`; occurrences: 1 (`grep -F -c`).
- `def _sdk_stream(self, payload: dict):` — `packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py:391`; occurrences: 1 (`grep -F -c`).
- `batch = await self.client.messages.batches.create(**batch_payload)` — `packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py:1250`; occurrences: 1 (`grep -F -c`).

```python
# INSERT helper near _sdk_create and retain the existing sanitizer from TASK-5752:
BETA_PAYLOAD_KEYS: tuple = ("betas", "fallbacks")

def _messages_resource(self, payload: dict) -> Any:
    """Select a Messages resource and remove unsupported beta-only keys."""
    # FILL IN: beta only when a beta key is truthy and beta namespace exists.
    # Otherwise pop both keys, warn once if any were present, return stable (AC-1).

async def _sdk_create(self, payload: dict) -> Any:
    """Sanitize and dispatch a non-streaming Messages request."""
    payload = self._sanitize_payload_for_model(payload)
    return await self._messages_resource(payload).create(**payload)

def _sdk_stream(self, payload: dict) -> Any:
    """Sanitize and return the selected SDK streaming context manager."""
    payload = self._sanitize_payload_for_model(payload)
    return self._messages_resource(payload).stream(**payload)

# MODIFY batch_ask at the existing batch_payload and create anchors:
# FILL IN: copy each req.params, strip betas/fallbacks, then sanitize (AC-3).
# With context_1m and beta available, pass betas=["context-1m-2025-08-07"]
# at the batch envelope and create with beta.messages.batches.
# Without beta, warn and use stable batches without beta-only keys.
# Keep the public signature and existing polling/results processing.
```

**Why**: The stable default is preserved while beta payloads reach an endpoint that accepts them. Batch fallback injection remains forbidden.

### `packages/ai-parrot-client-anthropic/tests/unit/test_sdk_dispatch.py` (CREATE)

Verified absent at planning time; create this file.

```python
"""Offline endpoint routing and Message Batch payload contracts for FEAT-911."""
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from typing import Any
import pytest
from parrot.clients.anthropic import AnthropicClient
from parrot.clients.base import BatchRequest

@pytest.fixture
def client() -> AnthropicClient:
    """Return a client without creating a real SDK connection."""
    return AnthropicClient(api_key="test-key")

@pytest.mark.asyncio
async def test_sdk_create_uses_stable_resource_by_default(client: AnthropicClient) -> None:
    """An ordinary payload never touches beta Messages."""
    # FILL IN: bind a fake SDK, call _sdk_create and assert exact endpoint/kwargs (AC-1).

@pytest.mark.asyncio
async def test_sdk_create_routes_betas_to_beta_resource(client: AnthropicClient) -> None:
    """The context flag reaches beta Messages intact."""
    # FILL IN: capture betas plus sanitized kwargs, with stable endpoint unused (AC-1).

def test_sdk_stream_routes_betas_to_beta_resource(client: AnthropicClient) -> None:
    """Stream dispatch selects the same resource without awaiting its context manager."""
    # FILL IN: identity-check the returned context manager (AC-2).

@pytest.mark.asyncio
async def test_dispatch_drops_beta_keys_without_beta_namespace(client: AnthropicClient) -> None:
    """A beta-less SDK receives a clean stable payload and one warning."""
    # FILL IN: beta=None and missing attribute cases; verify removed keys (AC-1).

@pytest.mark.asyncio
async def test_batch_ask_context_1m_uses_beta_batches(client: AnthropicClient) -> None:
    """Batch beta flags are top-level and source params stay unchanged."""
    # FILL IN: capture create kwargs before polling with a sentinel exception (AC-3).
```

**Why**: The tests are wholly local; a sentinel at batch create avoids poll/download I/O while validating the real request-building path.

### FILL IN checklist

- [ ] Implement both resource-selection branches and warning behavior (AC-1).
- [ ] Rewrite batch envelope and preserve source params (AC-3).
- [ ] Complete SDK fakes, falsey-key and fallbacks-only coverage, and an ask(context_1m=True) integration test (AC-1–3).

## Acceptance Criteria

- [ ] **AC-1**: No beta/fallback keys routes to stable create/stream. Truthy betas or fallbacks routes to beta. Missing beta removes both keys with one warning; falsey keys never leak to stable methods.
- [ ] **AC-2**: ask(context_1m=True) reaches beta create; stream returns the selected context manager and all sanitizer behavior remains.
- [ ] **AC-3**: context_1m batches put betas only on the beta batch envelope, no per-request betas/fallbacks survive, caller params remain unchanged, and stable batches remain supported without beta.
- [ ] **AC-4**: All new tests run offline on installed SDK 2.6.0 and use no real network.

## Validation Commands

- `pytest packages/ai-parrot-client-anthropic/tests/unit/test_sdk_dispatch.py -q`


## Test Specification

Implement the five named tests above plus stable stream, fallbacks-only dispatch, falsey keys, public ask(context_1m=True), and batch-without-beta cases. Batch input mutation is a regression assertion.

## Agent Instructions

1. Use `$sdd-start TASK-5753` in the feature worktree; verify dependencies are done in the per-spec index.
2. Read the spec and refresh this task's contracts against dependency commits before editing.
3. Implement only declared targets, completing all blueprint checklist items and preserving other writers' changes.
4. Run declared validation and every additional acceptance gate; inspect formatting/lint results for changed files.
5. Commit only scoped implementation files. Use `parrot sdd task finalize` with real TaskCompletionEvidence and
   the exact implementation HEAD; let it own the Completion Note and active-to-completed move.
6. Commit finalized SDD state. Do not manually move this task or use legacy close_task.sh.

## Completion Note


- Task: TASK-5753
- Feature: anthropic-upgrade
- Implementation SHA: 041867a61936c847e68d1baf897e84f383057b15
- Closed at (UTC): 2026-12-01T00:11:55+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra · Attempts: 1 · Duration: 359.3s · Tokens: n/a |
