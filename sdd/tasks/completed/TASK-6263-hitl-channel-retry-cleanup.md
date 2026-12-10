# TASK-6263: Retryable audit failure feedback and delivery-state cleanup

**Feature**: FEAT-995 — HITL manager and channel fixes
**Spec**: `sdd/specs/human-manager-fixes.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6261
**Assigned-to**: unassigned
**Discovered-from**: `issue:97eef7bde99f`
**Claim actor**: `agent:sdd-fix:77dee2bc`

## Context
Implements specification module M4. The user accepted omission of decision metadata on
non-decision cards and omission of individual attribution for collective outcomes.
Issue 97eef7bde99f spans TASK-6262, TASK-6263 and TASK-6264; completing this task alone does not resolve that issue. All five audit subitems require evidence at feature closeout.

## Scope
**Ladder**: R7 · reuses `packages/ai-parrot-integrations/src/parrot/human/channels/teams.py:404` · est. 65 non-test LOC.

Catch HitlAuditUnavailable at Teams/Telegram response entry points, issue explicit retry feedback, and preserve the exception/retry contract: do not send success acknowledgements, mutate cards, consume tokens or clear pending state before durable receipt succeeds. Teams text is configurable as reply_retry='Response not recorded. Please try again.'. Telegram uses the channel's existing messaging path; retry notification failures cannot mask the original journal failure. Preserve response_id and delivery_id on retry. Prune Telegram _delivery_ids on terminal update, cancellation and close without deleting durable provenance; add an optional update_interaction override matching HumanChannel's existing signature for terminal cleanup only, returning False because Telegram card replacement is unchanged. For a superseded delivery, never prune a newer delivery mapping. Teams has no _delivery_ids mapping; do not invent one.

**NOT in scope**: other ledger issues, new dependencies, installed package edits, changes to consensus
rules, or changing the manager's configured default result. Other agents may change neighboring
code: preserve their work and adapt to the current source, never revert it.

## Files to Create / Modify
| File | Action | Description |
| --- | --- | --- |
| `packages/ai-parrot-integrations/src/parrot/human/channels/teams.py` | MODIFY | Around _response_callback in on_turn, catch HitlAuditUnavailable, attempt send_activity(renderer.text('reply_retry')), log feedback failures and re-raise the original exception |
| `packages/ai-parrot-integrations/src/parrot/integrations/msteams/hitl_cards.py` | MODIFY | Add DEFAULT_TEXTS['reply_retry']='Response not recorded |
| `packages/ai-parrot-integrations/src/parrot/human/channels/telegram.py` | MODIFY | Handle HitlAuditUnavailable around _response_callback in _receive_response and send best-effort retry feedback using authenticated response metadata/recipient, then re-raise |
| `packages/ai-parrot/tests/human/test_hitl_audit_channels.py` | MODIFY | Update test_retry_does_not_consume_token and Teams audit-failure tests to assert explicit failure feedback but no successful acknowledgement; keep pytest.raises(HitlAuditUnavailable) |

## Codebase Contract (Anti-Hallucination)
### Verified Imports
```python
from datetime import datetime
from typing import Optional
from parrot.human.journal import HitlAuditUnavailable
from parrot.human.models import HumanResponse, PromptState
```
Imports are verified in the spec §6 and the original source/test imports. Any additional import must
be verified before use. Source roots are packages/ai-parrot/src and packages/ai-parrot-integrations/src.
For the stdlib lock map, asyncio.Lock supports weak references (verified in the authoring environment).

### Existing Signatures to Use
```python
# verified: packages/ai-parrot-integrations/src/parrot/human/channels/telegram.py:1022; update hook declared by HumanChannel
async def _receive_response(self, response: HumanResponse) -> bool:
    """Report retryable audit failure without consuming input or masking the failure."""
# New override of the existing optional HumanChannel contract:
async def update_interaction(self, interaction_id: str, recipient: str, *, delivery_id: Optional[str], state: PromptState, respondent: Optional[str] = None, decided_at: Optional[datetime] = None) -> bool:
    """Prune matching terminal in-memory deliveries; return False without card edits."""
