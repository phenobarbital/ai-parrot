# TASK-6374: Bound Converse ask and resume tool rounds

**Feature**: FEAT-1015 — Amazon Bedrock fixes — bounded tool loops, botocore key auth, live Nova E2E
**Spec**: `sdd/specs/amazon-bedrock-fixes.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6373
**Assigned-to**: unassigned

## Context

Implement spec §3 M2, §2 protocol and budget semantics, and AC1–5,7–8,18–19,21. A tool round counts a response whose tools actually execute; ordinary request N+1 remains enabled, followed by synthesis only when it requests more tools.

## Scope

**Ladder**: R7 · reuses `BedrockBudgetAdapter.prepare_finalization` — verified: `packages/ai-parrot-client-amazon/src/parrot/clients/amazon/budget.py:184`; `_get_budget_adapter` — verified: `bedrock.py:526`; existing loops `bedrock.py:1424,2186`; no `BedrockConverseBase.max_iterations` · est. ~55 LOC

Add the class default 15, constructor override, per-call ask argument, `_resolve_max_iterations`, `_round_limit_payload`, and bounded ask/resume loop branches. Add focused offline tests. Preserve stream source byte-for-byte, all existing tests, SDK dispatch, lifecycle, retry and budget behavior.

**Parallel**: true
**Parallelism notes**: Depends on TASK-6373 because both modify packages/ai-parrot-client-amazon/src/parrot/clients/amazon/bedrock.py; preserve its load_token change. The new Converse test file is owned only by this task.

**NOT in scope**: files outside the declared table; dependency changes; stream behavior changes;
new provider defaults outside this spec; implementing another task's deliverable.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-client-amazon/src/parrot/clients/amazon/bedrock.py` | MODIFY | Client limit, helpers, ask/resume synthesis |
| `packages/ai-parrot-client-amazon/tests/unit/test_bedrock_max_iterations.py` | CREATE | Offline Converse regression coverage |

## Codebase Contract (Anti-Hallucination)

Verified against dev during task authoring on 2026-12-11; production edit anchors
match the approved spec. Re-read all target anchors after dependencies land.

### Verified Imports
```python
from __future__ import annotations
from typing import Any, Dict, List, Optional, Sequence, Union  # bedrock.py:45, existing
from parrot.clients.amazon.bedrock import BedrockConverseClient  # multiround test:26
from parrot.clients.amazon.nova import NovaClient  # nova/__init__.py:9, client.py:34
from parrot.models.basic import ToolCall  # models/basic.py:23, bedrock.py:61
from parrot.clients.budget_scope import BudgetRegistry, current_budget_scope  # :121, :34
from parrot.models.token_budget import TokenBudgetPolicy  # :25
from parrot.core.exceptions import BudgetExhausted  # bedrock.py:59
from pathlib import Path  # stdlib; existing bedrock.py:44
from parrot.memory.render import HistoryMessage  # existing bedrock.py:47
from parrot.models.outputs import StructuredOutputConfig  # existing bedrock.py:65
from parrot.models.responses import AIMessage  # existing bedrock.py:64
import copy  # stdlib; snapshot mutable request payloads
import inspect  # stdlib; stream signature check
from unittest.mock import AsyncMock, patch  # stdlib
import pytest  # declared dev dependency
```
Keep existing production imports; additional test utilities must be verified before use.
### Existing Signatures to Use
- `packages/ai-parrot-client-amazon/src/parrot/clients/amazon/bedrock.py:252–267`: constructor retains all AWS/guardrail arguments and `**kwargs`.
- At :1250–1270, `ask` retains all existing arguments through `guardrail_version`; :2090 has `async resume(self, session_id: str, user_input: str, state: Dict[str, Any], tools: list | None = None) -> AIMessage`.
- At :526: `_get_budget_adapter(self) -> BedrockBudgetAdapter`; :564–578:
  `async _finalize_budgeted(self, payload, *, bedrock_messages, content_blocks, all_tool_calls, call_id, round_number, resolved_model, partial_text, stream=False) -> Any`.
- `packages/ai-parrot-client-amazon/src/parrot/clients/amazon/budget.py:184`: `prepare_finalization(self, frame: dict[str, Any]) -> dict[str, Any]`.
  Deep-copies via canonical JSON, removes toolConfig, rewrites tool blocks, appends the fixed instruction.
