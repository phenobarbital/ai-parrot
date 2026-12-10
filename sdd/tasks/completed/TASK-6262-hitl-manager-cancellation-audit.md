# TASK-6262: Durable caller cancellation and legacy escalation correlation

**Feature**: FEAT-995 — HITL manager and channel fixes
**Spec**: `sdd/specs/human-manager-fixes.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6260
**Assigned-to**: unassigned
**Discovered-from**: `issue:97eef7bde99f`
**Claim actor**: `agent:sdd-fix:77dee2bc`

## Context
Implements specification module M3. The user accepted omission of decision metadata on
non-decision cards and omission of individual attribution for collective outcomes.
Issue 97eef7bde99f spans TASK-6262, TASK-6263 and TASK-6264; completing this task alone does not resolve that issue. All five audit subitems require evidence at feature closeout.

## Scope
**Ladder**: R7 · reuses `packages/ai-parrot/src/parrot/human/manager.py:412` · est. 35 non-test LOC.

Journal caller cancellation through the existing terminal transition/cancel_pending path instead of returning an unpersisted CANCELLED value. Cover cancellation during dispatch and while waiting. Shield the local future from caller cancellation as needed so cancel_pending resolves the existing waiter without accidental rehydration; preserve the API's returned CANCELLED result on a winning cancellation and return the canonical winner on a race. Do not mask journal failure. Copy the parent's correlation_id, source_message_id, source_message_received_at and session_id into the legacy non-policy escalation child; keep its new interaction_id and fresh delivery provenance.

**NOT in scope**: other ledger issues, new dependencies, installed package edits, changes to consensus
rules, or changing the manager's configured default result. Other agents may change neighboring
code: preserve their work and adapt to the current source, never revert it.

## Files to Create / Modify
| File | Action | Description |
| --- | --- | --- |
| `packages/ai-parrot/src/parrot/human/manager.py` | MODIFY | Preserve request_human_input(self, interaction: HumanInteraction, channel: str='telegram')->InteractionResult and _escalate(self, interaction: HumanInteraction, channel: str)->None |
| `packages/ai-parrot/tests/human/test_hitl_audit_review_fixes.py` | MODIFY | Use hitl_manager and its in-memory recording journal; inspect durable event evidence through _recorded_events |

## Codebase Contract (Anti-Hallucination)
### Verified Imports
```python
import asyncio
from parrot.human.models import HumanInteraction, InteractionResult, InteractionStatus
from parrot.human.journal import HitlAuditUnavailable, HitlTransitionConflict
```
Imports are verified in the spec §6 and the original source/test imports. Any additional import must
be verified before use. Source roots are packages/ai-parrot/src and packages/ai-parrot-integrations/src.
For the stdlib lock map, asyncio.Lock supports weak references (verified in the authoring environment).

### Existing Signatures to Use
```python
# verified: packages/ai-parrot/src/parrot/human/manager.py:1354, :2056, :3097
async def request_human_input(self, interaction: HumanInteraction, channel: str = "telegram") -> InteractionResult:
    """Commit caller cancellation before reporting it; propagate journal failure."""
async def _escalate(self, interaction: HumanInteraction, channel: str) -> None:
    """Give legacy escalation children their parent's ingress correlation."""
```
- `sym:packages/ai-parrot/src/parrot/human/manager.py#HumanInteractionManager`
- Verified attachment: `packages/ai-parrot/src/parrot/human/manager.py:412`, exact anchor `async def _persist_result(` (one occurrence).
- Verified attachment: `packages/ai-parrot/tests/human/test_hitl_audit_review_fixes.py:61`, exact anchor `async def test_timeout_after_partial_vote_resolves_waiter(hitl_manager) -> None:` (one occurrence).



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
      "path": "packages/ai-parrot/tests/human/test_hitl_audit_review_fixes.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/human/manager.py#HumanInteractionManager"
  ]
}
```

## Implementation Notes
Depends on TASK-6260 because both modify manager.py. Owns test_hitl_audit_review_fixes.py; independent of the Teams renderer.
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
# Preserve request_human_input(self, interaction: HumanInteraction, channel: str='telegram')->InteractionResult and _escalate(self, interaction: HumanInteraction, channel: str)->None.
# Reuse cancel_pending(interaction_id, reason='caller_cancelled') and get_result; encompass dispatch/wait cancellation, preserve cleanup in finally, and avoid rehydrating a cancelled local request.
# Add parent correlation/ingress keyword fields to the child HumanInteraction constructor.
# FILL IN cancellation-race and failure branches bounded by AC1–AC3.
```
**Why**: Keep the change within the existing component and preserve its established error and resource ownership contracts.