```
- `sym:packages/ai-parrot-integrations/src/parrot/human/channels/teams.py#TeamsHumanChannel`
- `sym:packages/ai-parrot-integrations/src/parrot/integrations/msteams/hitl_cards.py#TeamsCardRenderer`
- `sym:packages/ai-parrot-integrations/src/parrot/human/channels/telegram.py#TelegramHumanChannel`
- Verified attachment: `packages/ai-parrot-integrations/src/parrot/human/channels/teams.py:404`, exact anchor `async def _update_clicked_card(` (one occurrence).
- Verified attachment: `packages/ai-parrot-integrations/src/parrot/integrations/msteams/hitl_cards.py:201`, exact anchor `def render_resolved(` (one occurrence).
- Verified attachment: `packages/ai-parrot-integrations/src/parrot/human/channels/telegram.py:1022`, exact anchor `async def _receive_response(self, response: HumanResponse) -> bool:` (one occurrence).
- Verified attachment: `packages/ai-parrot/tests/human/test_hitl_audit_channels.py:124`, exact anchor `class TestTeamsProvenance:` (one occurrence).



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
      "path": "packages/ai-parrot-integrations/src/parrot/human/channels/teams.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-integrations/src/parrot/integrations/msteams/hitl_cards.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-integrations/src/parrot/human/channels/telegram.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/human/test_hitl_audit_channels.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-integrations/src/parrot/human/channels/teams.py#TeamsHumanChannel",
    "sym:packages/ai-parrot-integrations/src/parrot/integrations/msteams/hitl_cards.py#TeamsCardRenderer",
    "sym:packages/ai-parrot-integrations/src/parrot/human/channels/telegram.py#TelegramHumanChannel"
  ]
}
```

## Implementation Notes
Depends on TASK-6261 because both modify teams.py and hitl_cards.py. Owns Telegram and test_hitl_audit_channels.py; no external shared resource mutations.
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

### `packages/ai-parrot-integrations/src/parrot/human/channels/teams.py` (MODIFY)
```python
# Anchor: async def _update_clicked_card(
# verified: packages/ai-parrot-integrations/src/parrot/human/channels/teams.py:404; occurrences: 1
# Modify the existing owner around this attachment; preserve current imports/signatures.
# Around _response_callback in on_turn, catch HitlAuditUnavailable, attempt send_activity(renderer.text('reply_retry')), log feedback failures and re-raise the original exception.
# FILL IN guarded feedback only; do not acknowledge success or replace the clicked card on this path.
```
**Why**: Keep the change within the existing component and preserve its established error and resource ownership contracts.

### `packages/ai-parrot-integrations/src/parrot/integrations/msteams/hitl_cards.py` (MODIFY)
```python
# Anchor: def render_resolved(
# verified: packages/ai-parrot-integrations/src/parrot/integrations/msteams/hitl_cards.py:201; occurrences: 1
# Modify the existing owner around this attachment; preserve current imports/signatures.
# Add DEFAULT_TEXTS['reply_retry']='Response not recorded.
# Please try again.'.
# Use the existing override filter; no new renderer API.
# FILL IN the per-instance override regression in channels_test.
```
**Why**: Keep the change within the existing component and preserve its established error and resource ownership contracts.

### `packages/ai-parrot-integrations/src/parrot/human/channels/telegram.py` (MODIFY)
```python
# Anchor: async def _receive_response(self, response: HumanResponse) -> bool:
# verified: packages/ai-parrot-integrations/src/parrot/human/channels/telegram.py:1022; occurrences: 1
# Modify the existing owner around this attachment; preserve current imports/signatures.
# Handle HitlAuditUnavailable around _response_callback in _receive_response and send best-effort retry feedback using authenticated response metadata/recipient, then re-raise.
# Add async update_interaction(self, interaction_id: str, recipient: str, *, delivery_id: Optional[str], state: PromptState, respondent: Optional[str]=None, decided_at: Optional[datetime]=None)->bool matching the base hook; prune only matching terminal delivery entries and return False.
# Also prune cancellation/close paths, preserving a newer mapping on old in-flight responses.
# FILL IN branch tests bounded by AC1–AC3.
```
**Why**: Keep the change within the existing component and preserve its established error and resource ownership contracts.

### `packages/ai-parrot/tests/human/test_hitl_audit_channels.py` (MODIFY)
```python
# Anchor: class TestTeamsProvenance:
# verified: packages/ai-parrot/tests/human/test_hitl_audit_channels.py:124; occurrences: 1
# Modify the existing owner around this attachment; preserve current imports/signatures.
# Update test_retry_does_not_consume_token and Teams audit-failure tests to assert explicit failure feedback but no successful acknowledgement; keep pytest.raises(HitlAuditUnavailable).
# Exercise callback, multi-choice, text, poll and voice pathways through shared receipt handling.
# FILL IN cleanup and retry identity regressions.
```
**Why**: Prove the observable acceptance behavior using existing fixtures; avoid implementation-mirroring assertions.

### Mechanical scaffold — `packages/ai-parrot-integrations/src/parrot/human/channels/teams.py`
```python
from parrot.human.journal import HitlAuditUnavailable
# Around the existing callback, preserving the original exception:
try:
    verdict = await self._response_callback(human_response)
