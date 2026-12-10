# TASK-6260: Canonical terminal prompt context and ordered manager updates

**Feature**: FEAT-995 — HITL manager and channel fixes
**Spec**: `sdd/specs/human-manager-fixes.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:3af0209322eb`
**Discovered-from**: `issue:56cfff70ca28`
**Discovered-from**: `issue:0aba9bf0d977`
**Claim actor**: `agent:sdd-fix:77dee2bc`

## Context
Implements specification module M1. The user accepted omission of decision metadata on
non-decision cards and omission of individual attribution for collective outcomes.


## Scope
**Ladder**: R7 · reuses `packages/ai-parrot/src/parrot/human/manager.py:412` · est. 65 non-test LOC.

Make timeout presentation EXPIRED before mapping COMPLETED defaults; preserve result status and consolidated_value. Before commit_terminal, populate result.action_metadata['_prompt'] with state, respondent and decided_at (ISO UTC or null), preserving all other action metadata. Use FIRST_RESPONSE only for individual attribution; collective modes have respondent=null. Use the first accepted response's name/id and timestamp for FIRST_RESPONSE; collective decision time is the terminal event's occurred_at. Non-decision states have null attribution/time. Schedule the immutable snapshot only after winning the terminal claim. Serialize _update_prompts per interaction with weakly held asyncio locks; hold the local lock through all channel awaits and skip obsolete nonterminal passes when a terminal result already exists. Keep result delivery detached and best-effort.

**NOT in scope**: other ledger issues, new dependencies, installed package edits, changes to consensus
rules, or changing the manager's configured default result. Other agents may change neighboring
code: preserve their work and adapt to the current source, never revert it.

## Files to Create / Modify
| File | Action | Description |
| --- | --- | --- |
| `packages/ai-parrot/src/parrot/human/manager.py` | MODIFY | Preserve _persist_result(self, result: InteractionResult, *, interaction: HumanInteraction, events: list[HitlLifecycleEvent]) -> bool and _update_prompts(...)->None |
| `packages/ai-parrot/tests/test_human_manager.py` | MODIFY | Extend existing state mapping and detached-update tests using AsyncMock and asyncio.Event barriers |

## Codebase Contract (Anti-Hallucination)
### Verified Imports
```python
import asyncio
from weakref import WeakValueDictionary
from datetime import datetime, timezone
from parrot.human.models import ConsensusMode, HumanInteraction, InteractionResult, InteractionStatus, InteractionType, PromptState
from parrot.human.manager import HumanInteractionManager
from parrot.human.events import HitlLifecycleEvent
```
Imports are verified in the spec §6 and the original source/test imports. Any additional import must
be verified before use. Source roots are packages/ai-parrot/src and packages/ai-parrot-integrations/src.
For the stdlib lock map, asyncio.Lock supports weak references (verified in the authoring environment).

### Existing Signatures to Use
```python
# verified: packages/ai-parrot/src/parrot/human/manager.py:412, :448, :461
async def _persist_result(self, result: InteractionResult, *, interaction: HumanInteraction, events: list[HitlLifecycleEvent]) -> bool:
    """Commit canonical prompt metadata atomically; schedule effects only for the winner."""
@staticmethod
def _prompt_state_for(interaction: HumanInteraction, result: InteractionResult) -> PromptState:
    """Show expiry for timed-out defaults without altering the returned business result."""
async def _update_prompts(self, interaction_id: str, state: PromptState, *, tier_level: Optional[int] = None, respondent: Optional[str] = None, decided_at: Optional[datetime] = None) -> None:
    """Serialize best-effort delivery updates; stale nonterminal passes cannot win."""
```
- `sym:packages/ai-parrot/src/parrot/human/manager.py#HumanInteractionManager`
- Verified attachment: `packages/ai-parrot/src/parrot/human/manager.py:412`, exact anchor `async def _persist_result(` (one occurrence).
- Verified attachment: `packages/ai-parrot/tests/test_human_manager.py:1741`, exact anchor `def test_cancel_and_timeout_states() -> None:` (one occurrence).



