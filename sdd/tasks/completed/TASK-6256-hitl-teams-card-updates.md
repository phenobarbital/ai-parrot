# TASK-6256: Teams card replacement and end-to-end verdict wiring

**Feature**: FEAT-993 — Update Sent HITL Adaptive Cards in Teams
**Spec**: `sdd/specs/hitl-update-adaptive-cards.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6252, TASK-6253, TASK-6254, TASK-6255
**Assigned-to**: unassigned

---

## Context

Implement spec §3 Module 5 for FEAT-993. The manager verdict is the acceptance gate. Updating the clicked activity promptly while isolating transport errors prevents false acknowledgments and preserves HITL correctness.

---

## Scope

**Ladder**: R7 · reuses Proactive update in `cancel_interaction` — verified: `packages/ai-parrot-integrations/src/parrot/human/channels/teams.py:641`; `ProactiveMessenger.send` — verified: `proactive.py:290`. Does NOT Exist: `reply_to_id` anywhere in `packages/*/src` (query: `grep -rn 'reply_to_id' packages/*/src --include=*.py`) · serves G1–G6, AC 1–8 · new code 1 method, 1 private routine, 1 config field, changes in `on_turn` / `send_interaction` / `cancel_interaction` · est. ~130 LOC

Do not trust payload respondent/name fields. Extend _make_turn_context with reply_to_id and from_property.name, and use explicit PromptState/None callback returns. Reuse test helpers; tests remain network-free. Integration cases exercise the real manager verdict and terminal dispatch, not a mock of receive_response; use a local test double implementing the needed journal interface if cross-package fixtures are unavailable, without creating files or changing conftest.py. Cover all three config/reply outcomes and the documented non-terminal missing-record race. _replace_card must return False when update_activity fails even if the messenger callback completes. Keep terminal deletion after successful replacement so failures remain retryable by existing lifecycle calls.

### Binding module requirements (spec §3)

- **Path**: `packages/ai-parrot-integrations/src/parrot/human/channels/teams.py`
- **Responsibility**: store cards per delivery, replace the clicked card in the turn, implement the hook,
  expose the text overrides.
- **Depends on**: Module 1, Module 3, Module 4.
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot-integrations/src/parrot/human/channels/teams.py  (modifies)
  class TeamsHumanChannel(HumanChannel):  # verified: teams.py:77
      async def update_interaction(
          self,
          interaction_id: str,
          recipient: str,
          *,
          delivery_id: Optional[str],
          state: PromptState,
          respondent: Optional[str] = None,
          decided_at: Optional[datetime] = None,
      ) -> bool:
          """Replace the card of one delivery with the resolved card for ``state``.

          Returns False without sending when there is no sent record for the delivery, the record's
          recipient differs from ``recipient``, its activity id is empty, or no conversation reference
          is cached for ``recipient`` (never bootstraps a conversation). Deletes the per-delivery
          record after a terminal state. Transport errors are logged and give False.
          """

      async def _replace_card(self, recipient: str, activity_id: str, card: Dict[str, Any]) -> bool:
          """Proactively replace one sent activity with ``card`` (shared by cancel and update).

          Uses ``self._messenger.send(_FakeResolvedUser(email=recipient), ...)`` and
          ``turn_context.update_activity`` exactly as ``cancel_interaction`` does today
          (verified: teams.py:641-661). Returns False on ProactiveDeliveryError or any other error.
          """

  class TeamsHitlConfig(BaseModel):  # verified: teams.py:736
      texts: Dict[str, str] = Field(default_factory=dict, description="Overrides for the HITL card and reply texts.")
  ```
  Behaviour changes in existing methods (no signature change):
  - `__init__` (verified: `teams.py:129`): pass `texts=getattr(config, "texts", None)` to `TeamsCardRenderer`.
  - `send_interaction` (verified: `teams.py:446`): pass `delivery_id=interaction.delivery_id` and
    `question=interaction.question` to `self._sent_store.set`.
  - `on_turn` (verified: `teams.py:257`):
    - add `"respondent_name": activity.from_property.name` to the response metadata when it is a
      non-empty string;
    - keep the awaited callback result as the verdict;
    - verdict is a `PromptState` and `activity.reply_to_id` is a non-empty string: load the sent record
      for `(interaction_id, delivery_id)`; for a non-terminal state with no record, do not touch the
      card; otherwise call `turn_context.update_activity` with `render_resolved(...)` (question from the
      record, respondent = display name or respondent id, `decided_at` = the response timestamp), inside
      `try/except`; delete the per-delivery record after a terminal state. On success send no text.
    - verdict is a `PromptState` but the card could not be updated: send `text("reply_recorded")`;
    - verdict is `None`: send `text("reply_not_recorded")`;
    - the early return for a tombstone without `delivery_id` (verified: `teams.py:328`) sends
      `text("reply_not_recorded")`.
  - `cancel_interaction` (verified: `teams.py:597`): return `False` when the record's `recipient` differs
    from the argument; build the update through `_replace_card`. Signature and return contract unchanged.