- `packages/ai-parrot-client-amazon/src/parrot/clients/amazon/bedrock.py:597–605`: successful calls become `tc.model_dump()` or `vars(tc)`;
  frame keys are `payload`, `completed_tool_calls`, `pending_tool_calls`, `answer_text`.
- `packages/ai-parrot-client-amazon/tests/unit/test_bedrock_multiround_usage.py:37–57`: local `_tool_round(tool_use_id, usage, tool_name="t")` and `_final_round(usage, text="done")` shapes; :72–92 mocks `_sdk_create` and `_execute_tool`.
- `BudgetRegistry.create(TokenBudgetPolicy(...))` and active scopes follow the existing token-budget tests; ledger `set_answer_complete(False)` is awaited (bedrock.py:1516,2230).
### Does NOT Exist
- The new limit attribute, resolver, and payload helper, or the new unit-test file.
- An `instruction=` parameter to `prepare_finalization`; use its existing frame contract.
- A per-call `resume(max_iterations=...)` interface or stream limit argument; neither is introduced.
Freshness correction at task authoring: FEAT-1013's ToolLoopGuard and
`AbstractClient._current_tool_loop_guard` now exist on dev. They remain outside
this task's edits; do not copy the spec's stale absence assertion or add guard adoption.


## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-client-amazon/src/parrot/clients/amazon/bedrock.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-client-amazon/tests/unit/test_bedrock_max_iterations.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-client-amazon/src/parrot/clients/amazon/bedrock.py#BedrockConverseBase",
    "sym:packages/ai-parrot-client-amazon/src/parrot/clients/amazon/bedrock.py#BedrockConverseBase.ask",
    "sym:packages/ai-parrot-client-amazon/src/parrot/clients/amazon/bedrock.py#BedrockConverseBase.resume",
    "sym:packages/ai-parrot-client-amazon/src/parrot/clients/amazon/bedrock.py#BedrockConverseBase._get_budget_adapter",
    "sym:packages/ai-parrot-client-amazon/src/parrot/clients/amazon/bedrock.py#BedrockConverseBase._finalize_budgeted",
    "sym:packages/ai-parrot-client-amazon/src/parrot/clients/amazon/budget.py#BedrockBudgetAdapter.prepare_finalization",
    "sym:packages/ai-parrot-client-amazon/src/parrot/clients/amazon/nova/client.py#NovaClient",
    "sym:packages/ai-parrot/src/parrot/models/basic.py#ToolCall",
    "sym:packages/ai-parrot/src/parrot/clients/budget_scope.py#BudgetRegistry",
    "sym:packages/ai-parrot/src/parrot/models/token_budget.py#TokenBudgetPolicy",
    "sym:packages/ai-parrot-client-amazon/src/parrot/clients/amazon/bedrock.py#BedrockConverseClient",
    "sym:packages/ai-parrot-client-amazon/src/parrot/clients/amazon/bedrock.py#BedrockConverseBase.__init__",
    "sym:packages/ai-parrot-client-amazon/src/parrot/clients/amazon/bedrock.py#BedrockConverseBase._sdk_create",
    "sym:packages/ai-parrot/src/parrot/clients/budget_scope.py#current_budget_scope",
    "sym:packages/ai-parrot/src/parrot/core/exceptions.py#BudgetExhausted",
    "sym:packages/ai-parrot/src/parrot/memory/render.py#HistoryMessage",
    "sym:packages/ai-parrot/src/parrot/models/outputs.py#StructuredOutputConfig",
    "sym:packages/ai-parrot/src/parrot/models/responses.py#AIMessage",
    "sym:packages/ai-parrot-client-amazon/tests/unit/test_bedrock_multiround_usage.py#_tool_round",
    "sym:packages/ai-parrot-client-amazon/tests/unit/test_bedrock_multiround_usage.py#_final_round"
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

1. Add the default, constructor storage and strict value resolution — bool, zero, negatives and strings must fail before any client request or lifecycle event; None resolves to the instance/class default.
2. Build synthesis through the existing budget adapter — Converse rejects tool blocks when toolConfig is absent; the caller's payload must stay unchanged.
3. At each existing ask/resume response branch, discard an over-limit tool response before it enters history, then reuse the existing loop dispatch — this preserves fallback, budget admission, accounting and events.
4. Stop after the synthesis response without executing tools; set the marker only for a successful non-budget-forced synthesis and mark active budget ledgers incomplete when tools remain — budget finalization has precedence.
5. Implement the full M2 test matrix in the new test file and compare stream source with e8ac9cce7e — this proves boundary behavior and the declared non-goal.

