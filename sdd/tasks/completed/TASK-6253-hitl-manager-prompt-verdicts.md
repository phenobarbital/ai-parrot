# TASK-6253: Manager response verdicts and prompt lifecycle updates

**Feature**: FEAT-993 — Update Sent HITL Adaptive Cards in Teams
**Spec**: `sdd/specs/hitl-update-adaptive-cards.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6252
**Assigned-to**: unassigned

---

## Context

Implement spec §3 Module 2 for FEAT-993. Terminal claims are authoritative. Detaching cosmetic work only after a successful commit preserves waiter latency and ensures losing races cannot initiate terminal updates.

---

## Scope

**Ladder**: R7 · reuses `_delivery_records` — verified: `packages/ai-parrot/src/parrot/human/manager.py:547`; `_spawn` — verified: `manager.py:188`; `_persist_result` — verified: `manager.py:411`. Does NOT Exist: any `cancel_interaction` or channel update call in `manager.py` (query: `grep -n 'cancel_interaction' packages/ai-parrot/src/parrot/human/manager.py`) · serves G2, G3, G4, G5, AC 3–7 · new code 2 private methods, return values on `receive_response`, 3 call sites · est. ~80 LOC

Exit map: unknown/late/delivery-error/incompatible/vanished/stale-tier/duplicate/lost-race -> None; escalate sentinel and escalation intent -> ESCALATED; successful partial commit -> RECORDED; terminal winner -> _prompt_state_for. Preserve every existing check, retry and audit effect in its current order. Test approval conflict/non-boolean results as COMPLETED. For _update_prompts, delivery_id is record['attempt']; filter record['tier_level'] only when requested. Use AsyncMock(return_value=True) explicitly for successful hook assertions and retain a non-awaitable MagicMock regression. Reuse existing journal doubles without modifying conftest.py. Add normal/manual and timeout/off-hours tier coverage in test_tier_callbacks.py; the other new manager tests belong to test_human_manager.py.

### Binding module requirements (spec §3)

- **Path**: `packages/ai-parrot/src/parrot/human/manager.py`
- **Responsibility**: return a verdict from `receive_response`; ask channels to update prompts at terminal
  results and when a tier is left.
- **Depends on**: Module 1 (`PromptState`, `HumanChannel.update_interaction`).
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot/src/parrot/human/manager.py  (modifies)
  class HumanInteractionManager:  # verified: manager.py:62
      async def receive_response(self, response: HumanResponse) -> Optional[PromptState]:  # verified: manager.py:1686
          """Record an authenticated submission before classification and consensus.

          Returns:
              The state the responder's own prompt should now show, or None when the response was
              ignored (unknown interaction, late, delivery error, incompatible, stale tier, duplicate,
              lost race). ESCALATED after an escalate click or escalation intent; RECORDED when the
              vote was accepted and consensus is not reached; otherwise the terminal state of the
              result this response produced.
          """

      @staticmethod
      def _prompt_state_for(interaction: HumanInteraction, result: InteractionResult) -> PromptState:
          """Map a terminal result to a prompt state.

          COMPLETED status on an APPROVAL interaction with a boolean consolidated value gives APPROVED
          or REJECTED; any other COMPLETED gives COMPLETED; CANCELLED gives CANCELLED; every other
          status gives EXPIRED.
          """

      async def _update_prompts(
          self,
          interaction_id: str,
          state: PromptState,
          *,
          tier_level: Optional[int] = None,
          respondent: Optional[str] = None,
          decided_at: Optional[datetime] = None,
      ) -> None:
          """Ask each channel to update the prompts it sent for this interaction. Never raises.

          Reads the delivery records (``_delivery_records``, verified: manager.py:547; each has
          ``attempt``, ``channel``, ``recipient``, ``tier_level``), keeps those of ``tier_level`` when
          given, and awaits ``update_interaction`` on the registered channel of each record. A missing
          channel, an unreadable journal and any exception from a channel are logged and skipped.
          """
  ```
  Call sites (no new public symbol):
  - `_persist_result` (verified: `manager.py:411`): when `commit_terminal` returns `True`,
    `self._spawn(self._update_prompts(result.interaction_id, self._prompt_state_for(interaction, result),
    respondent=<display name>, decided_at=<now UTC>))`. The display name is
    `metadata.get("respondent_name") or respondent` of the last entry of `result.responses`, or `None`.
  - `_escalate_to_next_tier` (verified: `manager.py:2257`), after each successful `commit_progress`
    (normal path and off-hours-skip path):
    `self._spawn(self._update_prompts(interaction.interaction_id, PromptState.ESCALATED, tier_level=source_level))`.

