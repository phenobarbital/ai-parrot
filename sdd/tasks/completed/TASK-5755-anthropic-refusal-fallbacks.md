# TASK-5755: Add opt-in server-side refusal fallbacks and served-model metadata

**Feature**: FEAT-911 — Anthropic SDK upgrade and Claude Fable 5.2 in AnthropicClient
**Spec**: `sdd/specs/anthropic-upgrade.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-5754
**Assigned-to**: unassigned

## Context

Implement spec §3 M6. Direct-backend callers may explicitly opt into provider refusal fallback routing without changing default requests.

## Scope

- Add keyword-only refusal_fallbacks after region_prefix: None, "default", or sequence of strings/ClaudeModel members.
- Normalize configured enum members to ids; ignore the option on bedrock/aws with one construction warning after the logger exists.
- Decorate only eligible direct single-message requests, before sanitizer and beta resource selection; preserve caller fallbacks and deduplicate the beta flag.
- Extract the last fallback content block from SDK object/dict responses, accepting from/from_ aliases; record refusal_fallback metadata and the answering model in returned AIMessage.

**NOT in scope**: Other FEAT-911 modules, shared AbstractClient changes, unrelated refactors, live provider tests, or default-model changes.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py` | MODIFY | Constructor, payload decoration and served-model attribution |
| `packages/ai-parrot-client-anthropic/tests/unit/test_refusal_fallbacks.py` | CREATE | Offline opt-in and response metadata tests |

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

### Existing Signatures to Use

`packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py:133-146` existing constructor parameters end at region_prefix and **kwargs; no existing positional parameter changes. `self._backend_name` assigned :181; `super().__init__(**kwargs)` :237 initializes the base logger. `_model_str` :311 normalizes ClaudeModel members. `_sdk_create/_sdk_stream` are modified by TASK-5753; refusal helpers come from TASK-5754.
Installed `anthropic.types.beta.BetaFallbackBlock` fields are from_ (alias "from"), to, trigger, type. `packages/ai-parrot/src/parrot/models/responses.py:619` factory uses the explicit model argument; callers must supply/assign the served model.

Reuse the SDK mocking shape from `packages/ai-parrot-client-anthropic/tests/unit/test_claude_multiround_usage.py:51`: replace the backend build_client with AsyncMock and translate_model with identity, so _ensure_client does not create a real transport. Use SimpleNamespace(beta=None, messages=...) for the missing-beta case; an unconstrained MagicMock invents a beta attribute. Mock stream context managers, text_stream and get_final_message; no network, sleep or real_llm tests.

### Does NOT Exist

- refusal_fallbacks, _apply_refusal_fallbacks, _fallback_details and fallback constants are new.
- No server-side fallbacks on Bedrock/AWS or Message Batches are enabled by this feature.
- No client-side BetaRefusalFallbackMiddleware is used.

### Exact Contract Symbols