**NOT in scope**: other modules' production changes, new dependencies, retry infrastructure, event-bus redesign, Action.Execute, locale frameworks or changes to server-side authorization/consensus.

**Parallelism**: Consumes HumanChannel.update_interaction/PromptState from TASK-6252, manager verdicts from TASK-6253 for the two-recipient integration tests, delivery-aware SentActivityStore from TASK-6254, and render_resolved/text from TASK-6255.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-integrations/src/parrot/human/channels/teams.py` | MODIFY | Module 5 deliverable |
| `packages/ai-parrot-integrations/tests/test_teams_channel.py` | MODIFY | Focused regression coverage |
| `packages/ai-parrot-integrations/tests/test_teams_hitl_integration.py` | MODIFY | Focused regression coverage |

---

## Codebase Contract (Anti-Hallucination)

Verified against `ca6be54e2284836cc9039aa370f5a6cc9a4790a4` on dev. Dependency-created symbols are explicitly marked below; recheck after dependencies land.

### Verified Imports

```python
from datetime import datetime, timezone
from typing import Any, Dict, Optional
from unittest.mock import AsyncMock, MagicMock, patch
import pytest
from pydantic import Field
from botbuilder.core import CardFactory, TurnContext
from botbuilder.schema import Activity, ActivityTypes, ChannelAccount, ConversationAccount
from parrot.human.channels.base import HumanChannel, ResponseCallback
from parrot.human.channels.teams import TeamsHitlConfig, TeamsHumanChannel
from parrot.human.manager import HumanInteractionManager
from parrot.human.models import HumanInteraction, HumanResponse, InteractionType
from parrot.integrations.msteams.hitl_cards import TeamsCardRenderer
from parrot.integrations.msteams.proactive import SentActivityStore, ProactiveDeliveryError
# New dependency: PromptState from TASK-6252; _FakeResolvedUser is local to teams.py.
from parrot.human.models import PromptState  # supplied by TASK-6252
```

Standard-library imports are runtime-provided. pytest is declared in root pyproject.toml; Pydantic in core; Bot Framework is provided by the existing integrations msteams dependencies. Repository import evidence is in the signatures below and the existing import blocks of each target.

### Existing Signatures to Use

```python
# packages/ai-parrot-integrations/src/parrot/human/channels/teams.py:77
class TeamsHumanChannel(HumanChannel):
# packages/ai-parrot-integrations/src/parrot/human/channels/teams.py:104
def __init__(self, adapter: Any, graph_client: GraphClient, redis: Any, config: Any, app: Optional[web.Application]=None) -> None:
# packages/ai-parrot-integrations/src/parrot/human/channels/teams.py:257
async def on_turn(self, turn_context: TurnContext) -> None:
# packages/ai-parrot-integrations/src/parrot/human/channels/teams.py:446
async def send_interaction(self, interaction: HumanInteraction, recipient: str) -> bool:
# packages/ai-parrot-integrations/src/parrot/human/channels/teams.py:597
async def cancel_interaction(self, interaction_id: str, recipient: str) -> bool:
# packages/ai-parrot-integrations/src/parrot/human/channels/teams.py:736
class TeamsHitlConfig(BaseModel):
# packages/ai-parrot-integrations/src/parrot/human/channels/teams.py:704
class _FakeResolvedUser():
```

```python
# packages/ai-parrot-integrations/src/parrot/integrations/msteams/proactive.py:162
class SentActivityStore():
# packages/ai-parrot-integrations/src/parrot/integrations/msteams/proactive.py:290
async def send(self, recipient: ResolvedTeamsUser, build_activity: Callable[[TurnContext], Awaitable[Optional[str]]]) -> str:
# packages/ai-parrot-integrations/src/parrot/integrations/msteams/proactive.py:96
async def get(self, email: str) -> Optional[ConversationReference]:
```

```python
# packages/ai-parrot/src/parrot/human/models.py:640
class HumanResponse(BaseModel):
```

```python
# packages/ai-parrot/src/parrot/human/manager.py:1686
async def receive_response(self, response: HumanResponse) -> None:
```

```python
# packages/ai-parrot-integrations/tests/test_teams_channel.py:55
def _make_redis() -> MagicMock:
# packages/ai-parrot-integrations/tests/test_teams_channel.py:78
def _make_channel(resolved_user: ResolvedTeamsUser | None=None, redis: MagicMock | None=None) -> TeamsHumanChannel:
# packages/ai-parrot-integrations/tests/test_teams_channel.py:165
def _make_turn_context(aad_object_id: str='sender-aad-001', value: dict | None=None, activity_type: str=ActivityTypes.message) -> MagicMock:
```

```python
# packages/ai-parrot-integrations/tests/test_teams_hitl_integration.py:71
def _make_channel(resolved_user: ResolvedTeamsUser | None=None, redis: MagicMock | None=None) -> TeamsHumanChannel:
# packages/ai-parrot-integrations/tests/test_teams_hitl_integration.py:53
def _make_redis() -> MagicMock:
# packages/ai-parrot-integrations/tests/test_teams_hitl_integration.py:260
async def test_late_reply_after_expiry_acks() -> None:
```

### Does NOT Exist

- TeamsHumanChannel.update_interaction and _replace_card do not exist yet.
- No reply_to_id use exists in these HITL source modules before this task.
- HumanResponse has no respondent_name field; never replace the authenticated respondent with presentation text.
- No Action.Execute/invoke path or environment-based texts setting is introduced.

---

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
    "sym:packages/ai-parrot-integrations/src/parrot/human/channels/teams.py#TeamsHumanChannel.__init__",
    "sym:packages/ai-parrot-integrations/src/parrot/human/channels/teams.py#TeamsHumanChannel.on_turn",
    "sym:packages/ai-parrot-integrations/src/parrot/human/channels/teams.py#TeamsHumanChannel.send_interaction",
    "sym:packages/ai-parrot-integrations/src/parrot/human/channels/teams.py#TeamsHumanChannel.cancel_interaction",
    "sym:packages/ai-parrot-integrations/src/parrot/human/channels/teams.py#TeamsHitlConfig",
    "sym:packages/ai-parrot-integrations/src/parrot/human/channels/teams.py#_FakeResolvedUser",
    "sym:packages/ai-parrot-integrations/src/parrot/integrations/msteams/proactive.py#SentActivityStore",
    "sym:packages/ai-parrot-integrations/src/parrot/integrations/msteams/proactive.py#ProactiveMessenger.send",
    "sym:packages/ai-parrot-integrations/src/parrot/integrations/msteams/proactive.py#ConversationReferenceStore.get",
    "sym:packages/ai-parrot/src/parrot/human/models.py#HumanResponse",
    "sym:packages/ai-parrot/src/parrot/human/manager.py#HumanInteractionManager.receive_response",
    "sym:packages/ai-parrot-integrations/tests/test_teams_channel.py#_make_redis",
    "sym:packages/ai-parrot-integrations/tests/test_teams_channel.py#_make_channel",
    "sym:packages/ai-parrot-integrations/tests/test_teams_channel.py#_make_turn_context",
    "sym:packages/ai-parrot-integrations/tests/test_teams_hitl_integration.py#_make_channel",
    "sym:packages/ai-parrot-integrations/tests/test_teams_hitl_integration.py#_make_redis",
    "sym:packages/ai-parrot-integrations/tests/test_teams_hitl_integration.py#test_late_reply_after_expiry_acks"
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

### `packages/ai-parrot-integrations/src/parrot/human/channels/teams.py` (MODIFY)

Verified attachment points (fixed-string `grep -F -c`):

- Anchor: ``    async def on_turn(self, turn_context: TurnContext) -> None:``; occurrences: 1; `packages/ai-parrot-integrations/src/parrot/human/channels/teams.py:257`.
- Anchor: ``                await self._sent_store.set(``; occurrences: 1; `packages/ai-parrot-integrations/src/parrot/human/channels/teams.py:517`.
- Anchor: ``        disabled_card = self._renderer.render_disabled(``; occurrences: 1; `packages/ai-parrot-integrations/src/parrot/human/channels/teams.py:637`.
- Anchor: ``        self._renderer = TeamsCardRenderer(``; occurrences: 1; `packages/ai-parrot-integrations/src/parrot/human/channels/teams.py:129`.
- Anchor: ``    convref_ttl: int = Field(``; occurrences: 1; `packages/ai-parrot-integrations/src/parrot/human/channels/teams.py:809`.

```python
# Anchor: '    async def on_turn(self, turn_context: TurnContext) -> None:'; occurrences: 1; verified: packages/ai-parrot-integrations/src/parrot/human/channels/teams.py:257
# Anchor: '                await self._sent_store.set('; occurrences: 1; verified: packages/ai-parrot-integrations/src/parrot/human/channels/teams.py:517
# Anchor: '        disabled_card = self._renderer.render_disabled('; occurrences: 1; verified: packages/ai-parrot-integrations/src/parrot/human/channels/teams.py:637
# Anchor: '        self._renderer = TeamsCardRenderer('; occurrences: 1; verified: packages/ai-parrot-integrations/src/parrot/human/channels/teams.py:129
# Anchor: '    convref_ttl: int = Field('; occurrences: 1; verified: packages/ai-parrot-integrations/src/parrot/human/channels/teams.py:809
# Add Dict to typing imports and PromptState to parrot.human.models imports.
# Add inside TeamsHitlConfig before convref_ttl:
texts: Dict[str, str] = Field(default_factory=dict, description="Overrides for the HITL card and reply texts.")