### `packages/ai-parrot-client-amazon/src/parrot/clients/amazon/bedrock.py` (MODIFY)
All anchors below were rechecked with `grep -F -c` at task authoring.
Each has one occurrence except `        while True:`, which has two and is
qualified by the method and call-id assignment below.

| Edit | Verified anchor / location |
|---|---|
| Class default | `budget_supported_methods = frozenset({"ask", "ask_stream", "resume", "invoke"})`, :250 |
| Constructor argument | `        aws_bearer_token: Optional[str] = None,`, :265 |
| Constructor storage | `        self._aws_id = aws_id`, :318 |
| Helpers after entire method | `    def _partial_text_from_messages(bedrock_messages: List[Dict[str, Any]]) -> str:`, :553 |
| ask signature | `    async def ask(`, :1250 |
| ask loop | `        _budget_call_id = str(uuid.uuid4())`, :1419 → `_budget_forced = False` → `while True:`, :1424 |
| resume loop | `        _budget_call_id_r = str(uuid.uuid4())`, :2183 → `_budget_forced = False` → `while True:`, :2186 |

Merge this skeleton into the existing class; signatures below describe only the
new helpers and the changed ask signature. Keep the existing constructor signature,
insert `max_iterations: Optional[int] = None` after aws_bearer_token, and store its
resolved override before `self._aws_id = aws_id`. Preserve the unchanged resume signature.
```python
    max_iterations: int = 15

    def _resolve_max_iterations(self, max_iterations: Optional[int]) -> int:
        """Resolve the client default and reject non-positive integers and bool."""
        # FILL IN: AC2/3; None uses self.max_iterations and cannot resolve to None.
        raise NotImplementedError

    def _round_limit_payload(
        self, payload: Dict[str, Any], *, all_tool_calls: List[ToolCall]
    ) -> Dict[str, Any]:
        """Build a copied tools-disabled request from executed evidence."""
        # FILL IN: AC5; successful calls use the frame shape at :597–605.
        # pending_tool_calls=[], answer_text=""; prepare_finalization(frame).
        raise NotImplementedError

    async def ask(
        self, prompt: str, model: Optional[str] = None,
        max_tokens: Optional[int] = None, temperature: Optional[float] = None,
        files: Optional[List[Union[str, Path]]] = None,
        system_prompt: Optional[str] = None,
        history: Optional[Sequence[HistoryMessage]] = None,
        structured_output: Union[type, StructuredOutputConfig, None] = None,
        tools: Optional[List[Dict[str, Any]]] = None, use_tools: Optional[bool] = None,
        deep_research: bool = False, background: bool = False,
        lazy_loading: bool = False, thinking_budget: Optional[int] = None,
        output_schema: Optional[Dict[str, Any]] = None, prompt_cache: bool = False,
        guardrail_id: Optional[str] = None, guardrail_version: Optional[str] = None,
        max_iterations: Optional[int] = None,
    ) -> AIMessage:
        """Ask with bounded tool rounds and one separate synthesis turn if needed."""
        # FILL IN: merge into existing body, never replace it with a new dispatch.
        # Resolve at entry; resume resolves None at entry.
        # After existing accounting, if synthesis was dispatched, finish unconditionally.
        # Otherwise, before tool execution when executed rounds == limit:
        # discard response; payload = self._round_limit_payload(...); continue.
        # Warn once with the resolved limit, including per-call overrides.
        # Both methods: marker only for synthesis response and not _budget_forced.
        # Await ledger.set_answer_complete(False) for terminal tool requests before report.
        raise NotImplementedError
```
**Why**: request N+1 remains ordinary. Usage from its discarded response and
request N+2 must survive. Keep budget-denial branches and the retry path in place.
When preparing synthesis, do not append discarded tool calls to either message
list or pending-call evidence. Detect terminal `tool_use` **or** any `toolUse`
block even under another stop reason. Do not set an incomplete ledger back to true.
The adapter's bytes-to-string limitation remains documented, not repaired here.