- `sym:packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py#AnthropicClient`
- `sym:packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py#AnthropicClient.__init__`
- `sym:packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py#AnthropicClient._model_str`
- `sym:packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py#AnthropicClient._sdk_create`
- `sym:packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py#AnthropicClient._sdk_stream`
- `sym:packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/models.py#ClaudeModel`
- `sym:packages/ai-parrot/src/parrot/models/responses.py#AIMessageFactory.from_claude`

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
      "path": "packages/ai-parrot-client-anthropic/tests/unit/test_refusal_fallbacks.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py#AnthropicClient",
    "sym:packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py#AnthropicClient.__init__",
    "sym:packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py#AnthropicClient._model_str",
    "sym:packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py#AnthropicClient._sdk_create",
    "sym:packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py#AnthropicClient._sdk_stream",
    "sym:packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/models.py#ClaudeModel",
    "sym:packages/ai-parrot/src/parrot/models/responses.py#AIMessageFactory.from_claude"
  ]
}
```

## Implementation Notes

**Parallelism**: TASK-5754 edits the same client.py and introduces refusal handling used by the final-response paths. TASK-5753 beta routing is available transitively; TASK-5751 model enum is available transitively.

Use the shared main-checkout virtualenv without modifying it. In the feature worktree, set
`PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-client-anthropic/src:packages/ai-parrot-client-amazon/src`
before validation so changed namespace packages resolve from the worktree. Keep logs under `artifacts/logs/`.
Format changed Python with black (120 columns), lint with ruff, and keep every completed file free of blueprint placeholders.
Blueprint fragments are scoped edits, not replacements for the rest of an existing file.

## Implementation Blueprint

### Steps (in order)

1. Insert a bare * before the new constructor option, after region_prefix — this makes only the new option keyword-only and preserves all old positional arguments.
2. Normalize/store the option and warn after super().__init__ on unsupported backends — self.logger must be initialized before it is used.
3. Apply fallback decoration before sanitizer/dispatch in both SDK helpers — beta endpoint selection needs the final beta keys.
4. Extract the last fallback block and annotate plain ask/final stream output — the factory otherwise retains the requested model instead of the model that answered.
5. Test default-off, both fallback forms, unsupported backends, batching and unchanged replay — opt-in behavior must not affect other calls.

### `packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py` (MODIFY)

- `region_prefix: Optional[str] = None,` — `packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py:144`; occurrences: 1 (`grep -F -c`).
- `self._backend_name: str = backend` — `packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py:181`; occurrences: 1 (`grep -F -c`).
- `        super().__init__(**kwargs)` — `packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py:237`; occurrences: 1 (`grep -F -c`).
- `async def _sdk_create(self, payload: dict):` — `packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py:387`; occurrences: 1 (`grep -F -c`).
- `def _sdk_stream(self, payload: dict):` — `packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py:391`; occurrences: 1 (`grep -F -c`).
- `        # Create AIMessage using factory` — `packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py:770`; occurrences: 4 (`grep -F -c`).
- `        # Yield final AIMessage with full metadata` — `packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py:1186`; occurrences: 1 (`grep -F -c`).

```python
# INSERT in the __init__ signature after region_prefix, before **kwargs:
*,
refusal_fallbacks: Union[None, Literal["default"], Sequence[Union[str, ClaudeModel]]] = None,
# FILL IN: normalize/store the setting; warn after super().__init__ for non-direct (AC-1).

# INSERT AnthropicClient constants and helpers:
REFUSAL_FALLBACK_BETA: str = "server-side-fallback-2026-07-01"
REFUSAL_FALLBACK_MODEL_PREFIXES: tuple = (
    "claude-fable-5", "claude-mythos-5", "claude-opus-5", "claude-sonnet-5-5",
)

def _apply_refusal_fallbacks(self, payload: dict) -> dict:
    """Decorate eligible direct requests in place while preserving explicit fallbacks."""
    # FILL IN: None/off, backend, eligibility and existing-key guards (AC-1–2).
    # Set "default" or [{"model": id}], append beta flag once, return same dict.

@staticmethod
def _fallback_details(response: Any) -> Optional[Dict[str, str]]:
    """Read the last fallback block, accepting object from_ and dict from/from_."""
    # FILL IN: accept object/dict content; return {"from": source, "to": target} (AC-3).

# MODIFY the existing SDK helpers, retaining their current signatures:
# payload = self._apply_refusal_fallbacks(payload) BEFORE sanitization in both helpers.
# Do not call this helper from batch_ask or generic batch sanitization.
# FILL IN: after ask and final-stream factories, set metadata["refusal_fallback"]
# and model to the serving response model/fallback destination (AC-3).
```

**Why**: Only new opt-in requests move to beta. Preserve capacity-fallback metadata and replay all provider content blocks unchanged.

### `packages/ai-parrot-client-anthropic/tests/unit/test_refusal_fallbacks.py` (CREATE)

Verified absent at planning time; create this file.