# In TeamsHumanChannel.__init__:
self._renderer = TeamsCardRenderer(
    render_reject_button=self.render_reject_button, texts=getattr(config, "texts", None),
)
# Add to the existing _sent_store.set invocation in send_interaction:
delivery_id=interaction.delivery_id,
question=interaction.question,

# INSIDE TeamsHumanChannel:
async def update_interaction(
    self, interaction_id: str, recipient: str, *, delivery_id: Optional[str],
    state: PromptState, respondent: Optional[str] = None,
    decided_at: Optional[datetime] = None,
) -> bool:
    """Replace one recipient's sent card, returning False on misses or transport errors."""
    # FILL IN: get(id, delivery_id); reject missing/mismatched recipient, empty activity id,
    # or missing cached convref; render_resolved with stored question and display fields.
    # Await _replace_card; delete selected record ONLY on successful terminal update.
    # Keep records for RECORDED/ESCALATED so the final result can replace them.

async def _replace_card(self, recipient: str, activity_id: str, card: Dict[str, Any]) -> bool:
    """Replace an existing activity through the warm proactive path, best-effort."""
    # FILL IN: use existing cancel_interaction's cached-convref guard and _FakeResolvedUser.
    # Await _messenger.send with a typed async callback building:
    update = Activity(id=activity_id, type=ActivityTypes.message, attachments=[CardFactory.adaptive_card(card)])
    # Inside callback: await turn_context.update_activity(update).
    # Log/catch failures; a swallowed callback failure MUST NOT become True.