### `packages/ai-parrot-client-amazon/tests/unit/test_bedrock_max_iterations.py` (CREATE)
```python
"""Offline regressions for FEAT-1015 Converse round limits."""
from __future__ import annotations

import copy
import inspect
from unittest.mock import AsyncMock, patch

import pytest

from parrot.clients.amazon.bedrock import BedrockConverseClient
from parrot.clients.amazon.nova import NovaClient
from parrot.clients.budget_scope import BudgetRegistry
from parrot.core.exceptions import BudgetExhausted
from parrot.models.token_budget import TokenBudgetPolicy


@pytest.mark.asyncio
async def test_ask_synthesis_after_max_iterations() -> None:
    """Three executed rounds yield five requests and a rewritten synthesis payload."""
    # FILL IN: capture deep copies at _sdk_create; AC1/4/5/7 and usage totals.
    raise NotImplementedError


@pytest.mark.asyncio
async def test_synthesis_tool_use_not_executed() -> None:
    """Terminal tools are ignored and active budget reports remain incomplete."""
    # FILL IN: ask/resume × budget/no budget × stopReason/block-only; AC21.
    raise NotImplementedError


@pytest.mark.asyncio
async def test_synthesis_budget_denial_uses_finalize_budgeted() -> None:
    """Denied synthesis preserves root finalization and child propagation."""
    # FILL IN: root success, child, claimed/exhausted/failed finalization; AC19.
    raise NotImplementedError


def test_default_is_15() -> None:
    """Converse and Nova inherit the same default."""
    assert BedrockConverseClient.max_iterations == 15
    assert NovaClient.max_iterations == 15

# FILL IN: add the remaining named M2 cases from Test Specification below.
# Patch client initialization as well as dispatch so no SDK/network is opened.
```
**Why**: fake responses exercise the actual client loops, with snapshots preventing
later payload mutation from hiding an invalid earlier request.

### FILL IN checklist
- [ ] Strict resolver, constructor/per-call wiring, both loop branches and marker.
- [ ] Successful-call frame and one warning containing the actual resolved limit.
- [ ] Terminal completeness, budget precedence, and all M2 test rows below.
- [ ] Unchanged stream source and unchanged existing regression files.


## Acceptance Criteria

- [ ] At N=3, exactly 3 tool rounds and 5 requests occur only when request 4 requests tools; its content is discarded but its usage is counted (AC1).
- [ ] A request-4 answer or earlier answer has no synthesis instruction or marker; ordinary payloads remain unchanged (AC4/8).
- [ ] Default is 15 on Converse/Nova; constructor and ask overrides work; 0, -1, True, strings and invalid client defaults raise before requests/events (AC2/3).
- [ ] Synthesis payload contains neither toolConfig nor toolUse/toolResult and is built through prepare_finalization without mutating its input (AC5).
- [ ] ask/resume never execute synthesis tools; tool_use or toolUse marks any active ledger answer_complete=False even with text; unbudgeted calls gain no budget report (AC7/21).
- [ ] Denied synthesis uses owner-only finalization once, returns budget_exhausted without iteration marker, or propagates BudgetExhausted with partial evidence for child/unavailable/failed finalization (AC19).
- [ ] Both streams are outside edits; Converse ask_stream stays byte-identical to e8ac9cce7e (AC18); no base.py, guard, dependency or lockfile edits.

## Validation Commands

- `pytest packages/ai-parrot-client-amazon/tests/unit/test_bedrock_max_iterations.py -q`

## Test Specification

Implement every M2 row in spec §4: `test_ask_synthesis_after_max_iterations`, `test_ask_answer_on_request_after_last_round`, `test_ask_below_limit_is_unchanged`, `test_synthesis_tool_use_not_executed`, `test_resume_uses_client_default`, `test_default_is_15`, `test_invalid_max_iterations_raises`, `test_synthesis_budget_denial_uses_finalize_budgeted`, `test_ask_stream_is_untouched`. Parameterize ask/resume and budget/no-budget where specified. Existing multi-round/budget/cache regressions belong to the cached feature contract and remain unmodified.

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


- Task: TASK-6374
- Feature: amazon-bedrock-fixes
- Implementation SHA: 8d0e43d1bc201be175f784a69c054fbb4b606883
- Closed at (UTC): 2026-12-12T01:12:27+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 (salvaged) · Duration: 289s · Tokens: 4534883/20365 |
