# TASK-6261: Consistent Teams card metadata, ordering and withdrawal text

**Feature**: FEAT-995 — HITL manager and channel fixes
**Spec**: `sdd/specs/human-manager-fixes.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6260
**Assigned-to**: unassigned
**Discovered-from**: `issue:532cc007f0b5`
**Discovered-from**: `issue:56cfff70ca28`
**Discovered-from**: `issue:0aba9bf0d977`
**Discovered-from**: `issue:401b9eb21d8f`
**Claim actor**: `agent:sdd-fix:77dee2bc`

## Context
Implements specification module M2. The user accepted omission of decision metadata on
non-decision cards and omission of individual attribution for collective outcomes.


## Scope
**Ladder**: R7 · reuses `packages/ai-parrot-integrations/src/parrot/human/channels/teams.py:404` · est. 100 non-test LOC.

Show decided_by/decided_at only for APPROVED, REJECTED and COMPLETED. For a terminal clicked card, read and validate the persisted InteractionResult and its _prompt snapshot from TASK-6260; use this server-owned attribution instead of the clicker's identity. An old result without the snapshot or an unavailable result must not invent a decider: omit individual attribution; preserve the supplied terminal verdict and timestamp only when trustworthy. Use one weakly held asyncio lock per interaction across proactive, clicked and cancellation writes, rechecking nonterminal obsolescence inside that lock. Never let a nonterminal write overwrite a terminal card. Add DEFAULT_TEXTS['reason_withdrawn']='withdrawn'; resolve it through renderer.text, and catch rendering failures in cancel_interaction, returning False without deleting the sent record. Preserve authenticated identity and best-effort transport semantics.

**NOT in scope**: other ledger issues, new dependencies, installed package edits, changes to consensus
rules, or changing the manager's configured default result. Other agents may change neighboring
code: preserve their work and adapt to the current source, never revert it.

## Files to Create / Modify
| File | Action | Description |
| --- | --- | --- |
| `packages/ai-parrot-integrations/src/parrot/human/channels/teams.py` | MODIFY | Preserve public on_turn, update_interaction and cancel_interaction signatures |
| `packages/ai-parrot-integrations/src/parrot/integrations/msteams/hitl_cards.py` | MODIFY | At render_resolved, gate both metadata blocks by state in {PromptState.APPROVED, PromptState.REJECTED, PromptState.COMPLETED} |
| `packages/ai-parrot-integrations/tests/test_hitl_cards.py` | MODIFY | Extend existing renderer tests across all seven states with supplied metadata; use _body_text_blocks |
| `packages/ai-parrot-integrations/tests/test_teams_channel.py` | MODIFY | Use _make_channel/_make_turn_context/_seed_sent_record |
| `packages/ai-parrot-integrations/tests/test_teams_hitl_integration.py` | MODIFY | Extend existing mocked manager/Teams wiring |

## Codebase Contract (Anti-Hallucination)
### Verified Imports
```python
import asyncio
from weakref import WeakValueDictionary
from datetime import datetime, timezone
from parrot.human.models import InteractionResult, PromptState
from parrot.integrations.msteams.hitl_cards import TeamsCardRenderer
```
Imports are verified in the spec §6 and the original source/test imports. Any additional import must
be verified before use. Source roots are packages/ai-parrot/src and packages/ai-parrot-integrations/src.
For the stdlib lock map, asyncio.Lock supports weak references (verified in the authoring environment).

### Existing Signatures to Use
```python
# verified: packages/ai-parrot-integrations/src/parrot/integrations/msteams/hitl_cards.py:201; packages/ai-parrot-integrations/src/parrot/human/channels/teams.py:404, :697, :738
def render_resolved(self, interaction_id: str, state: PromptState, *, question: Optional[str] = None, respondent: Optional[str] = None, decided_at: Optional[datetime] = None) -> Dict[str, Any]:
    """Render metadata only for actual decision states, always without actions."""
async def cancel_interaction(self, interaction_id: str, recipient: str) -> bool:
    """Use configurable withdrawal text; retain retryable records on render failure."""
async def update_interaction(self, interaction_id: str, recipient: str, *, delivery_id: Optional[str], state: PromptState, respondent: Optional[str] = None, decided_at: Optional[datetime] = None) -> bool:
    """Serialize proactive and clicked writes with server-owned terminal context."""