### Does NOT Exist
No new public prompt-context model or shared card lock service exists. _prompt_locks,
_card_update_locks and _HitlAuditRedisBackend were absent at planning HEAD; tasks introduce only the
private pieces explicitly assigned above. Teams has no _delivery_ids map. Do not add a package,
public abstraction or dependency to fill an assumed gap.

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
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/human/manager.py#HumanInteractionManager"
  ]
}
```

## Implementation Notes
Independent owner of manager.py and test_human_manager.py; no shared external resources.
Preserve async behavior, authentication and durability-before-success. Do not block the event loop.
Use self.logger in production code and Google-style docstrings/type hints. Canonical display metadata
is additive and must not overwrite unrelated action_metadata. Follow the spec's compatibility behavior
for legacy results. No Delegation Contract is supplied; this task takes the normal worker path.

## Implementation Blueprint
### Steps (in order)
1. Reverify each signature and anchor in the current worktree — dependencies may have moved lines.
2. Apply only the declared per-file changes below — preserve existing public behavior outside the issue scope.
3. Add deterministic regressions that exercise the failure or race — tests must fail on the original behavior.
4. Run this task's validation commands, then changed-file black/ruff checks — record results under artifacts/logs/.
5. Finalize using real TaskCompletionEvidence and the implementation HEAD — no manual task-file move.

### `packages/ai-parrot/src/parrot/human/manager.py` (MODIFY)
```python
# Anchor: async def _persist_result(
# verified: packages/ai-parrot/src/parrot/human/manager.py:412; occurrences: 1
# Modify the existing owner around this attachment; preserve current imports/signatures.
# Preserve _persist_result(self, result: InteractionResult, *, interaction: HumanInteraction, events: list[HitlLifecycleEvent]) -> bool and _update_prompts(...)->None.
# Add a private _prompt_locks: WeakValueDictionary[str, asyncio.Lock] initialized in __init__.
# Construct the serializable snapshot before journal.commit_terminal, using events[-1].occurred_at for the terminal time.
# Keep all other result fields untouched.
# Wrap the existing update loop in a per-interaction lock and recheck terminal state under the lock.
# FILL IN snapshot branching and deterministic ordering bounded by AC1–AC4.
```
**Why**: Keep the change within the existing component and preserve its established error and resource ownership contracts.

### `packages/ai-parrot/tests/test_human_manager.py` (MODIFY)
```python
# Anchor: def test_cancel_and_timeout_states() -> None:
# verified: packages/ai-parrot/tests/test_human_manager.py:1741; occurrences: 1
# Modify the existing owner around this attachment; preserve current imports/signatures.
# Extend existing state mapping and detached-update tests using AsyncMock and asyncio.Event barriers.
# Parameterize default values and every ConsensusMode.
# FILL IN assertions for canonical metadata, commit winner/loser, opposite final voter and delayed nonterminal transport; never use timing-only sleeps for the ordering test.
```
**Why**: Prove the observable acceptance behavior using existing fixtures; avoid implementation-mirroring assertions.

### Mechanical scaffold — `packages/ai-parrot/src/parrot/human/manager.py`
```python
from weakref import WeakValueDictionary
# Insert into __init__:
self._prompt_locks: WeakValueDictionary[str, asyncio.Lock] = WeakValueDictionary()
# Insert first in _prompt_state_for, retaining its existing signature:
if result.timed_out:
    return PromptState.EXPIRED
# In _persist_result: FILL IN canonical _prompt branches per AC2/AC3.
# In _update_prompts: hold a strong local lock reference throughout the existing loop.
```
These are insertion/replacement fragments at the verified sites above, not whole-file replacements.

### FILL IN checklist
- [ ] AC1: TimeoutAction.DEFAULT with true/false/arbitrary defaults displays EXPIRED while the agent still gets the original COMPLETED default result.
- [ ] AC2: FIRST_RESPONSE retains the accepted person's name/id; ALL_REQUIRED, MAJORITY and QUORUM omit individual attribution, including a QUORUM whose last voter opposes the winning value.
- [ ] AC3: The committed _prompt snapshot is identical to manager channel-update arguments, preserves other action_metadata, and is absent from losing effects.
- [ ] AC4: A controlled delayed ESCALATED pass cannot finish after a terminal pass; different interactions remain independent; channel errors cannot fail the result; lock entries do not grow after idle completion.

## Acceptance Criteria
- [ ] AC1: TimeoutAction.DEFAULT with true/false/arbitrary defaults displays EXPIRED while the agent still gets the original COMPLETED default result.
- [ ] AC2: FIRST_RESPONSE retains the accepted person's name/id; ALL_REQUIRED, MAJORITY and QUORUM omit individual attribution, including a QUORUM whose last voter opposes the winning value.
- [ ] AC3: The committed _prompt snapshot is identical to manager channel-update arguments, preserves other action_metadata, and is absent from losing effects.
- [ ] AC4: A controlled delayed ESCALATED pass cannot finish after a terminal pass; different interactions remain independent; channel errors cannot fail the result; lock entries do not grow after idle completion.
- [ ] No changes outside the files listed above; required tests and configured lint checks pass.

## Validation Commands
- `pytest packages/ai-parrot/tests/test_human_manager.py -q`

## Test Specification
- Regression 1: TimeoutAction.DEFAULT with true/false/arbitrary defaults displays EXPIRED while the agent still gets the original COMPLETED default result.
- Regression 2: FIRST_RESPONSE retains the accepted person's name/id; ALL_REQUIRED, MAJORITY and QUORUM omit individual attribution, including a QUORUM whose last voter opposes the winning value.
- Regression 3: The committed _prompt snapshot is identical to manager channel-update arguments, preserves other action_metadata, and is absent from losing effects.
- Regression 4: A controlled delayed ESCALATED pass cannot finish after a terminal pass; different interactions remain independent; channel errors cannot fail the result; lock entries do not grow after idle completion.
Use existing tests/fixtures; use asyncio.Event barriers for races and mocks for external transport. Report unavailable service tests separately; an unavailable service is not passing evidence.

## Agent Instructions
Work in FEAT-995's isolated worktree. Activate the shared main-checkout .venv, set
PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-integrations/src, and never uv sync/install.
You are not alone in the codebase: preserve other agents' changes, verify drift and stay in scope.
Stage explicit task-owned paths. Use parrot sdd task finalize with actual completion evidence.
Run the mandatory independent adversarial code review before handoff; do not close ledger issues here.

## Completion Note

- Task: TASK-6260
- Feature: human-manager-fixes
- Implementation SHA: 85680bf6c2d441556cd596a034a40b857768c926
- Closed at (UTC): 2026-12-09T02:26:10+00:00
- Fix commits: 85680bf6c2d441556cd596a034a40b857768c926

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 · Duration: 410s · Tokens: 2961374/14337. Review feedback: coder-feedback:ce7c5ef75541f84539276aab, coder-feedback:73ab00f7b72dad5f9f4d4288 |
