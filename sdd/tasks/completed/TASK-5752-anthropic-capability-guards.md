# TASK-5752: Normalize Claude capability guards and fallback model id

**Feature**: FEAT-911 — Anthropic SDK upgrade and Claude Fable 5.2 in AnthropicClient
**Spec**: `sdd/specs/anthropic-upgrade.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-5751
**Assigned-to**: unassigned

## Context

Implement spec §3 M3. Translated Bedrock ids currently bypass disabled-thinking guards, and budget-only models need adaptive thinking.

## Scope

- Use the exact spec regexes with search, supporting public and Bedrock-shaped ids.
- Rewrite enabled thinking to adaptive on budget-rejecting families; retain display, mutate/return the original payload, and log at DEBUG.
- Correct only _fallback_model from claude-sonnet-4.5 to claude-sonnet-4-5; update both Fable 5/5.1 docstrings.

**NOT in scope**: Other FEAT-911 modules, shared AbstractClient changes, unrelated refactors, live provider tests, or default-model changes.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py` | MODIFY | Capability patterns, sanitizer and fallback literal |
| `packages/ai-parrot/tests/test_claude_model_guards.py` | MODIFY | Public/Bedrock guard and sanitizer matrix |

## Codebase Contract (Anti-Hallucination)

Verified against `2d4165d9cc` on `dev`, 2026-11-30. Refresh locations/anchors after dependency tasks land;
preserve their changes. Existing references below are read-only unless listed in the target table.

### Verified Imports

```python
import re  # client.py:7
from typing import Any  # client.py:3
import pytest  # test_claude_model_guards.py:12
from parrot.clients.anthropic import AnthropicClient  # package __init__.py:1
from parrot.clients.anthropic.models import ClaudeModel  # models.py:4
from parrot.clients.amazon.models import PUBLIC_TO_BEDROCK  # amazon/models.py:90
from parrot.observability.cost.calculator import CostCalculator  # calculator.py:180
```

### Existing Signatures to Use

`packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py:311`: `_model_str(model) -> str`; `:337`: `_rejects_explicit_thinking_disabled(cls, model) -> bool`; `:347`: `_sanitize_payload_for_model(self, payload: dict) -> dict`.
`packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py:108`: `_fallback_model: str = "claude-sonnet-4.5"`; `:620-627` capacity retry swaps model only and stays unchanged.
`packages/ai-parrot/tests/test_claude_model_guards.py:19`: module-scoped `client` fixture returns AnthropicClient(api_key="test-key"). Existing enum additions come from TASK-5751.

### Does NOT Exist

- _rejects_thinking_budget and _REJECTS_THINKING_BUDGET_PATTERN are new in this task.
- ask has no **kwargs and this task adds no thinking or tool_choice API.

### Exact Contract Symbols

