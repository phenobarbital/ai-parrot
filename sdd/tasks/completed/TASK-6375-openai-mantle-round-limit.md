# TASK-6375: Bound the OpenAI tool loop with a Mantle default

**Feature**: FEAT-1015 — Amazon Bedrock fixes — bounded tool loops, botocore key auth, live Nova E2E
**Spec**: `sdd/specs/amazon-bedrock-fixes.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned

## Context

Implement spec §3 M3 and AC1–4,6–8,18–21. BedrockMantleClient inherits the shared OpenAI-wire loop. Siblings must remain unbounded unless their instance or subclass opts in.

## Scope

**Ladder**: R7 · reuses `_run_tool_call_loop` — verified: `packages/ai-parrot/src/parrot/clients/openai_base.py:536`; `_chat_completion` — verified: `openai_base.py:291`; no `OpenAIBaseClient.max_iterations` · est. ~50 LOC

Add ROUND_LIMIT_INSTRUCTION, default None on the base, default 15 on Mantle, constructor override, resolver and request helper, optional loop/ask arguments, and ask/resume markers. Preserve the existing five-tuple and dispatch/accounting block. Leave both stream methods, OpenAIClient/MetaClient overrides, and dependency files untouched.

**Parallel**: true
**Parallelism notes**: Independent writer of packages/ai-parrot/src/parrot/clients/openai_base.py, packages/ai-parrot-client-amazon/src/parrot/clients/amazon/nova/mantle.py and its new test module. Consumes existing budget hooks, not symbols created by the Converse task.

**NOT in scope**: files outside the declared table; dependency changes; stream behavior changes;
new provider defaults outside this spec; implementing another task's deliverable.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/clients/openai_base.py` | MODIFY | Shared bounded loop, helpers and ask/resume metadata |
| `packages/ai-parrot-client-amazon/src/parrot/clients/amazon/nova/mantle.py` | MODIFY | Per-client default 15 |
| `packages/ai-parrot/tests/clients/test_openai_base_max_iterations.py` | CREATE | OpenAI/Mantle loop and budget regressions |

## Codebase Contract (Anti-Hallucination)

Verified against dev during task authoring on 2026-12-11; production edit anchors
match the approved spec. Re-read all target anchors after dependencies land.

### Verified Imports
```python
from __future__ import annotations
from typing import Any, Sequence  # existing openai_base.py:31
from collections.abc import Callable  # existing openai_base.py:28
from pathlib import Path  # existing :30
from parrot.clients.openai_base import OpenAIBaseClient  # defined :74
from parrot.clients.amazon.nova.mantle import BedrockMantleClient  # defined :36
from parrot.clients.budget_scope import BudgetRegistry, current_budget_scope  # :121, :34
from parrot.core.exceptions import BudgetExhausted  # existing openai_base.py:42
from parrot.models.token_budget import TokenBudgetPolicy  # :25; token_budget_mantle test:19
from parrot.memory.render import HistoryMessage  # existing :53
from parrot.models.outputs import StructuredOutputConfig  # existing import via models at :43–49
from parrot.models.responses import AIMessage  # existing import via models at :43–49
from parrot.clients.base import AbstractClient  # existing openai_base.py:58
from unittest.mock import AsyncMock, patch  # stdlib
from types import SimpleNamespace  # stdlib; token_budget_mantle test:7
import copy  # stdlib
import pytest  # declared dev dependency
```
Keep production relative imports as they stand. Tests may use the absolute imports above.
### Existing Signatures to Use
- `packages/ai-parrot/src/parrot/clients/openai_base.py:115–144`: constructor `(self, api_key: str | None=None, base_url: str | None=None, **kwargs)` pops timeout before super; retain this shape.
- At :536–554: full loop signature in the blueprint below, currently without `max_iterations`.
  Returns `(result, response, all_tool_calls, accumulated_usage, round_number)`.
- At :291: `async _chat_completion(self, model: str, messages: Any, use_tools: bool=False, stream: bool=False, **kwargs) -> Any`.
- At :352: `async _finalize_budgeted_chat(self, messages, *, model_str, args, all_tool_calls, pending_tool_calls, partial_text, stream) -> Any`.
- At :766–804: dispatch advances `_BUDGET_CALL_CTX`, catches BudgetExhausted, sets `forced`,
  counts rounds and adds usage; reuse the whole block.
- At :809–822: ask signature in the blueprint below, currently without the new argument.
- At :1120: `async resume(self, session_id: str, user_input: str, state: dict[str, Any], tools: list | None=None) -> AIMessage`.
  Calls loop with `args={}` at :1156; retain signature.