### `packages/ai-parrot/tests/human/test_hitl_audit_review_fixes.py` (MODIFY)
```python
# Anchor: async def test_timeout_after_partial_vote_resolves_waiter(hitl_manager) -> None:
# verified: packages/ai-parrot/tests/human/test_hitl_audit_review_fixes.py:61; occurrences: 1
# Modify the existing owner around this attachment; preserve current imports/signatures.
# Use hitl_manager and its in-memory recording journal; inspect durable event evidence through _recorded_events.
# FILL IN cancellation during dispatch/wait, journal failure, concurrent winner and escalation-child capture tests.
```
**Why**: Prove the observable acceptance behavior using existing fixtures; avoid implementation-mirroring assertions.

### Mechanical scaffold — `packages/ai-parrot/src/parrot/human/manager.py`
```python
# In _escalate's existing HumanInteraction constructor, add:
correlation_id=interaction.correlation_id,
source_message_id=interaction.source_message_id,
source_message_received_at=interaction.source_message_received_at,
session_id=interaction.session_id,
# In request_human_input's wait path:
result: InteractionResult = await asyncio.shield(future)
# FILL IN shared dispatch/wait cancellation boundary and canonical result retrieval per AC1/AC2.
```
These are insertion/replacement fragments at the verified sites above, not whole-file replacements.

### FILL IN checklist
- [ ] AC1: Cancelling the blocking request produces exactly one durable terminal cancellation before reporting CANCELLED and leaves no pending timeout/waiter.
- [ ] AC2: A concurrent decision wins consistently; audit failure propagates rather than reporting unaudited success; dispatch cancellation is covered.
- [ ] AC3: A legacy escalation child shares the parent's correlation and ingress fields but has a distinct interaction_id and no reused delivery_id.

## Acceptance Criteria
- [ ] AC1: Cancelling the blocking request produces exactly one durable terminal cancellation before reporting CANCELLED and leaves no pending timeout/waiter.
- [ ] AC2: A concurrent decision wins consistently; audit failure propagates rather than reporting unaudited success; dispatch cancellation is covered.
- [ ] AC3: A legacy escalation child shares the parent's correlation and ingress fields but has a distinct interaction_id and no reused delivery_id.
- [ ] No changes outside the files listed above; required tests and configured lint checks pass.

## Validation Commands
- `pytest packages/ai-parrot/tests/human/test_hitl_audit_review_fixes.py -q`

## Test Specification
- Regression 1: Cancelling the blocking request produces exactly one durable terminal cancellation before reporting CANCELLED and leaves no pending timeout/waiter.
- Regression 2: A concurrent decision wins consistently; audit failure propagates rather than reporting unaudited success; dispatch cancellation is covered.
- Regression 3: A legacy escalation child shares the parent's correlation and ingress fields but has a distinct interaction_id and no reused delivery_id.
Use existing tests/fixtures; use asyncio.Event barriers for races and mocks for external transport. Report unavailable service tests separately; an unavailable service is not passing evidence.

## Agent Instructions
Work in FEAT-995's isolated worktree. Activate the shared main-checkout .venv, set
PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-integrations/src, and never uv sync/install.
You are not alone in the codebase: preserve other agents' changes, verify drift and stay in scope.
Stage explicit task-owned paths. Use parrot sdd task finalize with actual completion evidence.
Run the mandatory independent adversarial code review before handoff; do not close ledger issues here.

## Completion Note

- Task: TASK-6262
- Feature: human-manager-fixes
- Implementation SHA: 5de573a15ee1803eee9ce331d0cbc29dafdf8a30
- Closed at (UTC): 2026-12-09T02:41:27+00:00
- Fix commits: 5de573a15ee1803eee9ce331d0cbc29dafdf8a30

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 350s · Tokens: n/a. Review feedback: coder-feedback:58e3123b57b03da2663aa36e |
