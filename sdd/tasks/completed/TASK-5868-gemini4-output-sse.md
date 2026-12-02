# TASK-5868: Gemini 4 interaction output, usage and SSE normalization

**Feature**: FEAT-937 — Gemini 4 Native Client (GeminiClient)
**Spec**: `sdd/specs/gemini4-carbon-compat.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-5867
**Assigned-to**: unassigned

## Context

Implement §3 Module 2 of FEAT-937: Gemini 4 interaction output, usage and SSE normalization.
This is one bounded slice of the approved feature. The complete feature remains gated by spec AC 1–AC 9.

## Scope

**Ladder**: R7 · reuses `HistoryMessage` — verified: `packages/ai-parrot-client-google/src/parrot/clients/google/client.py:62`; `CompletionUsage` / `ToolCall` — verified: `packages/ai-parrot/src/parrot/models/basic.py:23,48`; `google-genai>=3.6.1` (`pyproject.toml:39`); stdlib `base64`, `mimetypes`. Nothing translates AI-Parrot inputs/tools/SSE events to Interactions API wire payloads: Does NOT Exist `parrot.clients.google.gemini4_io.build_interaction_input` (query: `rg -n "def build_interaction_input" packages/`) · est. ~220 LOC

- Add the exact InteractionHandle and ParsedSSEEvent models — preserve continuation IDs, environment IDs and optional usage.
- Map usage into CompletionUsage including cached input and thought tokens — retain provider counters under extra_usage instead of discarding them.
- Extract model_output, thought, function_call and media steps, with the documented output_* fallbacks — unknown variants must not crash parsing.
- Normalize the seven v3.6.1 event names; inspect interaction.status before marking completion — requires_continuation is an intermediate hop.
- Keep parsers pure and tolerant of optional/missing fields — streaming consumers own hop/round accumulation.

**NOT in scope**: Changes to legacy GoogleGenAIClient or AbstractClient, legacy model migrations,
new dependencies, new public APIs beyond the spec skeletons, or files outside this task table.
Module LOC estimates above are for the whole module, not an allowance per slice.

**Parallelism**: TASK-5867 modifies gemini4_io.py and test_gemini4_io.py; serialize the overlapping files after its input builders.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-client-google/src/parrot/clients/google/gemini4_io.py` | MODIFY | Scoped implementation for this deliverable |
| `packages/ai-parrot-client-google/tests/unit/test_gemini4_io.py` | MODIFY | Scoped tests for this deliverable |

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
from pathlib import Path
from typing import Any, Callable, Dict, List, Literal, Optional, Sequence, Tuple, Union
from pydantic import BaseModel, Field, model_validator
from parrot.models.basic import CompletionUsage, ToolCall
from parrot.memory.render import HistoryMessage
from .models import Gemini4Model, ManagedAgent
# Same-module declarations/earlier-task exports: names are fixed by the §3 skeleton;
# verify dependency completion before importing them at implementation time.
```

Standard-library imports are runtime-provided. pytest is declared in root pyproject.toml,
Pydantic v2 in packages/ai-parrot/pyproject.toml, and google-genai>=3.6.1 in the Google package
manifest. SDK 3.6.1 was inspected locally. Imports of symbols created by this feature are
prospective contracts from the named prerequisite tasks; they are not existing base symbols.

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/memory/render.py:55` — `class HistoryMessage()`.
- `packages/ai-parrot/src/parrot/models/basic.py:48` — `class CompletionUsage(BaseModel)`.
- `packages/ai-parrot/src/parrot/models/basic.py:23` — `class ToolCall(BaseModel)`.

### Does NOT Exist

- ParsedSSEEvent and InteractionHandle are created here. Legacy interaction.start/content.delta/interaction.complete are not v3.6.1 event names.
- No changes to `parrot/` at repository root: source belongs under `packages/<dist>/src/`.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-client-google/src/parrot/clients/google/gemini4_io.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-client-google/tests/unit/test_gemini4_io.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/memory/render.py#HistoryMessage",
    "sym:packages/ai-parrot/src/parrot/models/basic.py#CompletionUsage",
    "sym:packages/ai-parrot/src/parrot/models/basic.py#ToolCall"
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

