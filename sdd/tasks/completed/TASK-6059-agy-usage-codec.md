# TASK-6059: AgyUsageCodec — fold the agy stream-json into one usage observation

**Feature**: FEAT-966 — Antigravity Agent as an sdd-coder Seat & Live E2E Verification
**Spec**: `sdd/specs/antigravity-agent-sdd-coder.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 3 (G2, G4, AC-6). `google_coding` reports no tokens or cost today. This leaf codec reads the
`agy --print … --output-format stream-json` events and folds them into one terminal usage observation that
TASK-6061 turns into an `AfterClientCallEvent` and `AttemptTelemetry`. The exact `agy 1.5.24` usage keys are not
known until the Phase 0 probe (TASK-6063) captures a stream, so the codec searches tolerantly and never invents
values.

---

## Scope

**Ladder**: R7 · reuses the `CodexUsageCodec` pattern (`dispatchers/codex_usage.py:14`), `CompletionUsage` (`parrot/models/basic.py`) · est. 70 LOC

- Create `dispatchers/agy_usage.py` with `AgyUsageCodec` exactly as the skeleton below.
- Create `test_agy_usage_codec.py`, including a fixture test that **skips while the captured fixture is absent**
  (TASK-6063 adds `fixtures/agy_1_5_24_usage.jsonl`).

**NOT in scope**: wiring the codec into `GoogleCodingDispatcher` (TASK-6061). Pricing-table estimates — the CLI
account's charge is not model-token pricing, so this codec never estimates.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/agy_usage.py` | CREATE | `AgyUsageCodec` |
| `packages/ai-parrot/tests/flows/dev_loop/test_agy_usage_codec.py` | CREATE | Unit tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.models.basic import CompletionUsage   # used at dispatchers/codex_usage.py:11
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/codex_usage.py — the pattern to mirror
class CodexUsageCodec:                                            # :14
    _USAGE_KEYS = ("usage", "total_token_usage")
    _OPAQUE_KEYS = frozenset({"item", "items"})                   # payload subtrees never searched
    @classmethod
    def _find_value(cls, value: Any, keys: tuple[str, ...]) -> Any  # recursive, skips _OPAQUE_KEYS
    def observe(self, event: dict[str, Any]) -> None              # last usage observation wins
    def result(self) -> Optional[CompletionUsage]                 # CompletionUsage.model_validate(self._usage)
    @property
    def source_cost_usd(self) -> Optional[float]

# agy event shapes already parsed by GoogleCodingDispatcher._stream_stdout_events (google_coding.py:656):
#   event type = event.get("type") or event.get("event"); "result" events carry event["result"] (dict or JSON str);
#   "step_update" events carry event["step_update"] (tool/step payloads — treat as OPAQUE).
#   Open ledger issue ca0feeedadd9: the init event may nest fields under event["init"] — read model/session from both shapes.
```

### Does NOT Exist
- ~~`parrot.flows.dev_loop.dispatchers.agy_usage.AgyUsageCodec`~~ — created by this task
- ~~a documented `agy` stream usage schema~~ — none; key names are found by tolerant search (spec §7 Known Shortcuts)
- ~~`CompletionUsage.estimated_cost`~~ — do not rely on it here; this codec reports `source_cost_usd` only

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/agy_usage.py", "action": "CREATE"},
    {"path": "packages/ai-parrot/tests/flows/dev_loop/test_agy_usage_codec.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/codex_usage.py#CodexUsageCodec"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Leaf module: no provider SDK import, no import of `google_coding.py` (it imports this module, not the reverse).
- Never fabricate `0` tokens or `$0.00`: absent usage → `result() is None`; absent cost → `source_cost_usd is None`.
- `step_update` and other tool/step payload subtrees are opaque: a `usage` key inside tool output is user data.
- Map key spellings onto `CompletionUsage` fields defensively (`input_tokens`/`prompt_tokens`,
  `output_tokens`/`completion_tokens`); validate with `CompletionUsage.model_validate` and return `None` on a
  `ValidationError` rather than raising — telemetry must never fail a dispatch.

---

## Implementation Blueprint

### Steps (in order)
1. Write the module from the block below; complete the key lists and `observe` — *why*: the skeleton is fixed by spec §3 M3.
2. Write the tests; the fixture test uses `pytest.mark.skipif(not FIXTURE.exists(), ...)` — *why*: the fixture
   arrives from the operator's probe run (TASK-6063) and must not block this task.

### `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/agy_usage.py` (CREATE)
```python
"""Decode ``agy --output-format stream-json`` usage (FEAT-966 M3).

Mirrors ``CodexUsageCodec`` (dispatchers/codex_usage.py:14). Lives outside ``google_coding.py`` so the parsing
stays a pure, SDK-free leaf. The ``agy`` stream schema is undocumented: keys are found by a tolerant search and a
renamed key yields ``None``, never an error and never a fabricated zero.
"""

from __future__ import annotations

from typing import Any, Optional

from pydantic import ValidationError

from parrot.models.basic import CompletionUsage