**NOT in scope**: other modules' production changes, new dependencies, retry infrastructure, event-bus redesign, Action.Execute, locale frameworks or changes to server-side authorization/consensus.

**Parallelism**: Consumes PromptState and HumanChannel.update_interaction from TASK-6252; owns manager.py and existing manager/tier-callback tests without overlapping another task's writers.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/human/manager.py` | MODIFY | Module 2 deliverable |
| `packages/ai-parrot/tests/test_human_manager.py` | MODIFY | Focused regression coverage |
| `packages/ai-parrot/tests/human/test_tier_callbacks.py` | MODIFY | Focused regression coverage |

---

## Codebase Contract (Anti-Hallucination)

Verified against `ca6be54e2284836cc9039aa370f5a6cc9a4790a4` on dev. Dependency-created symbols are explicitly marked below; recheck after dependencies land.

### Verified Imports

```python
from datetime import datetime, timezone
from typing import Optional
from unittest.mock import AsyncMock, MagicMock
import pytest
from parrot.human.manager import HumanInteractionManager
from parrot.human.models import HumanInteraction, HumanResponse, InteractionResult, InteractionStatus, InteractionType
# manager.py retains relative .models imports; PromptState is supplied by TASK-6252.
# test_human_manager.py: from .human.conftest import _RecordingHitlJournal
# test_tier_callbacks.py: from .conftest import InMemoryRedis, _RecordingHitlJournal
from parrot.human.models import PromptState  # supplied by TASK-6252
```

Standard-library imports are runtime-provided. pytest is declared in root pyproject.toml; Pydantic in core; Bot Framework is provided by the existing integrations msteams dependencies. Repository import evidence is in the signatures below and the existing import blocks of each target.

### Existing Signatures to Use

```python
# packages/ai-parrot/src/parrot/human/manager.py:62
class HumanInteractionManager():
# packages/ai-parrot/src/parrot/human/manager.py:1686
async def receive_response(self, response: HumanResponse) -> None:
# packages/ai-parrot/src/parrot/human/manager.py:411
async def _persist_result(self, result: InteractionResult, *, interaction: HumanInteraction, events: list[HitlLifecycleEvent]) -> bool:
# packages/ai-parrot/src/parrot/human/manager.py:188
def _spawn(self, coro: Coroutine[Any, Any, None]) -> asyncio.Task:
# packages/ai-parrot/src/parrot/human/manager.py:547
async def _delivery_records(self, interaction_id: str) -> list[dict[str, Any]]:
# packages/ai-parrot/src/parrot/human/manager.py:2257
async def _escalate_to_next_tier(self, interaction: HumanInteraction, channel: str, cause: str='timeout', _depth: int=0, source_advance_emitted: bool=False, actor_id: str | None=None, response: HumanResponse | None=None, _conflicts: int=0) -> None:
```

```python
# packages/ai-parrot/src/parrot/human/models.py:640
class HumanResponse(BaseModel):
# packages/ai-parrot/src/parrot/human/models.py:692
class InteractionResult(BaseModel):
```

```python
# packages/ai-parrot/tests/test_human_manager.py:28
def mock_channel():
# packages/ai-parrot/tests/test_human_manager.py:40
def mock_redis():
# packages/ai-parrot/tests/test_human_manager.py:51
def manager(mock_channel, mock_redis):
```

```python
# packages/ai-parrot/tests/human/test_tier_callbacks.py:63
async def _drain() -> None:
# packages/ai-parrot/tests/human/test_tier_callbacks.py:69
def _policy(policy_id: str, *, callback=None, tier_callback=None, action_type: EscalationActionType=EscalationActionType.INTERACT) -> EscalationPolicy:
# packages/ai-parrot/tests/human/test_tier_callbacks.py:94
def _interaction(policy: EscalationPolicy, *, level: int=1) -> HumanInteraction:
```

```python
# packages/ai-parrot/tests/human/conftest.py:113
class InMemoryRedis():
# packages/ai-parrot/tests/human/conftest.py:169
class _RecordingHitlJournal():
```

```python
# packages/ai-parrot/src/parrot/human/journal.py:455
async def deliveries(self, interaction_id: str) -> list[dict[str, Any]]:
```

### Does NOT Exist