1. Add the exact InteractionHandle and ParsedSSEEvent models — preserve continuation IDs, environment IDs and optional usage.
2. Map usage into CompletionUsage including cached input and thought tokens — retain provider counters under extra_usage instead of discarding them.
3. Extract model_output, thought, function_call and media steps, with the documented output_* fallbacks — unknown variants must not crash parsing.
4. Normalize the seven v3.6.1 event names; inspect interaction.status before marking completion — requires_continuation is an intermediate hop.
5. Keep parsers pure and tolerant of optional/missing fields — streaming consumers own hop/round accumulation.

### `packages/ai-parrot-client-google/src/parrot/clients/google/gemini4_io.py` (MODIFY)

```python
# Planned anchor after TASK-5866: class MediaInput(BaseModel):
# occurrences: expected 1 AFTER dependency; currently file absent on base.
# Re-read and grep -Fxc after dependency lands; refresh this anchor before editing.
# Append at module scope; retain all request models and input builders.
class InteractionHandle(BaseModel):
    """Normalized snapshot of an Interactions API resource."""
    id: str
    status: str
    model: Optional[str] = None
    agent: Optional[str] = None
    environment_id: Optional[str] = None
    previous_interaction_id: Optional[str] = None
    continuation_token: Optional[str] = None
    continuation_ids: List[str] = Field(default_factory=list)
    output_text: Optional[str] = None
    usage: Optional[CompletionUsage] = None
    errors: List[Dict[str, Any]] = Field(default_factory=list)
class ParsedSSEEvent(BaseModel):
    """Normalized record extracted from a v3.6.1 ``InteractionSSEEvent``."""
    event_type: str
    event_id: Optional[str] = None
    interaction_id: Optional[str] = None
    status: Optional[str] = None
    text_delta: Optional[str] = None
    thought_delta: Optional[str] = None
    function_calls: List[Dict[str, Any]] = Field(default_factory=list)
    usage: Optional[CompletionUsage] = None
    is_terminal: bool = False
    error_message: Optional[str] = None
def extract_interaction_usage(usage_obj: Any, *, total_time: Optional[float] = None) -> CompletionUsage:
    """Map ``interactions.Usage`` to ``CompletionUsage`` including cache and thought tokens."""
    # FILL IN: implement per task steps and AC 2, AC 3.
def extract_interaction_outputs(
    interaction: Any,
) -> Tuple[str, Optional[str], List[Dict[str, Any]], List[Dict[str, Any]], CompletionUsage]:
    """Extract ``(text, reasoning, function_calls, media_outputs, usage)`` from an ``Interaction``."""
    # FILL IN: implement per task steps and AC 2, AC 3.
def interaction_to_handle(interaction: Any) -> InteractionHandle:
    """Convert a raw SDK ``Interaction`` into a validated ``InteractionHandle``."""
    # FILL IN: implement per task steps and AC 2, AC 3.
def parse_sse_event(event: Any) -> ParsedSSEEvent:
    """Normalize a v3.6.1 ``InteractionSSEEvent`` into a ``ParsedSSEEvent``."""
    # FILL IN: implement per task steps and AC 2, AC 3.
```

**Why**: This block fixes the spec-declared shape and edit boundary. Complete only the task
behavior described above; preserve predecessor implementations and unrelated existing code.

### `packages/ai-parrot-client-google/tests/unit/test_gemini4_io.py` (MODIFY)