class AgyUsageCodec:
    """Fold agy stream-json events into one usage observation. Never fabricates 0 tokens or $0.00."""

    _USAGE_KEYS = ("usage", "token_usage", "usage_metadata")
    _COST_KEYS = ("total_cost_usd", "cost_usd")
    _MODEL_KEYS = ("model", "resolved_model")
    _OPAQUE_KEYS = frozenset({"step_update", "tool_call", "tool_result", "output", "content"})

    def __init__(self) -> None:
        self._usage: Optional[dict[str, Any]] = None
        self._source_cost_usd: Optional[float] = None
        self._resolved_model: str = ""
        self._turns: int = 0

    @classmethod
    def _find_value(cls, value: Any, keys: tuple[str, ...]) -> Any:
        """First matching value in a nested JSON value, skipping opaque payload subtrees."""
        # FILL IN: same recursion as CodexUsageCodec._find_value, using this class's _OPAQUE_KEYS

    def observe(self, event: dict[str, Any]) -> None:
        """Fold one event; the last usage observation wins. Tool/step payload subtrees are opaque."""
        # FILL IN: usage dict -> self._usage; cost -> float (ignore non-numeric); model from event or event["init"]
        #   (ledger issue ca0feeedadd9); turns from a terminal "result" event ("num_turns"/"turns") — bounded by
        #   "never fabricate" and "opaque subtrees"

    def result(self) -> Optional[CompletionUsage]:
        """Terminal usage, or None when the stream reported none."""
        # FILL IN: normalise key spellings, CompletionUsage.model_validate, None on ValidationError

    @property
    def source_cost_usd(self) -> Optional[float]:
        """Provider-reported cost when the stream carries one, else None."""
        return self._source_cost_usd

    @property
    def resolved_model(self) -> str:
        """Model named by the stream ('' when absent)."""
        return self._resolved_model

    @property
    def turns(self) -> int:
        """Turn count from the terminal result event (0 when absent)."""
        return self._turns

    def cost_fields(self) -> tuple[Optional[float], str, str]:
        """(total_cost_usd, cost_source, cost_coverage).

        ``(cost, "provider", "unknown")`` when the stream reports a cost; otherwise
        ``(None, "quota/unavailable", "unknown")``. Never a pricing-table estimate: model-token pricing is not the
        CLI account's charge.
        """
        if self._source_cost_usd is not None:
            return self._source_cost_usd, "provider", "unknown"
        return None, "quota/unavailable", "unknown"
```
**Why this shape**: every public name and return contract is fixed by spec §3 M3. `cost_fields` is complete as
written — the vocabulary comes from TASK-6057's `CostSource`/`CostCoverage`.

### `packages/ai-parrot/tests/flows/dev_loop/test_agy_usage_codec.py` (CREATE)
```python
"""FEAT-966 M3: AgyUsageCodec."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from parrot.flows.dev_loop.dispatchers.agy_usage import AgyUsageCodec

FIXTURE = Path(__file__).parent / "fixtures" / "agy_1_5_24_usage.jsonl"


def test_agy_codec_usage_present() -> None:
    """Usage keys in a terminal event are extracted."""
    # FILL IN: {"type": "result", "result": {...}, "usage": {"input_tokens": 10, "output_tokens": 4}}


def test_agy_codec_usage_absent() -> None:
    """No usage -> result() is None, cost (None, 'quota/unavailable', 'unknown')."""
    # FILL IN


def test_agy_codec_ignores_tool_payload_usage() -> None:
    """A usage key inside tool output is not taken."""
    # FILL IN: {"type": "step_update", "step_update": {"output": {"usage": {...}}}} -> result() is None


def test_agy_codec_reads_init_nested_model() -> None:
    # FILL IN: {"type": "init", "init": {"model": "gemini-4-neon-medium"}} -> resolved_model


@pytest.mark.skipif(not FIXTURE.exists(), reason="captured by the FEAT-966 Phase 0 probe (TASK-6063)")
def test_agy_codec_fixture_1_5_24() -> None:
    """The captured agy 1.5.24 stream parses without error."""
    codec = AgyUsageCodec()
    for line in FIXTURE.read_text(encoding="utf-8").splitlines():
        if line.strip():
            codec.observe(json.loads(line))
    # FILL IN: assert codec.cost_fields()[1] in {"provider", "quota/unavailable"}; result() is None or has tokens
```

### FILL IN checklist
- [ ] `_find_value`, `observe`, `result` — bounded by "never fabricate", opaque subtrees, ca0feeedadd9
- [ ] five test bodies — bounded by spec §4 M3 rows

---

## Acceptance Criteria

- [ ] AC-6 (codec part): missing usage or cost stays `None`; `cost_fields()` returns `quota/unavailable` then
- [ ] Tool/step payload usage is never taken
- [ ] Module imports no provider SDK
- [ ] `ruff check` clean

---

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/test_agy_usage_codec.py -q`

---

## Test Specification

See the CREATE block: `test_agy_codec_usage_present`, `test_agy_codec_usage_absent`,
`test_agy_codec_ignores_tool_payload_usage`, `test_agy_codec_reads_init_nested_model`,
`test_agy_codec_fixture_1_5_24` (skips until the fixture exists).

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug antigravity-agent-sdd-coder --feature-id FEAT-966`).
2. Verify the Codebase Contract before writing code.
3. Implement from the blueprint, complete every `# FILL IN:`, never change a fixed signature or path.
4. Run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src`; commit only the listed files.
5. Close with `parrot sdd task close TASK-6059 antigravity-agent-sdd-coder verified` and fill in the Completion Note.

---

## Completion Note


- Task: TASK-6059
- Feature: antigravity-agent-sdd-coder
- Implementation SHA: e40a9cbb564af7626e041bbc20f8b6b589fbb3ff
- Closed at (UTC): 2026-12-04T20:49:44+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 274.9s · Tokens: n/a |

Post-close code review fix 86b42f5b80d: usage without both token counts is now unknown instead of zero (coder-feedback:c0b43d5d94747381dc77f374).