- _prompt_state_for and _update_prompts do not exist yet.
- The manager does not call cancel_interaction; add the optional hook path, not cancellation calls.
- HumanResponse.respondent_name does not exist: presentation data belongs in metadata.
- advance_chain returns None; do not invent a success return or alter its API.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/human/manager.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/test_human_manager.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/human/test_tier_callbacks.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/human/manager.py#HumanInteractionManager",
    "sym:packages/ai-parrot/src/parrot/human/manager.py#HumanInteractionManager.receive_response",
    "sym:packages/ai-parrot/src/parrot/human/manager.py#HumanInteractionManager._persist_result",
    "sym:packages/ai-parrot/src/parrot/human/manager.py#HumanInteractionManager._spawn",
    "sym:packages/ai-parrot/src/parrot/human/manager.py#HumanInteractionManager._delivery_records",
    "sym:packages/ai-parrot/src/parrot/human/manager.py#HumanInteractionManager._escalate_to_next_tier",
    "sym:packages/ai-parrot/src/parrot/human/models.py#HumanResponse",
    "sym:packages/ai-parrot/src/parrot/human/models.py#InteractionResult",
    "sym:packages/ai-parrot/tests/test_human_manager.py#mock_channel",
    "sym:packages/ai-parrot/tests/test_human_manager.py#mock_redis",
    "sym:packages/ai-parrot/tests/test_human_manager.py#manager",
    "sym:packages/ai-parrot/tests/human/test_tier_callbacks.py#_drain",
    "sym:packages/ai-parrot/tests/human/test_tier_callbacks.py#_policy",
    "sym:packages/ai-parrot/tests/human/test_tier_callbacks.py#_interaction",
    "sym:packages/ai-parrot/tests/human/conftest.py#InMemoryRedis",
    "sym:packages/ai-parrot/tests/human/conftest.py#_RecordingHitlJournal",
    "sym:packages/ai-parrot/src/parrot/human/journal.py#HitlEventJournal.deliveries"
  ]
}
```

---

## Implementation Notes

Keep changes limited to declared files. Use typed functions and Google-style docstrings; preserve existing import conventions. Use the shared activated venv and prefix worktree tests with PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-integrations/src. Do not uv sync in a worktree. Store validation output under artifacts/logs/FEAT-993/. No source implementation is part of this planning run.

No Delegation Contract is signed: the blueprints retain bounded test/behavior or documentation decisions and therefore use the normal implementation route.

---

## Implementation Blueprint

These are scoped edit fragments, not replacement files unless marked CREATE. Complete every FILL IN before finalizing implementation.

### Steps (in order)

1. Recheck the listed anchors and dependency contracts — source freshness protects against unrelated changes.
2. Apply the mechanical signatures, imports and wiring below — the spec fixes their public contract.
3. Complete the bounded behaviors and test cases from Scope — tests must exercise the stated outcomes.
4. Run this task's Validation Commands and changed-file lint — verify the contract without widening scope.

### `packages/ai-parrot/src/parrot/human/manager.py` (MODIFY)

Verified attachment points (fixed-string `grep -F -c`):

- Anchor: ``    async def receive_response(self, response: HumanResponse) -> None:``; occurrences: 1; `packages/ai-parrot/src/parrot/human/manager.py:1686`.
- Anchor: ``    async def _persist_result(``; occurrences: 1; `packages/ai-parrot/src/parrot/human/manager.py:411`.
- Anchor: ``        if timeout_task and not timeout_task.done() and timeout_task is not asyncio.current_task():``; occurrences: 1; `packages/ai-parrot/src/parrot/human/manager.py:2511`.
- Anchor: ``                "Tier %d (%s) is off-hours for interaction %s; skipping.",``; occurrences: 1; `packages/ai-parrot/src/parrot/human/manager.py:2348`.

```python
# Anchor: '    async def receive_response(self, response: HumanResponse) -> None:'; occurrences: 1; verified: packages/ai-parrot/src/parrot/human/manager.py:1686
# Anchor: '    async def _persist_result('; occurrences: 1; verified: packages/ai-parrot/src/parrot/human/manager.py:411
# Anchor: '        if timeout_task and not timeout_task.done() and timeout_task is not asyncio.current_task():'; occurrences: 1; verified: packages/ai-parrot/src/parrot/human/manager.py:2511
# Anchor: '                "Tier %d (%s) is off-hours for interaction %s; skipping.",'; occurrences: 1; verified: packages/ai-parrot/src/parrot/human/manager.py:2348
# Add PromptState to the existing .models import.
# REPLACE receive_response's annotation, preserving every existing branch in order.
async def receive_response(self, response: HumanResponse) -> Optional[PromptState]:
    """Record an authenticated submission and return its prompt verdict.

    Returns:
        None for ignored submissions; ESCALATED for accepted escalation signals;
        RECORDED for committed partial consensus; the terminal state for a winner.
    """
    # FILL IN: preserve current body; apply the exit map in this task's Scope.