```python
"""Offline opt-in fallback routing and serving-model contracts."""
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from typing import Any
import pytest
from parrot.clients.anthropic import AnthropicClient
from parrot.clients.anthropic.models import ClaudeModel
from parrot.models.responses import AIMessage

def test_fallbacks_off_by_default() -> None:
    """Default construction never decorates a request."""
    # FILL IN: request dict equality and stable resource selection (AC-1).

def test_fallbacks_default_mode() -> None:
    """Eligible direct requests receive the default provider fallback mode."""
    # FILL IN: exact payload, same dict identity and beta flag deduplication (AC-2).

def test_fallbacks_model_list() -> None:
    """Enum and string models become ordered model dictionaries."""
    # FILL IN: both member types, ordering and caller fallback preservation (AC-2).

def test_fallbacks_skipped_for_ineligible_model() -> None:
    """Haiku remains ineligible even with the option enabled."""
    # FILL IN: unchanged payload for claude-haiku-5-5 (AC-2).

def test_fallbacks_ignored_on_bedrock_backend() -> None:
    """Unsupported backends warn once at construction and never decorate."""
    # FILL IN: parameterize bedrock/aws without building a live SDK client (AC-1).

@pytest.mark.asyncio
async def test_fallback_served_metadata() -> None:
    """Returned messages identify the last fallback's actual serving model."""
    # FILL IN: ask and streaming, object/dict from/from_, multiple blocks (AC-3).
```

**Why**: The same tests validate backward compatibility and opt-in behavior without provider calls.

### FILL IN checklist

- [ ] Complete normalization and post-super warning (AC-1).
- [ ] Implement eligibility, caller override preservation and beta deduplication (AC-2).
- [ ] Implement last-block extraction and final model/metadata for ask and streaming; complete offline tests (AC-3–4).

## Acceptance Criteria

- [ ] **AC-1**: New option is keyword-only/default None, all old constructor calls remain valid, and bedrock/aws ignore it with one warning when configured.
- [ ] **AC-2**: Only eligible direct requests gain default/list fallbacks and one beta flag. Enum values normalize, existing caller fallbacks remain unchanged, ineligible models and batches remain undecorated.
- [ ] **AC-3**: Last fallback block yields from/to metadata for object or dict, including from_ alias. Plain ask/final stream AIMessage.model reports the serving model; absent blocks leave existing attribution unchanged.
- [ ] **AC-4**: Refusal surfacing remains intact; thinking/fallback/tool-use blocks replay unchanged, no fallback middleware or list-pair validation is added, and all tests are offline.

## Validation Commands

- `pytest packages/ai-parrot-client-anthropic/tests/unit/test_refusal_fallbacks.py -q`


## Test Specification

Implement the six named tests plus caller-provided fallbacks, duplicate/existing context beta, no-block and multiple-block extraction, stream served model, batch exclusion and constructor positional compatibility. Reuse SDK fakes locally, not by importing another task test module.

## Agent Instructions

1. Use `$sdd-start TASK-5755` in the feature worktree; verify dependencies are done in the per-spec index.
2. Read the spec and refresh this task's contracts against dependency commits before editing.
3. Implement only declared targets, completing all blueprint checklist items and preserving other writers' changes.
4. Run declared validation and every additional acceptance gate; inspect formatting/lint results for changed files.
5. Commit only scoped implementation files. Use `parrot sdd task finalize` with real TaskCompletionEvidence and
   the exact implementation HEAD; let it own the Completion Note and active-to-completed move.
6. Commit finalized SDD state. Do not manually move this task or use legacy close_task.sh.

## Completion Note


- Task: TASK-5755
- Feature: anthropic-upgrade
- Implementation SHA: 994290c89501efa539aa6939c7933c4eb9e980e1
- Closed at (UTC): 2026-12-01T00:30:23+00:00
- Fix commits: 994290c89501efa539aa6939c7933c4eb9e980e1

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| feedback | coder-feedback:c0fd0d1e90bdff85fc336c26 (fake-sdk-shape): fallback hops now report model ids; verified against a real BetaFallbackBlock |
| seat_summary | Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra · Attempts: 1 · Duration: 377.1s · Tokens: n/a |