```
- `sym:packages/ai-parrot-integrations/src/parrot/human/channels/teams.py#TeamsHumanChannel`
- `sym:packages/ai-parrot-integrations/src/parrot/integrations/msteams/hitl_cards.py#TeamsCardRenderer`
- Verified attachment: `packages/ai-parrot-integrations/src/parrot/human/channels/teams.py:404`, exact anchor `async def _update_clicked_card(` (one occurrence).
- Verified attachment: `packages/ai-parrot-integrations/src/parrot/integrations/msteams/hitl_cards.py:201`, exact anchor `def render_resolved(` (one occurrence).
- Verified attachment: `packages/ai-parrot-integrations/tests/test_hitl_cards.py:281`, exact anchor `def test_render_resolved_shows_question_respondent_time(` (one occurrence).
- Verified attachment: `packages/ai-parrot-integrations/tests/test_teams_channel.py:462`, exact anchor `async def test_on_turn_replaces_clicked_card() -> None:` (one occurrence).
- Verified attachment: `packages/ai-parrot-integrations/tests/test_teams_hitl_integration.py:42`, exact anchor `class _FakeConfig:` (one occurrence).
TASK-6260 creates the serialized result.action_metadata['_prompt'] contract; read it from the stored InteractionResult, never from untrusted submitted data.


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
      "path": "packages/ai-parrot-integrations/tests/test_hitl_cards.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-integrations/tests/test_teams_channel.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-integrations/tests/test_teams_hitl_integration.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-integrations/src/parrot/human/channels/teams.py#TeamsHumanChannel",
    "sym:packages/ai-parrot-integrations/src/parrot/integrations/msteams/hitl_cards.py#TeamsCardRenderer"
  ]
}
```

## Implementation Notes
Consumes TASK-6260's persisted _prompt result contract. Owns Teams/card implementation and their tests; no overlap with TASK-6260's files.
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
# Preserve public on_turn, update_interaction and cancel_interaction signatures.
# Initialize _card_update_locks as a WeakValueDictionary of asyncio.Lock.
# Share the same interaction lock across clicked/proactive/cancel operations; do not recursively acquire it via _replace_card.
# Decode the stored result with InteractionResult.model_validate_json and defensively validate _prompt metadata; use snapshot fields for terminal rendering.
# FILL IN the no-snapshot fallback and rechecks bounded by AC2/AC3, and guard cancellation rendering before any deletion.
```
**Why**: Keep the change within the existing component and preserve its established error and resource ownership contracts.

### `packages/ai-parrot-integrations/src/parrot/integrations/msteams/hitl_cards.py` (MODIFY)
```python
# Anchor: def render_resolved(
# verified: packages/ai-parrot-integrations/src/parrot/integrations/msteams/hitl_cards.py:201; occurrences: 1
# Modify the existing owner around this attachment; preserve current imports/signatures.
# At render_resolved, gate both metadata blocks by state in {PromptState.APPROVED, PromptState.REJECTED, PromptState.COMPLETED}.
# Add the reason_withdrawn text key to DEFAULT_TEXTS; keep unknown-key filtering and existing text placeholder behavior.
# FILL IN tests bounded by AC1 and AC4.
```
**Why**: Keep the change within the existing component and preserve its established error and resource ownership contracts.

### `packages/ai-parrot-integrations/tests/test_hitl_cards.py` (MODIFY)
```python
# Anchor: def test_render_resolved_shows_question_respondent_time(
# verified: packages/ai-parrot-integrations/tests/test_hitl_cards.py:281; occurrences: 1
# Modify the existing owner around this attachment; preserve current imports/signatures.
# Extend existing renderer tests across all seven states with supplied metadata; use _body_text_blocks.
# FILL IN positive and negative metadata assertions plus a custom reason_withdrawn override.
```
**Why**: Prove the observable acceptance behavior using existing fixtures; avoid implementation-mirroring assertions.

### `packages/ai-parrot-integrations/tests/test_teams_channel.py` (MODIFY)
```python
# Anchor: async def test_on_turn_replaces_clicked_card() -> None:
# verified: packages/ai-parrot-integrations/tests/test_teams_channel.py:462; occurrences: 1
# Modify the existing owner around this attachment; preserve current imports/signatures.
# Use _make_channel/_make_turn_context/_seed_sent_record.
# Seed canonical result JSON and simulate old or unavailable results.
# FILL IN tests for overrides, malformed formats, retained sent state, and shared-lock race barriers.
```
**Why**: Prove the observable acceptance behavior using existing fixtures; avoid implementation-mirroring assertions.