# In on_turn preserve authentication, provenance, parsing and callback registration.
# FILL IN: metadata["respondent_name"] only for a non-empty from_property.name string.
verdict = await self._response_callback(human_response)
# FILL IN: None -> text("reply_not_recorded") and leave card untouched.
# PromptState + non-empty string reply_to_id -> get sent record with delivery_id;
# do not update a non-terminal verdict without a record; render_resolved using question,
# display name or authenticated respondent id, and human_response.timestamp.
# Await update_activity in try/except; delete selected record after terminal success.
# Successful replacement sends NO text; other accepted paths use text("reply_recorded").
# The tombstone-without-delivery early return uses text("reply_not_recorded").
# In cancel_interaction: guard recipient equality, share _replace_card, preserve signature.
```

**Why**: The manager verdict is the acceptance gate. Updating the clicked activity promptly while isolating transport errors prevents false acknowledgments and preserves HITL correctness.

### `packages/ai-parrot-integrations/tests/test_teams_channel.py` (MODIFY)

Verified attachment points (fixed-string `grep -F -c`):

- Anchor: ``def _make_turn_context(``; occurrences: 1; `packages/ai-parrot-integrations/tests/test_teams_channel.py:165`.

```python
# Anchor: 'def _make_turn_context('; occurrences: 1; verified: packages/ai-parrot-integrations/tests/test_teams_channel.py:165
from parrot.human.models import PromptState