- `sym:packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py#AnthropicClient`
- `sym:packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py#AnthropicClient._model_str`
- `sym:packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py#AnthropicClient._rejects_explicit_thinking_disabled`
- `sym:packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py#AnthropicClient._sanitize_payload_for_model`
- `sym:packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/models.py#ClaudeModel`
- `sym:packages/ai-parrot-client-amazon/src/parrot/clients/amazon/models.py#PUBLIC_TO_BEDROCK`
- `sym:packages/ai-parrot/src/parrot/observability/cost/calculator.py#CostCalculator`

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
      "path": "packages/ai-parrot/tests/test_claude_model_guards.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py#AnthropicClient",
    "sym:packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py#AnthropicClient._model_str",
    "sym:packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py#AnthropicClient._rejects_explicit_thinking_disabled",
    "sym:packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py#AnthropicClient._sanitize_payload_for_model",
    "sym:packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/models.py#ClaudeModel",
    "sym:packages/ai-parrot-client-amazon/src/parrot/clients/amazon/models.py#PUBLIC_TO_BEDROCK",
    "sym:packages/ai-parrot/src/parrot/observability/cost/calculator.py#CostCalculator"
  ]
}
```

## Implementation Notes

**Parallelism**: TASK-5751 writes packages/ai-parrot/tests/test_claude_model_guards.py first; preserve its new ClaudeModel.FABLE_5_2 test. This task starts the serialized client.py writer chain.

Use the shared main-checkout virtualenv without modifying it. In the feature worktree, set
`PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-client-anthropic/src:packages/ai-parrot-client-amazon/src`
before validation so changed namespace packages resolve from the worktree. Keep logs under `artifacts/logs/`.
Format changed Python with black (120 columns), lint with ruff, and keep every completed file free of blueprint placeholders.
Blueprint fragments are scoped edits, not replacements for the rest of an existing file.

## Implementation Blueprint

### Steps (in order)

1. Preserve TASK-5751 enum assertions while extending the shared guard test file — avoid overwriting the earlier writer.
2. Replace the disabled pattern and add the budget predicate beside it — search must recognize a dot before claude in translated ids.
3. Extend the sanitizer after disabled-thinking removal — keep existing sampling removal and adaptive payloads intact.
4. Correct the fallback literal and test it against existing translation/pricing entries — preserve capacity-retry policy.

### `packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py` (MODIFY)

- `_fallback_model: str = "claude-sonnet-4.5"` — `packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py:108`; occurrences: 1 (`grep -F -c`).
- `_REJECTS_THINKING_DISABLED_PATTERN = re.compile(` — `packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py:332`; occurrences: 1 (`grep -F -c`).
- `def _sanitize_payload_for_model(self, payload: dict) -> dict:` — `packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py:347`; occurrences: 1 (`grep -F -c`).

```python
# REPLACE the fallback literal and disabled pattern in AnthropicClient:
_fallback_model: str = "claude-sonnet-4-5"
_REJECTS_THINKING_DISABLED_PATTERN = re.compile(
    r"(?:^|\.)claude-(?:fable-|mythos-|opus-5-5|sonnet-5-5)"
)
_REJECTS_THINKING_BUDGET_PATTERN = re.compile(
    r"(?:^|\.)claude-(?:fable-|mythos-|opus-5|opus-4-[78]|sonnet-5|haiku-5)"
)

@classmethod
def _rejects_explicit_thinking_disabled(cls, model: Any) -> bool:
    """Match disabled-thinking rejection for public and Bedrock ids."""
    return bool(cls._REJECTS_THINKING_DISABLED_PATTERN.search(cls._model_str(model)))

@classmethod
def _rejects_thinking_budget(cls, model: Any) -> bool:
    """Whether the model rejects enabled thinking with a fixed token budget."""
    return bool(cls._REJECTS_THINKING_BUDGET_PATTERN.search(cls._model_str(model)))

# MODIFY the existing sanitizer body, retaining its signature and current branches:
# FILL IN: for a dict with type enabled on a rejecting model, replace thinking
# with {"type": "adaptive"}, copying display only when present (AC-2).
# Keep its return payload and existing logging; add a DEBUG rewrite log.
```

**Why**: Use the exact approved families; do not broaden rejection to Opus/Sonnet 4.6 or alter capacity retries.

### `packages/ai-parrot/tests/test_claude_model_guards.py` (MODIFY)

- `def test_only_fable5_rejects_thinking_disabled():` — `packages/ai-parrot/tests/test_claude_model_guards.py:86`; occurrences: 1 (`grep -F -c`).

```python
# ADD tests alongside the current thinking-disabled tests:
def test_thinking_disabled_guard_matches_bedrock_ids() -> None:
    """Translated Fable ids retain the same capabilities as public ids."""
    assert AnthropicClient._rejects_explicit_thinking_disabled("global.anthropic.claude-fable-5-2")
    assert not AnthropicClient._rejects_explicit_thinking_disabled("us.anthropic.claude-opus-4-8")

def test_sanitize_rewrites_budget_to_adaptive(client: AnthropicClient) -> None:
    """Budget removal preserves display and the original payload identity."""
    # FILL IN: exercise enabled/display, adaptive, disabled and older families (AC-2).

def test_fallback_model_is_a_valid_model_id() -> None:
    """The capacity fallback is an existing priced and translatable id."""
    assert AnthropicClient._fallback_model == "claude-sonnet-4-5"
    # FILL IN: assert map membership and a non-None cost using verified imports (AC-3).
```

**Why**: Exercise model-family distinctions and payload invariants rather than matching the regex implementation.

### FILL IN checklist

- [ ] Complete sanitizer rewrite and DEBUG logging (AC-2).
- [ ] Add parametrized budget-family/public/Bedrock cases and fallback map/pricing checks (AC-1–3).

## Acceptance Criteria

- [ ] **AC-1**: Both patterns match public/Bedrock ids using search; budget rejection covers Fable/Mythos, Opus 5/4.7/4.8, Sonnet 5 and Haiku 5, but not Opus/Sonnet 4.6 or Haiku 4.5.
- [ ] **AC-2**: Enabled thinking rewrites to adaptive with display preserved; no budget survives the rewrite. Older families and existing adaptive blocks remain unchanged; payload identity and sampling stripping remain.
- [ ] **AC-3**: Fallback is claude-sonnet-4-5, exists in PUBLIC_TO_BEDROCK and pricing, and the invalid dot id is absent from the Anthropic source tree.
- [ ] **AC-4**: Guard tests pass; no changes to clients/base.py, retry logic, default/lightweight model or max_tokens limit.

## Validation Commands

- `pytest packages/ai-parrot/tests/test_claude_model_guards.py -q`


## Test Specification

Parametrize public and prefixed ids for each accepted/rejected family; check disabled/adaptive/enabled dictionaries, display preservation and in-place mutation. Assert the corrected fallback is mapped and priced.

## Agent Instructions

1. Use `$sdd-start TASK-5752` in the feature worktree; verify dependencies are done in the per-spec index.
2. Read the spec and refresh this task's contracts against dependency commits before editing.
3. Implement only declared targets, completing all blueprint checklist items and preserving other writers' changes.
4. Run declared validation and every additional acceptance gate; inspect formatting/lint results for changed files.
5. Commit only scoped implementation files. Use `parrot sdd task finalize` with real TaskCompletionEvidence and
   the exact implementation HEAD; let it own the Completion Note and active-to-completed move.
6. Commit finalized SDD state. Do not manually move this task or use legacy close_task.sh.

## Completion Note


- Task: TASK-5752
- Feature: anthropic-upgrade
- Implementation SHA: 281b970a6a668d5f57dff09b87cbe3e5def0a35f
- Closed at (UTC): 2026-12-01T00:03:36+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra · Attempts: 1 · Duration: 241.6s · Tokens: n/a |