### `packages/ai-parrot-integrations/tests/test_teams_hitl_integration.py` (MODIFY)
```python
# Anchor: class _FakeConfig:
# verified: packages/ai-parrot-integrations/tests/test_teams_hitl_integration.py:42; occurrences: 1
# Modify the existing owner around this attachment; preserve current imports/signatures.
# Extend existing mocked manager/Teams wiring.
# FILL IN FIRST_RESPONSE and collective multi-recipient tests asserting every card's final content, with an opposing final QUORUM voter; exercise clicked and proactive writes concurrently.
```
**Why**: Prove the observable acceptance behavior using existing fixtures; avoid implementation-mirroring assertions.

### Mechanical scaffold — `packages/ai-parrot-integrations/src/parrot/human/channels/teams.py`
```python
import asyncio
from weakref import WeakValueDictionary
from parrot.human.models import InteractionResult
# Insert into __init__:
self._card_update_locks: WeakValueDictionary[str, asyncio.Lock] = WeakValueDictionary()
# FILL IN shared locked sections and canonical result decoding per AC2/AC3.
# Keep the verified on_turn/update_interaction/cancel_interaction signatures.
```
These are insertion/replacement fragments at the verified sites above, not whole-file replacements.

### Mechanical scaffold — `packages/ai-parrot-integrations/src/parrot/integrations/msteams/hitl_cards.py`
```python
# Add to DEFAULT_TEXTS:
"reason_withdrawn": "withdrawn",
# In render_resolved, wrap BOTH existing metadata branches in this guard:
if state in (PromptState.APPROVED, PromptState.REJECTED, PromptState.COMPLETED):
    # FILL IN existing metadata rendering, unchanged inside this branch (AC1).
```
These are insertion/replacement fragments at the verified sites above, not whole-file replacements.

### FILL IN checklist
- [ ] AC1: Expired, Cancelled, Escalated and Recorded cards omit both decision lines even if a caller supplies metadata; decision states preserve allowed metadata.
- [ ] AC2: Clicked and proactive cards use identical canonical context for FIRST_RESPONSE and collective outcomes; tests exercise QUORUM with an opposing last clicker.
- [ ] AC3: Deterministic blocked-transport races cover clicked RECORDED and lifecycle ESCALATED updates versus terminal updates, ensuring the terminal display wins.
- [ ] AC4: Withdrawal reason is overridable; malformed disabled template returns False and retains sent records; no actions remain on successfully resolved cards.

## Acceptance Criteria
- [ ] AC1: Expired, Cancelled, Escalated and Recorded cards omit both decision lines even if a caller supplies metadata; decision states preserve allowed metadata.
- [ ] AC2: Clicked and proactive cards use identical canonical context for FIRST_RESPONSE and collective outcomes; tests exercise QUORUM with an opposing last clicker.
- [ ] AC3: Deterministic blocked-transport races cover clicked RECORDED and lifecycle ESCALATED updates versus terminal updates, ensuring the terminal display wins.
- [ ] AC4: Withdrawal reason is overridable; malformed disabled template returns False and retains sent records; no actions remain on successfully resolved cards.
- [ ] No changes outside the files listed above; required tests and configured lint checks pass.

## Validation Commands
- `pytest packages/ai-parrot-integrations/tests/test_hitl_cards.py packages/ai-parrot-integrations/tests/test_teams_channel.py packages/ai-parrot-integrations/tests/test_teams_hitl_integration.py -q`

## Test Specification
- Regression 1: Expired, Cancelled, Escalated and Recorded cards omit both decision lines even if a caller supplies metadata; decision states preserve allowed metadata.
- Regression 2: Clicked and proactive cards use identical canonical context for FIRST_RESPONSE and collective outcomes; tests exercise QUORUM with an opposing last clicker.
- Regression 3: Deterministic blocked-transport races cover clicked RECORDED and lifecycle ESCALATED updates versus terminal updates, ensuring the terminal display wins.
- Regression 4: Withdrawal reason is overridable; malformed disabled template returns False and retains sent records; no actions remain on successfully resolved cards.
Use existing tests/fixtures; use asyncio.Event barriers for races and mocks for external transport. Report unavailable service tests separately; an unavailable service is not passing evidence.

## Agent Instructions
Work in FEAT-995's isolated worktree. Activate the shared main-checkout .venv, set
PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-integrations/src, and never uv sync/install.
You are not alone in the codebase: preserve other agents' changes, verify drift and stay in scope.
Stage explicit task-owned paths. Use parrot sdd task finalize with actual completion evidence.
Run the mandatory independent adversarial code review before handoff; do not close ledger issues here.

## Completion Note

- Task: TASK-6261
- Feature: human-manager-fixes
- Implementation SHA: 3767f7b4ffb61e58551d83c8d04898d8db67aded
- Closed at (UTC): 2026-12-09T02:40:10+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 · Duration: 644s · Tokens: 3803574/23914 |
