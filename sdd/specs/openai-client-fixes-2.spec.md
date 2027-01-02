---
type: feature
base_branch: dev
status: approved
projects: [ai-parrot-client-openai]
tags: [openai, tools, bugfix]
docs:
  policy: none
---

# Feature Specification: GPT-5.6 function tools on Chat Completions

**Feature ID**: FEAT-1112
**Discovered-from**: `issue:c3384ec7665d`
**Date**: 2027-01-02
**Author**: Codex
**Status**: approved

## 1. Motivation & Business Requirements

All 28 OpenAI records in `benchmarks/tool_surface_xclient/results/excluded_client_errors.jsonl`
show HTTP 400 before any tool runs. For `gpt-5.6` the error identifies the implicit reasoning effort
and explicitly allows setting `reasoning_effort` to `"none"` for function tools on Chat Completions.
The ledger reproducer uses BasicAgent with ToJsonTool. Fix the outgoing request before the first attempt.

The benchmark did not test sol, terra or luna. Leave those IDs, other models, the provider default
for requests without functions, and explicit effort settings alone. Keep existing API routing.

## 2. Architectural Design

Override the inherited parameter hook on OpenAIClient. Its superclass returns a fresh dict and handles
token caps and temperature. Inspect the resolved model and the actual tool list on that copy.
Only for `OpenAIModel.GPT5_6.value` with at least one dictionary whose top-level type is `function`,
default an absent `reasoning_effort` to the string `"none"`. Preserve explicit keys.
The dispatch flag `use_tools` can select SDK create even with no tool definitions.

The shared chat method calls the hook before budget handling and SDK dispatch. Both initial and
subsequent chat requests pass through it. Each fallback gets its own model check. No edits to
the shared base class, Responses API, retry logic, model registry or public interfaces.

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: OpenAI request adaptation | R6 | `OpenAIBaseClient._adapt_completion_params` — verified: `packages/ai-parrot/src/parrot/clients/openai_base.py:290` | AC1, AC2, AC3 | One provider override and regression tests | ~12 |

Totals: 1 module — reuse 0 · stdlib/platform 0 · dependency 0 · single change 1 · new 0 · deferred 0 · est. new LOC 12

### Module 1: OpenAI request adaptation

- **Path**: `packages/ai-parrot-client-openai/src/parrot/clients/openai/client.py`
- **Tests**: `packages/ai-parrot-client-openai/tests/unit/test_openai_completion_params.py`
- **Responsibility**: Apply the default when preparing a GPT-5.6 chat request with function tools.
- **Depends on**: The inherited completion parameter hook.

#### Interface Skeletons

- `OpenAIClient._adapt_completion_params(self, model: str, kwargs: dict[str, Any]) -> dict[str, Any]` delegates to super and applies the conditional default.
- `test_gpt56_function_defaults() -> None` checks the hook and no mutation.
- `test_gpt56_function_wire(monkeypatch: pytest.MonkeyPatch, stream: bool) -> None` is async and captures both public chat paths.

## 4. Test Specification

Reuse the fake SDK and capture exception. Supply a prepared function schema and enable tools.
Check the first outbound request for each path, including streaming by advancing the generator.
Assert model, tools, effort and the existing cap and temperature rules. Exercise mixed tools,
explicit effort, missing, empty and non-function tools, sibling IDs, GPT-5.4 and the unconfigured
base client. Reuse the same input for a different model to detect state leaking across calls.

### Validation Contract

runners:
- kind: pytest
  tests:
  - packages/ai-parrot-client-openai/tests/unit/test_openai_completion_params.py
  - packages/ai-parrot-client-openai/tests/unit/test_openai_multiround_usage.py

## 5. Acceptance Criteria

- [ ] **AC1** GPT-5.6 chat requests containing a function tool default to `reasoning_effort="none"` and retain tool definitions, token cap conversion and temperature handling.
- [ ] **AC2** Explicit effort, caller data, tool-free and non-function payloads, other model IDs and the shared base client retain their prior behavior.
- [ ] **AC3** Offline regression tests capture the corrected first Chat Completions request for both `ask` and `ask_stream` and cover the negative cases in §4.

## 6. Codebase Contract

### Verified Imports

`Any` and `OpenAIModel` already come from `typing` and `.models` in the client.
Tests already import `pytest`, `Any`, `MagicMock`, `OpenAIClient` and `OpenAIBaseClient`.

### Existing Class Signatures

- `packages/ai-parrot/src/parrot/clients/openai_base.py:290,373` defines and calls
  `_adapt_completion_params(self, model: str, kwargs: dict[str, Any]) -> dict[str, Any]`.
- `packages/ai-parrot-client-openai/src/parrot/clients/openai/models.py:21` defines `OpenAIModel.GPT5_6`.
- `client.py:881,913,1292` sends initial, continuation and streaming chat requests through `_chat_completion`.
- `test_openai_completion_params.py:17,21,46` supplies `_WireCaptured`, `_fake_sdk(captured, *, raise_after)` and async `_client(sdk)`.

### Does NOT Exist

OpenAIClient has no local parameter override yet. Its public `ask` has no `reasoning_effort` argument.

### Edit Sites (Blueprint Anchors)

Verified against `ed4787164a`.

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot-client-openai/src/parrot/clients/openai/client.py` | MODIFY | `    def _apply_cache_hints(` | `client.py:149` | 1 |
| `packages/ai-parrot-client-openai/tests/unit/test_openai_completion_params.py` | MODIFY | `# ---------------------------------------------------------------- wire tests` | `test_openai_completion_params.py:108` | 1 |

## 7. Implementation Notes & Constraints

Keep the fix local to the provider. Mutating the original dictionary can disable reasoning on a
fallback model. Avoid prefix matching as the evidence covers only the exact model ID.
Use the isolated feature worktree from origin/dev and the shared virtual environment with both
package source roots first on PYTHONPATH. No new dependencies or live API credentials.

## 8. Open Questions

Variant behavior remains unverified and outside this issue.

## 9. Design Research Cross-Check

The committed benchmark supplies the error and the supported parameter value. The existing
parameter hook handles the same request without changing endpoints.

## 10. Documentation

Internal compatibility correction with no public interface change.