except HitlAuditUnavailable:
    try:
        await turn_context.send_activity(self._renderer.text("reply_retry"))
    except Exception:
        self.logger.exception("Failed to send retry feedback for %s", interaction_id)
    raise
```
These are insertion/replacement fragments at the verified sites above, not whole-file replacements.

### Mechanical scaffold — `packages/ai-parrot-integrations/src/parrot/integrations/msteams/hitl_cards.py`
```python
# Add to DEFAULT_TEXTS:
"reply_retry": "Response not recorded. Please try again.",
```
These are insertion/replacement fragments at the verified sites above, not whole-file replacements.

### Mechanical scaffold — `packages/ai-parrot-integrations/src/parrot/human/channels/telegram.py`
```python
from parrot.human.journal import HitlAuditUnavailable
from parrot.human.models import PromptState
# New existing-interface override:
async def update_interaction(
    self, interaction_id: str, recipient: str, *,
    delivery_id: Optional[str], state: PromptState,
    respondent: Optional[str] = None, decided_at: Optional[datetime] = None,
) -> bool:
    """Prune matching terminal delivery memory without replacing Telegram cards."""
    # FILL IN terminal/matching-attempt cleanup per AC3.
    return False
# FILL IN best-effort retry feedback in _receive_response before re-raising (AC1/AC2).
```
These are insertion/replacement fragments at the verified sites above, not whole-file replacements.

### FILL IN checklist
- [ ] AC1: Teams and every Telegram response path provide retry feedback for HitlAuditUnavailable while propagating the journal failure and preserving tokens/cards/pending state.
- [ ] AC2: A successful retry uses the same durable submission identity and only then acknowledges and consumes input state.
- [ ] AC3: Telegram terminal cleanup, cancellation and close remove applicable in-memory delivery entries; stale attempts cannot remove newer ones; escalation/recorded states retain entries.

## Acceptance Criteria
- [ ] AC1: Teams and every Telegram response path provide retry feedback for HitlAuditUnavailable while propagating the journal failure and preserving tokens/cards/pending state.
- [ ] AC2: A successful retry uses the same durable submission identity and only then acknowledges and consumes input state.
- [ ] AC3: Telegram terminal cleanup, cancellation and close remove applicable in-memory delivery entries; stale attempts cannot remove newer ones; escalation/recorded states retain entries.
- [ ] No changes outside the files listed above; required tests and configured lint checks pass.

## Validation Commands
- `pytest packages/ai-parrot/tests/human/test_hitl_audit_channels.py -q`

## Test Specification
- Regression 1: Teams and every Telegram response path provide retry feedback for HitlAuditUnavailable while propagating the journal failure and preserving tokens/cards/pending state.
- Regression 2: A successful retry uses the same durable submission identity and only then acknowledges and consumes input state.
- Regression 3: Telegram terminal cleanup, cancellation and close remove applicable in-memory delivery entries; stale attempts cannot remove newer ones; escalation/recorded states retain entries.
Use existing tests/fixtures; use asyncio.Event barriers for races and mocks for external transport. Report unavailable service tests separately; an unavailable service is not passing evidence.

## Agent Instructions
Work in FEAT-995's isolated worktree. Activate the shared main-checkout .venv, set
PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-integrations/src, and never uv sync/install.
You are not alone in the codebase: preserve other agents' changes, verify drift and stay in scope.
Stage explicit task-owned paths. Use parrot sdd task finalize with actual completion evidence.
Run the mandatory independent adversarial code review before handoff; do not close ledger issues here.

## Completion Note

- Task: TASK-6263
- Feature: human-manager-fixes
- Implementation SHA: 06a9c0dab35c8dd5b3cbfb0b5fb3ecc86db40665
- Closed at (UTC): 2026-12-09T02:50:30+00:00
- Fix commits: 06a9c0dab35c8dd5b3cbfb0b5fb3ecc86db40665

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 · Duration: 363s · Tokens: 3329462/10608. Review feedback: coder-feedback:1163b00e27327c904a69abe8 |