# Append tests beside the verified anchor; retain the existing regression suite.
@pytest.mark.asyncio
async def test_on_turn_replaces_clicked_card() -> None:
    """callback returns APPROVED: `update_activity` is called with `reply_to_id`, no text is sent, the per-delivery record is deleted."""
    # FILL IN: arrange existing helpers, exercise the behavior, assert the stated outcome.

@pytest.mark.asyncio
async def test_on_turn_ignored_response_leaves_card() -> None:
    """callback returns None: no `update_activity`, the "not recorded" text is sent."""
    # FILL IN: arrange existing helpers, exercise the behavior, assert the stated outcome.

@pytest.mark.asyncio
async def test_on_turn_update_failure_falls_back_to_text() -> None:
    """`update_activity` raises: the "recorded" text is sent, no exception escapes."""
    # FILL IN: arrange existing helpers, exercise the behavior, assert the stated outcome.

@pytest.mark.asyncio
async def test_on_turn_recorded_keeps_record() -> None:
    """RECORDED updates the card and keeps the per-delivery record."""
    # FILL IN: arrange existing helpers, exercise the behavior, assert the stated outcome.

@pytest.mark.asyncio
async def test_on_turn_sets_respondent_name() -> None:
    """`from_property.name` reaches `HumanResponse.metadata`."""
    # FILL IN: arrange existing helpers, exercise the behavior, assert the stated outcome.

@pytest.mark.asyncio
async def test_update_interaction_updates_one_delivery() -> None:
    """the card of the given delivery is replaced; a recipient mismatch or missing convref returns False."""
    # FILL IN: arrange existing helpers, exercise the behavior, assert the stated outcome.

@pytest.mark.asyncio
async def test_cancel_interaction_recipient_guard() -> None:
    """a record of another recipient is not updated."""
    # FILL IN: arrange existing helpers, exercise the behavior, assert the stated outcome.
```

**Why**: The manager verdict is the acceptance gate. Updating the clicked activity promptly while isolating transport errors prevents false acknowledgments and preserves HITL correctness. Reuse the fixtures and helpers listed in the contract; assert outcomes rather than copying the implementation.

### `packages/ai-parrot-integrations/tests/test_teams_hitl_integration.py` (MODIFY)

Verified attachment points (fixed-string `grep -F -c`):

- Anchor: ``def test_late_reply_after_expiry_acks``; occurrences: 1; `packages/ai-parrot-integrations/tests/test_teams_hitl_integration.py:260`.

```python
# Anchor: 'def test_late_reply_after_expiry_acks'; occurrences: 1; verified: packages/ai-parrot-integrations/tests/test_teams_hitl_integration.py:260
from parrot.human.models import PromptState
from parrot.human.manager import HumanInteractionManager