```python
# Planned anchor after TASK-5866: def test_media_input_validation() -> None:
# occurrences: expected 1 AFTER dependency; currently file absent on base.
# Re-read and grep -Fxc after dependency lands; refresh this anchor before editing.
# Append output normalization cases with SimpleNamespace or SDK-compatible dict fixtures.
def test_extract_interaction_outputs_and_usage() -> None:
    """Verify the task acceptance criteria with deterministic local fixtures."""
    # FILL IN: assertions and fixtures from Test Specification; no live provider calls.
def test_parse_sse_event_continuation_vs_terminal() -> None:
    """Verify the task acceptance criteria with deterministic local fixtures."""
    # FILL IN: assertions and fixtures from Test Specification; no live provider calls.
def test_interaction_to_handle_snapshot() -> None:
    """Verify the task acceptance criteria with deterministic local fixtures."""
    # FILL IN: assertions and fixtures from Test Specification; no live provider calls.
```

**Why**: This block fixes the spec-declared shape and edit boundary. Complete only the task
behavior described above; preserve predecessor implementations and unrelated existing code.

### FILL IN checklist

- [ ] `packages/ai-parrot-client-google/src/parrot/clients/google/gemini4_io.py` — complete the scoped behavior and assertions, bounded by the acceptance criteria below.
- [ ] `packages/ai-parrot-client-google/tests/unit/test_gemini4_io.py` — complete the scoped behavior and assertions, bounded by the acceptance criteria below.
- [ ] Reverify dependency-produced symbols/anchors before edits; keep all §3 signature defaults unchanged.
- [ ] Remove all blueprint gaps from final code and run the task validation commands.

## Acceptance Criteria

- [ ] Usage maps cache_read_tokens and reasoning_output_tokens without double counting output totals.
- [ ] Handle snapshots preserve identity, resumability, output and errors.
- [ ] requires_continuation is nonterminal; completed/requires_action/incomplete/failed/cancelled/budget_exceeded are terminal snapshots.
- [ ] Unknown steps/events and empty usage normalize safely, and request builders remain intact.
- [ ] Task-specific validation passes; Python changes pass black (120 columns) and ruff check.
- [ ] Only declared files change; no unfinished placeholders or regressions to existing APIs (AC 8, AC 9).

## Validation Commands

- `pytest packages/ai-parrot-client-google/tests/unit/test_gemini4_io.py -q`

## Test Specification

Cover all seven event types, unknown steps, absent usage, output_text/image/audio/video fallbacks, function call IDs, thought summaries, partial/error handles and every terminal status. Verify a continuation-completed event yields is_terminal=False.

Run inside the feature worktree with the shared environment activated and
`PYTHONPATH=packages/ai-parrot-client-google/src:packages/ai-parrot/src` so imports select this branch.
Save logs in `artifacts/logs/FEAT-937/` as repository rules require. Never run uv sync in a worktree.
The feature-wide cached contract is separate from this task's own validation commands.

## Agent Instructions

1. Use `$sdd-start TASK-5868` to provision/use the implementation worktree; never implement on dev.
2. Read the spec and confirm dependencies are done in `sdd/tasks/index/gemini4-carbon-compat.json`.
3. Verify imports/signatures/anchors, update the task contract if dependencies changed them, then implement only the declared files.
4. Run this task's validation commands and formatting/lint checks. Stage only scoped files and commit.
5. Finalize with `parrot sdd task finalize`, real TaskCompletionEvidence and the exact implementation HEAD;
   inspect and commit the resulting SDD state. Do not manually move the task or write its Completion Note.

## Completion Note


- Task: TASK-5868
- Feature: gemini4-carbon-compat
- Implementation SHA: 190a4744fbf646e7f7fadce42a95c6cae366417e
- Closed at (UTC): 2026-12-02T17:06:09+00:00
- Fix commits: 190a4744fbf646e7f7fadce42a95c6cae366417e

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra · Attempts: 1 · Duration: 483.3s · Tokens: n/a · Feedback: coder-feedback:4e9b83742b2af4802fa08bb4 (streamed arguments_delta dropped; fixed in 190a4744fbf6, 11 tests passed) |