@staticmethod
def _prompt_state_for(interaction: HumanInteraction, result: InteractionResult) -> PromptState:
    """Map a terminal result to its cosmetic prompt state."""
    # FILL IN: COMPLETED approval + exact bool -> APPROVED/REJECTED;
    # other COMPLETED -> COMPLETED; CANCELLED -> CANCELLED; all else -> EXPIRED.

async def _update_prompts(
    self, interaction_id: str, state: PromptState, *, tier_level: Optional[int] = None,
    respondent: Optional[str] = None, decided_at: Optional[datetime] = None,
) -> None:
    """Update journaled deliveries best-effort, optionally limited to one tier."""
    # FILL IN: catch unreadable journal; filter tier; resolve record channel;
    # await update_interaction with record attempt/recipient and supplied display data.
    # Log missing channels and isolate every delivery error (including TypeError).

# In _persist_result, replace the direct return of commit_terminal:
won = await journal.commit_terminal(interaction=interaction, result=result, events=events)
if won:
    last_response = result.responses[-1] if result.responses else None
    respondent = (
        last_response.metadata.get("respondent_name") or last_response.respondent
        if last_response is not None else None
    )
    self._spawn(self._update_prompts(
        result.interaction_id, self._prompt_state_for(interaction, result),
        respondent=respondent, decided_at=datetime.now(timezone.utc),
    ))
return won

# In BOTH successful _escalate_to_next_tier commit_progress paths,
# immediately after `interaction = after`, before notifications/recursive advance:
self._spawn(self._update_prompts(
    interaction.interaction_id, PromptState.ESCALATED, tier_level=source_level,
))
```

**Why**: Terminal claims are authoritative. Detaching cosmetic work only after a successful commit preserves waiter latency and ensures losing races cannot initiate terminal updates. For the off-hours path, attach after `interaction = after` at current line 2413 inside the uniquely anchored off-hours branch; for normal advance, attach after line 2508 before the unique timeout-task condition. Both edits follow successful commit_progress, never the conflict branch.

### `packages/ai-parrot/tests/test_human_manager.py` (MODIFY)

Verified attachment points (fixed-string `grep -F -c`):

- Anchor: ``def manager(mock_channel, mock_redis):``; occurrences: 1; `packages/ai-parrot/tests/test_human_manager.py:51`.

```python
# Anchor: 'def manager(mock_channel, mock_redis):'; occurrences: 1; verified: packages/ai-parrot/tests/test_human_manager.py:51
from parrot.human.models import PromptState

# Append tests beside the verified anchor; retain the existing regression suite.
@pytest.mark.asyncio
async def test_receive_response_returns_state_on_first_response() -> None:
    """an accepted approval returns APPROVED, a rejection REJECTED."""
    # FILL IN: arrange existing helpers, exercise the behavior, assert the stated outcome.

@pytest.mark.asyncio
async def test_receive_response_returns_recorded_on_partial_consensus() -> None:
    """ALL_REQUIRED with two targets: first vote returns RECORDED."""
    # FILL IN: arrange existing helpers, exercise the behavior, assert the stated outcome.

@pytest.mark.asyncio
async def test_receive_response_returns_none_when_ignored() -> None:
    """late, duplicate and unknown-interaction responses return None."""
    # FILL IN: arrange existing helpers, exercise the behavior, assert the stated outcome.

@pytest.mark.asyncio
async def test_receive_response_returns_escalated_on_escalate_click() -> None:
    """the escalate sentinel on a policy-bound interaction returns ESCALATED."""
    # FILL IN: arrange existing helpers, exercise the behavior, assert the stated outcome.

@pytest.mark.asyncio
async def test_terminal_result_updates_every_delivery() -> None:
    """two targets: after the decision `update_interaction` is awaited once per delivery with the terminal state and the respondent name."""
    # FILL IN: arrange existing helpers, exercise the behavior, assert the stated outcome.

@pytest.mark.asyncio
async def test_cancel_and_timeout_states() -> None:
    """`cancel_pending` gives CANCELLED, a timeout gives EXPIRED."""
    # FILL IN: arrange existing helpers, exercise the behavior, assert the stated outcome.