# Append tests beside the verified anchor; retain the existing regression suite.
@pytest.mark.asyncio
async def test_first_response_closes_all_cards() -> None:
    """manager with a Teams channel (mocked messenger) and two targets: one approves; both cards end with the approved card and no actions."""
    # FILL IN: arrange existing helpers, exercise the behavior, assert the stated outcome.

@pytest.mark.asyncio
async def test_second_click_after_decision_is_not_recorded() -> None:
    """a click on the other approver's card after the decision gets the "not recorded" text and no card update."""
    # FILL IN: arrange existing helpers, exercise the behavior, assert the stated outcome.
```

**Why**: The manager verdict is the acceptance gate. Updating the clicked activity promptly while isolating transport errors prevents false acknowledgments and preserves HITL correctness. Reuse the fixtures and helpers listed in the contract; assert outcomes rather than copying the implementation.

### FILL IN checklist

- [ ] `packages/ai-parrot-integrations/src/parrot/human/channels/teams.py` — finish the bounded edits/scenarios in the block and Scope; satisfy the criteria below.
- [ ] `packages/ai-parrot-integrations/tests/test_teams_channel.py` — finish the bounded edits/scenarios in the block and Scope; satisfy the criteria below.
- [ ] `packages/ai-parrot-integrations/tests/test_teams_hitl_integration.py` — finish the bounded edits/scenarios in the block and Scope; satisfy the criteria below.

---

## Acceptance Criteria

- [ ] Accepted clicks update reply_to_id in the same turn; successful replacements send no text and show question, state, display name/id and time.
- [ ] Ignored callbacks and tombstones without delivery provenance leave cards untouched and reply not recorded.
- [ ] Update failures or unavailable reply_to_id fall back to recorded text for accepted verdicts without escaping exceptions.
- [ ] Non-terminal verdicts retain their record and skip replacement when no record exists; terminal successful replacements delete it.
- [ ] Proactive updates guard recipient, activity id and cached conversation reference, avoid cold bootstrap, and report actual transport failure.
- [ ] send_interaction stores delivery id/question; config texts reach renderer and replies; cancellation guards recipient mismatch.
- [ ] Real manager plus mocked Teams transport closes both first-response cards; the next click is ignored with no additional update.
- [ ] All task validation commands pass; ruff check passes on changed Python files; no unfinished placeholders remain.

---

## Validation Commands

- `pytest packages/ai-parrot-integrations/tests/test_teams_channel.py -q`
- `pytest packages/ai-parrot-integrations/tests/test_teams_hitl_integration.py -q`

---

## Test Specification

Use the per-file test blueprints and scope cases above. Keep existing regressions, add negative/failure cases for the new contract, and use deterministic async doubles without external services. The feature-wide Validation Contract is cached once in the task index, not duplicated in each task.

---

## Agent Instructions

1. Use `$sdd-start TASK-6256` to provision the feature worktree; never implement on dev.
2. Read the spec and confirm dependencies are done in `sdd/tasks/index/hitl-update-adaptive-cards.json`.
3. Verify the Codebase Contract, implement only declared files, and run task validation.
4. Commit scoped implementation and use `parrot sdd task finalize` with real TaskCompletionEvidence and the implementation HEAD. It owns the Completion Note and active-to-completed move; do not move task files or fabricate completion evidence.

## Completion Note


- Task: TASK-6256
- Feature: hitl-update-adaptive-cards
- Implementation SHA: 22aee5f9ad3be324e031000d923562e5c2a1320b
- Closed at (UTC): 2026-12-08T19:57:54+00:00
- Fix commits: 22aee5f9ad3be324e031000d923562e5c2a1320b

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| model_feedback | coder-feedback:4acbe15863948fd5cff53ba0 (terminal verdict without record left card live; fixed in 22aee5f9ad, 39 tests passed) |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 2 · Duration: 552.2s · Tokens: 5147594/24430 |