- `packages/ai-parrot-client-amazon/src/parrot/clients/amazon/nova/mantle.py:94` returns the existing MantleBudgetAdapter; constructor :115–154 forwards kwargs.
- `packages/ai-parrot-client-amazon/tests/unit/test_token_budget_mantle.py:114–124,154–160`: fake SDK and BudgetRegistry/TokenBudgetPolicy patterns; no real inference required.
### Does NOT Exist
- The base/Mantle limit attributes, new helpers/constant and new test file.
- A usable budget adapter on every OpenAIBaseClient subclass (`budget_adapter_factory=None` is intentional).
- Core's FINALIZATION_INSTRUCTION import; the existing constant is in the Amazon satellite,
  so define the spec's identical ROUND_LIMIT_INSTRUCTION locally without a satellite import.
- A new return field on the shared loop or a per-call resume argument; neither is allowed.
FEAT-1013's core guard now exists on dev; preserve it without adding guard adoption.


## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/clients/openai_base.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-client-amazon/src/parrot/clients/amazon/nova/mantle.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/clients/test_openai_base_max_iterations.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/clients/openai_base.py#OpenAIBaseClient",
    "sym:packages/ai-parrot/src/parrot/clients/openai_base.py#OpenAIBaseClient._run_tool_call_loop",
    "sym:packages/ai-parrot/src/parrot/clients/openai_base.py#OpenAIBaseClient._chat_completion",
    "sym:packages/ai-parrot/src/parrot/clients/openai_base.py#OpenAIBaseClient._finalize_budgeted_chat",
    "sym:packages/ai-parrot/src/parrot/clients/openai_base.py#OpenAIBaseClient.ask",
    "sym:packages/ai-parrot/src/parrot/clients/openai_base.py#OpenAIBaseClient.resume",
    "sym:packages/ai-parrot-client-amazon/src/parrot/clients/amazon/nova/mantle.py#BedrockMantleClient",
    "sym:packages/ai-parrot/src/parrot/clients/budget_scope.py#BudgetRegistry",
    "sym:packages/ai-parrot/src/parrot/models/token_budget.py#TokenBudgetPolicy",
    "sym:packages/ai-parrot/src/parrot/clients/openai_base.py#OpenAIBaseClient.__init__",
    "sym:packages/ai-parrot-client-amazon/src/parrot/clients/amazon/nova/mantle.py#BedrockMantleClient.__init__",
    "sym:packages/ai-parrot-client-amazon/src/parrot/clients/amazon/nova/mantle.py#BedrockMantleClient.budget_adapter_factory",
    "sym:packages/ai-parrot/src/parrot/clients/base.py#AbstractClient",
    "sym:packages/ai-parrot/src/parrot/clients/budget_scope.py#current_budget_scope",
    "sym:packages/ai-parrot/src/parrot/core/exceptions.py#BudgetExhausted",
    "sym:packages/ai-parrot/src/parrot/memory/render.py#HistoryMessage",
    "sym:packages/ai-parrot/src/parrot/models/outputs.py#StructuredOutputConfig",
    "sym:packages/ai-parrot/src/parrot/models/responses.py#AIMessage"
  ]
}
```

## Implementation Notes

Use the approved spec's §2 and §7 as the behavior contract. Keep changes confined
to the declared files and preserve unrelated edits. Use the existing environment;
never modify the shared .venv, manifests or lockfile. New functions require types
and docstrings. Format modified Python with black (120 columns), then run ruff.
Log verification under artifacts/logs/. Blueprint FILL IN markers are planning
instructions only; no unfinished placeholders may remain in implementation files.

## Implementation Blueprint

### Steps (in order)

1. Add per-client defaults and constructor resolution — an unconfigured OpenAI base remains unbounded, whereas Mantle opts in with 15.
2. Add the local instruction and copy-on-write request helper — valid OpenAI history retains paired tool messages and never contains the discarded response.
3. Select ordinary versus terminal request arguments at loop entry, then converge on the existing completion block — reservation context, budget finalization and usage must not be bypassed.
4. Pass the resolved limit from ask/resume and consume forced-budget state before deriving metadata — N+2 alone cannot distinguish successful synthesis from replacement budget finalization.
5. Add offline boundary/accounting/budget tests and verify untouched streaming — broad changes to provider SDK dispatch are outside scope.

### `packages/ai-parrot/src/parrot/clients/openai_base.py` (MODIFY)
Anchors rechecked with `grep -F -c`, one occurrence each:
`    budget_adapter_factory: Callable[[], Any] | None = None` (:103);
`        self._timeout = kwargs.pop("timeout", self._default_timeout)` (:141);
`        default_tool_name: str | None = None,` (:553);
`        while getattr(result, "tool_calls", None):` (:640);
`            round_t0 = time.perf_counter()` (:766, within _run_tool_call_loop);
`    async def ask(` (:809). Keep the existing dispatch at :766–804 together.

Add the module constant before the class and merge the following class skeleton.
Pop `max_iterations` beside timeout (None retains the class default), validate before
any public-method request/event, and preserve the original constructor/resume signatures.
```python
ROUND_LIMIT_INSTRUCTION: str = "Answer from the information already available. Do not request tools."

class OpenAIBaseClient(AbstractClient):
    max_iterations: int | None = None

    def _resolve_max_iterations(self, max_iterations: int | None) -> int | None:
        """Resolve the client default, accepting only None or a positive non-bool int."""
        # FILL IN: AC2/3; reject bool explicitly.
        raise NotImplementedError

    @staticmethod
    def _round_limit_request(messages: list[dict[str, Any]], args: dict[str, Any]) -> dict[str, Any]:
        """Append the final instruction and copy args, disabling existing tools."""
        # FILL IN: AC6; tools retained; no tool_choice added when tools absent.
        raise NotImplementedError

    async def _run_tool_call_loop(
        self, *, result: Any, response: Any, messages: list[dict[str, Any]],
        model_str: str, use_tools: bool, args: dict[str, Any],
        call_completion: Callable | None = None, session_id: str | None = None,
        lazy_loading: bool = False, active_tool_names: set | None = None,
        track_usage: bool = False, initial_duration_ms: float = 0.0,
        on_round: Callable | None = None, record_malformed_tool_calls: bool = True,
        default_tool_name: str | None = None, max_iterations: int | None = None,
    ) -> tuple:
        """Run bounded tool rounds and synthesize through the existing dispatch."""
        # FILL IN: merge with existing body, preserve five-tuple.
        # At loop entry, terminal iff resolved limit is not None and executed rounds == limit.
        # terminal: selected_args = _round_limit_request(messages, args); warn with limit.
        # ordinary: retain assistant/tool inserts, lazy updates and on_round; selected_args=args.
        # Both reach :766–804; use selected_args in completion AND budget finalization.
        # After accounting and result assignment: terminal -> mark incomplete if tools; break.
        raise NotImplementedError

    async def ask(
        self, prompt: str, model: Any | None = None, max_tokens: int | None = None,
        temperature: float | None = None, files: list[str | Path] | None = None,
        system_prompt: str | None = None, history: Sequence[HistoryMessage] | None = None,
        structured_output: type | StructuredOutputConfig | None = None,
        tools: list[dict[str, Any]] | None = None, use_tools: bool | None = None,
        lazy_loading: bool = False, max_iterations: int | None = None,
    ) -> AIMessage:
        """Ask with an optional per-call round limit and synthesis marker."""
        # FILL IN: preserve body; resolve before events and pass resolved limit to loop.
        # Marker iff limit is not None, round_number == limit + 2, and not budget-forced.
        # resume uses its client default and consumes _BUDGET_CALL_CTX['forced'] too.
        # Forced resume answer: stop_reason="budget_exhausted", no iteration marker.
        raise NotImplementedError
```
**Why**: all responses, including the discarded one, are billed; synthesize through
the shared block so `call_id` survives and the reservation uses N+2 / phase work.
A terminal response never starts another tool round. Await ledger incompleteness
before public methods attach a report, without inventing reports on unbudgeted calls.
Use existing owner-only finalization on denial; retain partial-answer propagation.

### `packages/ai-parrot-client-amazon/src/parrot/clients/amazon/nova/mantle.py` (MODIFY)
Anchor `    _default_model: str = "openai.gpt-oss-120b"` at :103;
occurrences: 1 (verified with `grep -F -c`). Insert beside it:
```python
    #: Default tool rounds for ask/resume; streaming remains unchanged.
    max_iterations: int | None = 15
```
**Why**: provider-specific default belongs on Mantle, not the shared wire base.

### `packages/ai-parrot/tests/clients/test_openai_base_max_iterations.py` (CREATE)
```python
"""Offline FEAT-1015 regressions for shared OpenAI and Mantle round limits."""
from __future__ import annotations

import copy
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from parrot.clients.openai_base import OpenAIBaseClient
from parrot.clients.amazon.nova.mantle import BedrockMantleClient
from parrot.clients.budget_scope import BudgetRegistry
from parrot.core.exceptions import BudgetExhausted
from parrot.models.token_budget import TokenBudgetPolicy


@pytest.mark.asyncio
async def test_loop_synthesis_after_max_iterations() -> None:
    """The fifth completion synthesizes after exactly three executed tool rounds."""
    # FILL IN: fake call_completion, snapshot args/messages, AC1/6/7.
    raise NotImplementedError


@pytest.mark.asyncio
async def test_loop_synthesis_accumulates_usage_and_advances_budget_round() -> None:
    """All responses count once and the synthesis reservation is original call/N+2/work."""
    # FILL IN: distinct usage, track_usage=True/False, ask-level totals; AC20.
    raise NotImplementedError


@pytest.mark.asyncio
async def test_mantle_synthesis_budget_denial_finalizes() -> None:
    """Root budget finalization replaces denied synthesis exactly once."""
    # FILL IN: ask/resume, forced state, phase final, no marker/tools; AC19.
    raise NotImplementedError


def test_per_client_defaults() -> None:
    """Only Mantle opts into the 15-round default."""
    assert OpenAIBaseClient.max_iterations is None
    assert BedrockMantleClient.max_iterations == 15

# FILL IN: every remaining M3 row below; no network or credentials.
```
**Why**: completion spies must capture immutable snapshots; otherwise later history
mutation can conceal an unanswered discarded tool call.

### FILL IN checklist
- [ ] Resolver, constructor, request helper and optional arguments.
- [ ] Terminal branch, shared dispatch, usage/context preservation and forced-state handling.
- [ ] ask/resume marker and incomplete-ledger behavior; all M3 tests below.
- [ ] Stream byte comparison and no-limit regression over 20 executed rounds.


## Acceptance Criteria

- [ ] At limit N, at most N tool rounds and N+2 requests; a normal N+1 answer has no synthesis/marker; no-limit path completes 20 tool rounds unchanged (AC1/8).
- [ ] Base default None, Mantle 15, constructor override 2, per-call override, and invalid-value rejection all work without premature events/requests (AC2/3).
- [ ] Synthesis retains tools, sets tool_choice=none and appends exactly one user instruction; discarded response is absent; no-tools args stay free of tool_choice; args input is not mutated (AC6).
- [ ] Usage includes discarded and synthesis responses exactly once; request N+2 reserves under original call_id and phase work; ask exposes totals and rounds; track_usage=False works (AC20).
- [ ] Both public methods mark only non-budget-forced synthesis, never execute terminal tools, and mark active answer_complete=False even with text when terminal tools remain (AC4/7/21).
- [ ] Denied synthesis uses reserved finalization once or propagates child/claimed/exhausted/failed-finalization BudgetExhausted with partial evidence; resume sets budget_exhausted and omits the iteration marker (AC19).
- [ ] OpenAI ask_stream is byte-identical to e8ac9cce7e; other provider overrides, base.py and manifests stay untouched (AC17/18).

## Validation Commands

- `pytest packages/ai-parrot/tests/clients/test_openai_base_max_iterations.py -q`

## Test Specification

Implement all M3 rows in spec §4: synthesis after max, answer on N+1, 20-round no-limit parity, terminal tools for ask/resume with and without budget, usage/context accounting, root budget-denial finalization, child/claimed/exhausted/failed-finalization propagation, helper without tools, ask/resume marker conditions, invalid values, client defaults/instance override, and unchanged stream signature/body. Patch actual completion seams, not the loop under test. Existing Mantle budget/parity suites remain unmodified and run via the cached feature contract.

## Agent Instructions

1. Implement in the feature worktree provisioned by
   `parrot sdd worktree ensure --slug amazon-bedrock-fixes --feature-id FEAT-1015`.
2. Read the spec and confirm dependencies are done in
   `sdd/tasks/index/amazon-bedrock-fixes.json`.
3. Reverify the Codebase Contract and anchors before editing. Refresh any stale
   delegation packet first; do not invent signatures or broaden file ownership.
4. Update this task's index status to in-progress with its start timestamp.
5. Apply the blueprint and complete its checklist; preserve the non-goals.
6. Run the task validation commands and applicable lint/format checks, saving logs.
7. Commit only declared implementation files.
8. Finalize using `parrot sdd task finalize` with real TaskCompletionEvidence and
   the exact implementation HEAD. Let it write the Completion Note and move the
   task; do not manually move the task or claim unrun checks passed.
9. Inspect and commit only this task's SDD completion state.

## Completion Note


- Task: TASK-6375
- Feature: amazon-bedrock-fixes
- Implementation SHA: d2abe87fb4696620502eb9de0e53584cf2f39004
- Closed at (UTC): 2026-12-12T01:02:29+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 2 (kimi-k3 empty_delivery, then codex) · Duration: 866s · Tokens: n/a |