@pytest.mark.asyncio
async def test_update_prompts_swallows_channel_errors() -> None:
    """a channel that raises, a missing channel and a channel mock that is not awaitable do not break the terminal path."""
    # FILL IN: arrange existing helpers, exercise the behavior, assert the stated outcome.
```

**Why**: Terminal claims are authoritative. Detaching cosmetic work only after a successful commit preserves waiter latency and ensures losing races cannot initiate terminal updates. Reuse the fixtures and helpers listed in the contract; assert outcomes rather than copying the implementation.

### `packages/ai-parrot/tests/human/test_tier_callbacks.py` (MODIFY)

Verified attachment points (fixed-string `grep -F -c`):

- Anchor: ``async def _drain() -> None:``; occurrences: 1; `packages/ai-parrot/tests/human/test_tier_callbacks.py:63`.

```python
# Anchor: 'async def _drain() -> None:'; occurrences: 1; verified: packages/ai-parrot/tests/human/test_tier_callbacks.py:63
from parrot.human.models import PromptState

# Append tests beside the verified anchor; retain the existing regression suite.
@pytest.mark.asyncio
async def test_tier_advance_updates_only_source_tier() -> None:
    """after an advance, only deliveries of the tier left receive ESCALATED."""
    # FILL IN: arrange existing helpers, exercise the behavior, assert the stated outcome.
```

**Why**: Terminal claims are authoritative. Detaching cosmetic work only after a successful commit preserves waiter latency and ensures losing races cannot initiate terminal updates. Reuse the fixtures and helpers listed in the contract; assert outcomes rather than copying the implementation.

### FILL IN checklist

- [ ] `packages/ai-parrot/src/parrot/human/manager.py` — finish the bounded edits/scenarios in the block and Scope; satisfy the criteria below.
- [ ] `packages/ai-parrot/tests/test_human_manager.py` — finish the bounded edits/scenarios in the block and Scope; satisfy the criteria below.
- [ ] `packages/ai-parrot/tests/human/test_tier_callbacks.py` — finish the bounded edits/scenarios in the block and Scope; satisfy the criteria below.

---

## Acceptance Criteria

- [ ] All ignored branches return None; both escalation branches return ESCALATED; committed partial votes return RECORDED.
- [ ] Terminal winners return the result's prompt state after existing waiter/rehydration/event work.
- [ ] Only successful commit_terminal schedules updates for every delivery, including earlier tiers and all interaction types.
- [ ] Normal and off-hours successful tier advances schedule only source-tier ESCALATED updates.
- [ ] Missing channels, unreadable journals and individual update errors (including non-awaitable mocks) are isolated and logged.
- [ ] Cancellation, timeout, exhaustion, boolean/non-boolean completion and lost terminal claims are covered; slow updates do not delay waiting agents.
- [ ] All task validation commands pass; ruff check passes on changed Python files; no unfinished placeholders remain.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/test_human_manager.py -q`
- `pytest packages/ai-parrot/tests/human/test_tier_callbacks.py -q`

---

## Test Specification

Use the per-file test blueprints and scope cases above. Keep existing regressions, add negative/failure cases for the new contract, and use deterministic async doubles without external services. The feature-wide Validation Contract is cached once in the task index, not duplicated in each task.

---

## Agent Instructions

1. Use `$sdd-start TASK-6253` to provision the feature worktree; never implement on dev.
2. Read the spec and confirm dependencies are done in `sdd/tasks/index/hitl-update-adaptive-cards.json`.
3. Verify the Codebase Contract, implement only declared files, and run task validation.
4. Commit scoped implementation and use `parrot sdd task finalize` with real TaskCompletionEvidence and the implementation HEAD. It owns the Completion Note and active-to-completed move; do not move task files or fabricate completion evidence.

## Completion Note


- Task: TASK-6253
- Feature: hitl-update-adaptive-cards
- Implementation SHA: ca196f57146f5ed66d889e41dd14a3cac346016b
- Closed at (UTC): 2026-12-08T19:42:58+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| model_feedback | coder-feedback:2ace74ca908018c8153c16fe (kimi-k3: 7 delivered tests failing; replacement delivery 109 passed) |
| seat_summary | Seat: gpt-5.6-sol (after kimi-k3 x2) · Backend: codex · Model: gpt-5.6-sol · Attempts: 3 · Duration: 1025.8s · Tokens: kimi-k3 6719399/18317, codex n/a |
