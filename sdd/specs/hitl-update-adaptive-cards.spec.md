---
type: feature
base_branch: dev
projects: [ai-parrot, ai-parrot-integrations]
tags: [hitl, msteams, adaptive-cards, escalation]
docs:
  policy: required
  pages: [wiki/integrations/hitl-teams-channel.md]
  api_modules: [parrot.human.channels.base, parrot.human.manager, parrot.integrations.msteams.hitl_cards, parrot.integrations.msteams.proactive]
---

# Feature Specification: Update Sent HITL Adaptive Cards in Teams

**Feature ID**: FEAT-993
**Date**: 2026-12-08
**Author**: Jesus Lara
**Status**: approved
**Target version**: next minor release

Source: `sdd/proposals/hitl-update-adaptive-cards.proposal.md` (research state in `sdd/state/FEAT-993/`),
GitHub issue [#2305](https://github.com/phenobarbital/ai-parrot/issues/2305).

---

## 1. Motivation & Business Requirements

### Problem Statement

When an approver answers a HITL Adaptive Card in Microsoft Teams, the card is not updated. Its Approve /
Reject / Escalate buttons stay active and it does not show the outcome. Other approvers of the same tier,
and approvers of earlier tiers, also keep a live card after someone else has decided, and a card stays
clickable after the request timed out. Finance approvers cannot tell from Teams whether an approval is
still pending.

The causes, verified in the code:

- `TeamsHumanChannel.on_turn` forwards the answer and replies with a separate text message. It never
  touches the clicked card, and it sends "Respuesta registrada." even when the manager ignored the click.
- `SentActivityStore` keeps one record per interaction, while the manager sends one card per recipient.
  Only the last card sent can be found again.
- `HumanInteractionManager` never asks a channel to change a prompt it sent, on any outcome.
- `HumanInteractionManager.receive_response` returns nothing, so a channel cannot tell an accepted
  response from an ignored one.
- `TeamsCardRenderer.render_disabled` receives only the interaction id, so it cannot show the question,
  the outcome or who decided. All texts are hard-coded in Spanish.

### Goals

- **G1** — After an accepted response, the clicked card is replaced in the same turn by a card with no
  actions that shows the original question, the outcome, who decided and when.
- **G2** — When an interaction reaches a terminal result (decided, timed out, exhausted, cancelled), every
  card sent for it, to every recipient of every tier, is replaced by a card with no actions showing that
  result.
- **G3** — When a tier is left (escalated manually or by timeout), the cards of that tier are replaced by
  an "escalated" card with no actions.
- **G4** — With a consensus mode other than first-response, a voter's card shows "vote recorded" with no
  actions until the interaction is decided, then the final outcome.
- **G5** — A response the manager ignores (late, duplicate, wrong recipient, stale tier, incompatible)
  never closes a card and is never acknowledged as recorded.
- **G6** — Card and reply texts are English by default and can be overridden in the Teams HITL config.
- **G7** — The mechanism is a channel-neutral optional hook, so other channels can adopt it without a
  manager change, and existing channel implementations keep working unchanged.

### Non-Goals (explicitly out of scope)

- Server-side invalidation does not change. The result tombstone and the terminal claim remain the source
  of truth; a card update is cosmetic, and a click on a stale card is still rejected by the manager.
- Consensus logic, the suspend/resume protocol and the audit events are not changed.
- `Action.Submit` stays the card action type.
- The conversational Teams bot (`MSTeamsAgentWrapper`) and the `msagentsdk` agent are not touched.
- The core `escalate_option()` label (`"↑ Escalar"`) is not changed; only the Teams renderer stops using it.
- Deferred: `Action.Execute` / Universal Actions with per-user refresh — justified if per-viewer cards in
  shared channels or an instant client-side swap become requirements.
- Deferred: a general locale framework for HITL texts — justified when a second language must be served
  per recipient.
- Deferred: implementing the hook in the Telegram and web channels — build it when those channels report
  the same problem.
- Deferred: durable or retried card updates — justified if best-effort updates prove unreliable.
- Deferred: setting the texts through environment variables — justified when a deployment cannot build
  `TeamsHitlConfig` in code.
- Deferred: withdrawing the primary target's card on the legacy non-policy escalation
  (`HumanInteractionManager._escalate`) — justified if policy-less escalation is still used with Teams;
  those cards are still updated at the terminal result.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:8a50e8aeb623d8dc7f280abd60a83ebac9564b5f6891774ecd513c69c37ff5d4 evaluation_digest=sha256:e8ea99ea5da0ceb9885c07cbc1318cdc9327023ac99099f96bea9b94e2d0110c rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

One new value type, `PromptState`, names what a sent prompt should now show: `approved`, `rejected`,
`completed`, `recorded`, `escalated`, `expired`, `cancelled`. It is used in two directions.

**Manager to channel (verdict).** `HumanInteractionManager.receive_response` returns
`Optional[PromptState]`: the state the responder's own prompt should now show, or `None` when the response
was ignored. `ResponseCallback` is widened to carry it. Channels that ignore the return value are
unaffected.

**Manager to channel (hook).** `HumanChannel.update_interaction(...)` is a new non-abstract method that
returns `False` by default. The manager calls it, detached and best-effort, through one helper,
`_update_prompts`, which walks the interaction's delivery records (`recipient`, `channel`, `tier_level`,
`attempt` per card) and asks the channel each delivery went through to update that prompt. It is called
from three places:

1. `_persist_result`, when the caller won the terminal claim. This is the single point every terminal
   outcome passes through, so decided, timed out, exhausted and cancelled are all covered, for every
   interaction type. All deliveries of all tiers are updated.
2. `_escalate_to_next_tier`, after the tier transition is committed, on both the normal path and the
   off-hours-skip path. Only the deliveries of the tier being left are updated, with `escalated`.

**Teams channel.** `send_interaction` stores the sent activity per delivery, with the question text.
`on_turn` puts the sender's display name in `HumanResponse.metadata["respondent_name"]`, awaits the
callback, and acts on the verdict:

- a state: replace the clicked card in the same turn (`update_activity` on `activity.reply_to_id`) with the
  card for that state. No text message is sent. If the update fails, a "response recorded" text is sent
  instead.
- `None`: send a "not recorded" text and leave the card alone.

`update_interaction` loads the per-delivery record and replaces that card through the existing proactive
path. The record is deleted once a terminal state is shown, so later updates are no-ops; it is kept after
`recorded` and `escalated`, so the final outcome can still replace them.

The clicked card may be updated twice (in the turn, and by the manager's pass). Both render the same
state, so the second is harmless.

### Component Diagram
```
 card click ─→ TeamsHumanChannel.on_turn ─→ manager.receive_response ──→ Optional[PromptState]
                    │  (verdict)                    │
                    │                               ├─ _persist_result (won) ─┐
                    ▼                               └─ _escalate_to_next_tier ┤
        update_activity(reply_to_id)                                          ▼
        with render_resolved(...)                          manager._update_prompts(delivery records)
                                                                              │  per delivery
                                                                              ▼
                                              HumanChannel.update_interaction (default: no-op)
                                                                              │ Teams
                                                                              ▼
                                   SentActivityStore.get(interaction_id, delivery_id)
                                   ProactiveMessenger.send → update_activity(render_resolved(...))
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `HumanChannel` | extends | one non-abstract method; six other implementers inherit the no-op |
| `HumanInteractionManager.receive_response` | modifies | return value only; no reordering of its exits |
| `HumanInteractionManager._persist_result` | modifies | spawns the prompt update when the claim is won |
| `HumanInteractionManager._delivery_records` | uses | source of recipient / channel / tier per card |
| `HumanInteractionManager._spawn` | uses | detached task, drained on `close()` |
| `SentActivityStore` | modifies | optional per-delivery key; the interaction key is still written |
| `ProactiveMessenger.send` | uses | warm `continue_conversation` turn for the update |
| `TeamsCardRenderer` | extends | `render_resolved`, text table |
| `TeamsHitlConfig` | extends | `texts` field |

### Data Models
```python
class PromptState(str, Enum):
    """What a prompt already sent to a human should now show."""
    APPROVED = "approved"
    REJECTED = "rejected"
    COMPLETED = "completed"   # decided, not a boolean approval (free text, choice, form, conflict)
    RECORDED = "recorded"     # vote accepted, interaction still open
    ESCALATED = "escalated"   # the tier was left
    EXPIRED = "expired"       # timed out or chain exhausted
    CANCELLED = "cancelled"
```

Sent-activity record (Redis JSON), per delivery:
`{conversation_reference, activity_id, recipient, question}` at
`hitl:teams:sent:{interaction_id}:{delivery_id}`. The existing `hitl:teams:sent:{interaction_id}` key is
still written with the latest send.

### New Public Interfaces
```python
class HumanChannel(ABC):
    async def update_interaction(self, interaction_id: str, recipient: str, *, delivery_id: Optional[str],
                                 state: PromptState, respondent: Optional[str] = None,
                                 decided_at: Optional[datetime] = None) -> bool: ...

class TeamsCardRenderer:
    def render_resolved(self, interaction_id: str, state: PromptState, *, question: Optional[str] = None,
                        respondent: Optional[str] = None, decided_at: Optional[datetime] = None) -> Dict[str, Any]: ...
    def text(self, key: str) -> str: ...
```

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: Channel contract | R7 | No-op optional hook pattern `HumanChannel.register_cancel_handler` — verified: `packages/ai-parrot/src/parrot/human/channels/base.py:181`; `InteractionStatus` has no approve/reject/recorded value — verified: `packages/ai-parrot/src/parrot/human/models.py:74`. Does NOT Exist `PromptState`, `HumanChannel.update_interaction` (query: `grep -rnE 'update_interaction\|PromptState' packages/*/src --include=*.py`) | G5, G7, AC 9 | 1 enum, 1 method, 1 alias change | ~40 |
| M2: Manager verdict and prompt updates | R7 | `_delivery_records` — verified: `packages/ai-parrot/src/parrot/human/manager.py:547`; `_spawn` — verified: `manager.py:188`; `_persist_result` — verified: `manager.py:411`. Does NOT Exist: any `cancel_interaction` or channel update call in `manager.py` (query: `grep -n 'cancel_interaction' packages/ai-parrot/src/parrot/human/manager.py`) | G2, G3, G4, G5, AC 3–7 | 2 private methods, return values on `receive_response`, 3 call sites | ~80 |
| M3: Per-delivery sent-card records | R6 | `SentActivityStore` — verified: `packages/ai-parrot-integrations/src/parrot/integrations/msteams/proactive.py:162` | G2, AC 3 | optional `delivery_id` / `question` arguments on `set` / `get` / `delete` | ~30 |
| M4: Resolved card and texts | R7 | `CardSpec` / `RawElementsSection` / `TextBlock` / `render_card` as used by `render_disabled` — verified: `packages/ai-parrot-integrations/src/parrot/integrations/msteams/hitl_cards.py:143`. Does NOT Exist `render_resolved`, any text table or locale mechanism (query: `grep -rnE 'render_resolved\|DEFAULT_TEXTS\|gettext\|i18n' packages/ai-parrot-integrations/src/parrot`) | G1, G4, G6, AC 1, 8 | 1 constant, 2 methods, literals replaced by lookups | ~90 |
| M5: Teams channel card updates | R7 | Proactive update in `cancel_interaction` — verified: `packages/ai-parrot-integrations/src/parrot/human/channels/teams.py:641`; `ProactiveMessenger.send` — verified: `proactive.py:290`. Does NOT Exist: `reply_to_id` anywhere in `packages/*/src` (query: `grep -rn 'reply_to_id' packages/*/src --include=*.py`) | G1–G6, AC 1–8 | 1 method, 1 private routine, 1 config field, changes in `on_turn` / `send_interaction` / `cancel_interaction` | ~130 |
| M6: Documentation | R6 | `wiki/integrations/hitl-teams-channel.md` (existing page) | AC 11 | sections updated | docs |

Totals: 6 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 2 · new 4 · deferred 6 · est. new LOC 370

- This table is binding downstream. A task that needs a public symbol, a file or a dependency that is not
  here goes back to the spec; it is not added during implementation.

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1: Channel contract | yes | enum values, method signature and default return fixed in the skeleton | |
| M2: Manager verdict and prompt updates | no | | every exit of `receive_response` must be mapped to a verdict in the hottest HITL file; needs judgement on each branch |
| M3: Per-delivery sent-card records | yes | key shape, argument names and fallback rule fixed below | |
| M4: Resolved card and texts | yes | text keys, card layout and signatures fixed below | |
| M5: Teams channel card updates | no | | ordering between the in-turn update, the fallback reply and record deletion needs judgement |
| M6: Documentation | yes | page and sections named in §10 | |

### Module 1: Channel contract
- **Path**: `packages/ai-parrot/src/parrot/human/models.py`, `packages/ai-parrot/src/parrot/human/channels/base.py`
- **Responsibility**: the `PromptState` value type, the optional update hook, and the widened callback type.
- **Depends on**: nothing in this spec.
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot/src/parrot/human/models.py  (modifies; add after InteractionStatus)
  class PromptState(str, Enum):  # InteractionStatus verified: models.py:74
      """What a prompt already sent to a human should now show.

      APPROVED / REJECTED / COMPLETED / EXPIRED / CANCELLED are terminal; RECORDED and ESCALATED may
      later be replaced by a terminal state.
      """
      APPROVED = "approved"
      REJECTED = "rejected"
      COMPLETED = "completed"
      RECORDED = "recorded"
      ESCALATED = "escalated"
      EXPIRED = "expired"
      CANCELLED = "cancelled"

      @property
      def is_terminal(self) -> bool:
          """True for every state except RECORDED and ESCALATED."""

  # packages/ai-parrot/src/parrot/human/channels/base.py  (modifies)
  ResponseCallback = Callable[["HumanResponse"], Awaitable[Optional["PromptState"]]]  # verified: base.py:44

  class HumanChannel(ABC):  # verified: base.py:47
      async def update_interaction(
          self,
          interaction_id: str,
          recipient: str,
          *,
          delivery_id: Optional[str],
          state: "PromptState",
          respondent: Optional[str] = None,
          decided_at: Optional[datetime] = None,
      ) -> bool:
          """Change a prompt already sent to ``recipient`` so it shows ``state`` and accepts no answer.

          Non-abstract; the default does nothing and returns False. Implementations are best-effort:
          they swallow transport errors and return False, and are idempotent.

          Args:
              interaction_id: Interaction the prompt belongs to.
              recipient: Address the prompt was dispatched to.
              delivery_id: The delivery attempt that produced the prompt, when known.
              state: What the prompt must now show.
              respondent: Display name (or id) of who decided, for APPROVED / REJECTED / COMPLETED.
              decided_at: When the state was reached (UTC).

          Returns:
              True when a sent prompt was found and updated.
          """
  ```
  Also update the `register_response_handler` docstring (it says the callback "returns `None`") and
  re-export `PromptState` wherever `InteractionStatus` is exported from `parrot.human`.

### Module 2: Manager verdict and prompt updates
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

### Module 3: Per-delivery sent-card records
- **Path**: `packages/ai-parrot-integrations/src/parrot/integrations/msteams/proactive.py`
- **Responsibility**: address one sent card per delivery.
- **Depends on**: nothing in this spec.
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot-integrations/src/parrot/integrations/msteams/proactive.py  (modifies)
  class SentActivityStore:  # verified: proactive.py:162
      async def set(
          self,
          interaction_id: str,
          conversation_reference: ConversationReference,
          activity_id: str,
          recipient: str,
          delivery_id: Optional[str] = None,
          question: Optional[str] = None,
      ) -> None:
          """Store the sent-activity metadata.

          Always writes ``hitl:teams:sent:{interaction_id}`` (latest send, as today). With
          ``delivery_id`` also writes ``hitl:teams:sent:{interaction_id}:{delivery_id}``. Both carry
          ``question`` when given.
          """

      async def get(self, interaction_id: str, delivery_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
          """Return the record of one delivery, or of the latest send when ``delivery_id`` is None.

          With ``delivery_id`` and no per-delivery record, falls back to the interaction key (records
          written before this feature). Callers compare ``record["recipient"]`` before using it.
          """

      async def delete(self, interaction_id: str, delivery_id: Optional[str] = None) -> None:
          """Delete the per-delivery record when ``delivery_id`` is given, else the interaction key."""
  ```

### Module 4: Resolved card and texts
- **Path**: `packages/ai-parrot-integrations/src/parrot/integrations/msteams/hitl_cards.py`
- **Responsibility**: the card shown after a prompt is closed, and one table of user-facing texts with
  English defaults.
- **Depends on**: Module 1 (`PromptState`).
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot-integrations/src/parrot/integrations/msteams/hitl_cards.py  (modifies)
  DEFAULT_TEXTS: Dict[str, str]
  """English defaults. Keys:
  state_approved, state_rejected, state_completed, state_recorded, state_escalated, state_expired,
  state_cancelled   — headline of the resolved card, one per PromptState value;
  decided_by        — "{respondent}" placeholder; decided_at — "{when}" placeholder;
  disabled          — render_disabled line, "{reason}" placeholder;
  reply_recorded, reply_not_recorded — text replies of the channel;
  submit, approve, reject, confirm, confirm_selection, submit_form, vote, escalate,
  free_text_placeholder — labels of the live card.
  """

  class TeamsCardRenderer:  # verified: hitl_cards.py:83
      def __init__(self, render_reject_button: bool = True, texts: Optional[Dict[str, str]] = None) -> None:  # verified: hitl_cards.py:96
          """``texts`` overrides entries of DEFAULT_TEXTS; unknown keys are ignored."""

      def text(self, key: str) -> str:
          """Return the configured text for ``key``; raises KeyError for a key not in DEFAULT_TEXTS."""

      def render_resolved(
          self,
          interaction_id: str,
          state: PromptState,
          *,
          question: Optional[str] = None,
          respondent: Optional[str] = None,
          decided_at: Optional[datetime] = None,
      ) -> Dict[str, Any]:
          """Render the card for a closed prompt: no actions (``card["actions"] == []``).

          Body, in order: the question (when given, same header style as the live card), the state
          headline, "decided by" (when ``respondent`` is given), the time (when ``decided_at`` is
          given, UTC), and the interaction id in small subtle text.
          """
  ```
  Every Spanish literal of the file is replaced by a `self.text(...)` lookup: `hitl_cards.py:167`
  (`disabled`), `:230` and `:293` (`submit`), `:284` (`free_text_placeholder`), `:317` (`approve`), `:327`
  (`reject`), `:365` (`confirm`), `:397` (`confirm_selection`), `:440` (`submit_form`), `:518` (`vote`). The
  escalate button title at `:129` uses `self.text("escalate")` instead of `escalate.label`.
  `render_disabled` keeps its signature.

### Module 5: Teams channel card updates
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

### Module 6: Documentation
- **Path**: `wiki/integrations/hitl-teams-channel.md`
- **Responsibility**: describe the card states, the per-delivery Redis key, the `texts` setting, and the
  channel hook.
- **Depends on**: Module 5.
- **Interface Skeleton**: none (documentation).

---

## 4. Test Specification

### Unit Tests
| Test | Module | Description |
|---|---|---|
| `test_prompt_state_is_terminal` | Module 1 | RECORDED and ESCALATED are not terminal; the other five are |
| `test_update_interaction_default_is_noop` | Module 1 | a minimal `HumanChannel` subclass returns False and raises nothing |
| `test_receive_response_returns_state_on_first_response` | Module 2 | an accepted approval returns APPROVED, a rejection REJECTED |
| `test_receive_response_returns_recorded_on_partial_consensus` | Module 2 | ALL_REQUIRED with two targets: first vote returns RECORDED |
| `test_receive_response_returns_none_when_ignored` | Module 2 | late, duplicate and unknown-interaction responses return None |
| `test_receive_response_returns_escalated_on_escalate_click` | Module 2 | the escalate sentinel on a policy-bound interaction returns ESCALATED |
| `test_terminal_result_updates_every_delivery` | Module 2 | two targets: after the decision `update_interaction` is awaited once per delivery with the terminal state and the respondent name |
| `test_tier_advance_updates_only_source_tier` | Module 2 | after an advance, only deliveries of the tier left receive ESCALATED |
| `test_cancel_and_timeout_states` | Module 2 | `cancel_pending` gives CANCELLED, a timeout gives EXPIRED |
| `test_update_prompts_swallows_channel_errors` | Module 2 | a channel that raises, a missing channel and a channel mock that is not awaitable do not break the terminal path |
| `test_sent_store_per_delivery_roundtrip` | Module 3 | two deliveries of one interaction are stored and read independently, with `question` |
| `test_sent_store_falls_back_to_interaction_key` | Module 3 | `get(id, delivery_id)` returns the interaction-key record when no per-delivery record exists |
| `test_sent_store_delete_is_per_delivery` | Module 3 | deleting one delivery leaves the other and the interaction key |
| `test_render_resolved_has_no_actions` | Module 4 | every `PromptState` renders with `actions == []` and its headline |
| `test_render_resolved_shows_question_respondent_time` | Module 4 | optional parts appear only when given |
| `test_default_texts_are_english_and_overridable` | Module 4 | live card labels are English; a `texts` override replaces one label; an unknown key raises KeyError |
| `test_on_turn_replaces_clicked_card` | Module 5 | callback returns APPROVED: `update_activity` is called with `reply_to_id`, no text is sent, the per-delivery record is deleted |
| `test_on_turn_ignored_response_leaves_card` | Module 5 | callback returns None: no `update_activity`, the "not recorded" text is sent |
| `test_on_turn_update_failure_falls_back_to_text` | Module 5 | `update_activity` raises: the "recorded" text is sent, no exception escapes |
| `test_on_turn_recorded_keeps_record` | Module 5 | RECORDED updates the card and keeps the per-delivery record |
| `test_on_turn_sets_respondent_name` | Module 5 | `from_property.name` reaches `HumanResponse.metadata` |
| `test_update_interaction_updates_one_delivery` | Module 5 | the card of the given delivery is replaced; a recipient mismatch or missing convref returns False |
| `test_cancel_interaction_recipient_guard` | Module 5 | a record of another recipient is not updated |

### Integration Tests
| Test | Description |
|---|---|
| `test_first_response_closes_all_cards` | manager with a Teams channel (mocked messenger) and two targets: one approves; both cards end with the approved card and no actions |
| `test_second_click_after_decision_is_not_recorded` | a click on the other approver's card after the decision gets the "not recorded" text and no card update |

### Validation Contract

tests:
- packages/ai-parrot/tests/human/test_prompt_updates.py
- packages/ai-parrot/tests/test_human_manager.py
- packages/ai-parrot/tests/human/test_tier_callbacks.py
- packages/ai-parrot-integrations/tests/test_sent_activity_store.py
- packages/ai-parrot-integrations/tests/test_hitl_cards.py
- packages/ai-parrot-integrations/tests/test_teams_channel.py
- packages/ai-parrot-integrations/tests/test_teams_hitl_integration.py
markers: none

### Test Data / Fixtures
```python
# packages/ai-parrot-integrations/tests/test_teams_channel.py — existing helpers to reuse
_make_redis()          # line 55
_make_channel(...)     # line 78
_make_turn_context(...)  # line 165 — extend with reply_to_id and from_property.name

# packages/ai-parrot/tests/test_human_manager.py — existing fixtures (lines 27-58): mock_channel is a
# MagicMock, so `update_interaction` on it is not awaitable; new manager tests set
# `channel.update_interaction = AsyncMock(return_value=True)` explicitly.
```

---

## 5. Acceptance Criteria

- [ ] **AC 1** — After an accepted Approve or Reject click, the clicked card has no actions and shows the
      question, the outcome, the approver's display name and the time; no "recorded" text message is sent.
- [ ] **AC 2** — A click the manager ignores leaves the card unchanged and gets the "not recorded" reply.
- [ ] **AC 3** — With two approvers in a first-response tier, after one decides the other's card shows the
      same outcome with no actions.
- [ ] **AC 4** — After a tier is left, the cards of that tier show the escalated state with no actions; at
      the terminal result they show the final state.
- [ ] **AC 5** — After a timeout, chain exhaustion or cancellation, every card of the interaction shows
      the expired or cancelled state with no actions.
- [ ] **AC 6** — With ALL_REQUIRED and two approvers, the first voter's card shows "vote recorded" with no
      actions and later the final outcome.
- [ ] **AC 7** — A channel that raises, or a recipient with no cached conversation reference, does not
      delay or fail the interaction result: the waiting agent is resolved exactly as today.
- [ ] **AC 8** — All card and reply texts of the Teams HITL path are English by default, and
      `TeamsHitlConfig(texts={...})` overrides any of them.
- [ ] **AC 9** — Existing channels (Telegram, web, CLI, agentd, server factory) need no change and their
      tests pass unmodified.
- [ ] **AC 10** — All tests of the Validation Contract pass; `ruff check` passes on the changed files.
- [ ] **AC 11** — `wiki/integrations/hitl-teams-channel.md` documents the card states, the per-delivery
      key and the `texts` setting (`parrot sdd techwiki check`).
- [ ] No public symbol, file or dependency beyond §3 Interface Skeletons, §6 Edit Sites and §7 External
      Dependencies (the §3 Necessity Ladder holds).

---

## 6. Codebase Contract

### Verified Imports
```python
from parrot.human.channels.base import CancelCallback, HumanChannel, ResponseCallback  # verified: teams.py:59-63
from parrot.human.channels.base import ESCALATE_OPTION_KEY, escalate_option             # verified: hitl_cards.py:46
from parrot.human.models import HumanInteraction, HumanResponse, InteractionType        # verified: teams.py:64
from parrot.human.models import ChoiceOption, HumanInteraction, InteractionType         # verified: hitl_cards.py:47
from parrot.integrations.msteams.hitl_cards import TeamsCardRenderer                    # verified: teams.py:66
from parrot.integrations.msteams.proactive import (                                     # verified: teams.py:67-72
    ConversationReferenceStore, ProactiveDeliveryError, ProactiveMessenger, SentActivityStore,
)
from .channels.base import ESCALATE_OPTION_KEY, HumanChannel                            # verified: manager.py:16
from .models import (...)  # HumanInteraction, HumanResponse, InteractionStatus          # verified: manager.py:30-37
```
`PromptState` is new (Module 1): import it from `parrot.human.models` in `base.py` (under the existing
`TYPE_CHECKING` pattern used for `HumanResponse`), `manager.py`, `hitl_cards.py` and `teams.py`.

### Existing Class Signatures
```python
# packages/ai-parrot/src/parrot/human/channels/base.py
CancelCallback = Callable[[str, str], Awaitable[bool]]                      # line 41
ResponseCallback = Callable[["HumanResponse"], Awaitable[None]]             # line 44
class HumanChannel(ABC):                                                    # line 47
    channel_type: ClassVar[str] = "base"                                    # line 74
    async def is_recipient_identity(self, recipient: str, respondent: str) -> bool   # line 99
    async def send_interaction(self, interaction: HumanInteraction, recipient: str) -> bool        # line 115 (abstract)
    async def send_notification(self, recipient: str, message: str) -> Optional[bool]              # line 134 (abstract)
    async def cancel_interaction(self, interaction_id: str, recipient: str) -> bool                # line 151 (abstract)
    async def register_response_handler(self, callback: ResponseCallback) -> None                  # line 170 (abstract)
    async def register_cancel_handler(self, callback: CancelCallback) -> None                      # line 181 (no-op default)

# packages/ai-parrot/src/parrot/human/models.py
class InteractionStatus(str, Enum):      # line 74: PENDING, DELIVERED, PARTIAL, COMPLETED, TIMEOUT, ESCALATED, CANCELLED
class HumanInteraction(BaseModel):       # line 521; delivery_id: str | None = None (531); question: str (535)
class HumanResponse(BaseModel):          # line 640; delivery_id (654); metadata: Dict[str, Any] (671); extra="forbid"
class InteractionResult(BaseModel):      # line 692; status, responses, consolidated_value, tier_level

# packages/ai-parrot/src/parrot/human/manager.py
class HumanInteractionManager:                                                            # line 62
    def _spawn(self, coro: Coroutine[Any, Any, None]) -> asyncio.Task                     # line 188
    async def _persist_result(self, result: InteractionResult, *, interaction: HumanInteraction,
                              events: list[HitlLifecycleEvent]) -> bool                   # line 411 (returns commit_terminal's result, line 430)
    async def _delivery_records(self, interaction_id: str) -> list[dict[str, Any]]        # line 547
    async def startup(self) -> None                                                       # line 1098 (registers receive_response on every channel)
    async def _dispatch_to_channel(self, interaction: HumanInteraction, channel: str) -> None   # line 1388 (delivery_id per recipient, line 1401)
    async def advance_chain(self, interaction_id: str, cause=..., *, actor_id=None, response=None) -> None  # line 1599
    async def receive_response(self, response: HumanResponse) -> None                     # line 1686
    async def cancel_pending(self, interaction_id: str, reason: str = "user_cancelled") -> bool  # line 1977
    async def _escalate_to_next_tier(self, interaction, channel, cause="timeout", ...) -> None   # line 2257
    async def _finish_chain(self, interaction, *, emit_exhausted, response, actor_id, cause, tier_timed_out,
                            departure_cause=None) -> None                                  # line 2900
    self.channels: dict of name -> HumanChannel (used at line 1396)

# receive_response exits (all `return` today), for the verdict mapping:
#   1694 unknown interaction -> None        1737 late -> None            1749 delivery error -> None
#   1767 escalate sentinel -> ESCALATED     1786 incompatible -> None    1809 escalation intent -> ESCALATED
#   1815 interaction vanished -> None       1828 late -> None            1839 stale tier -> None
#   1862 duplicate -> None                  1892 partial consensus -> RECORDED
#   1927 lost race -> None                  end of method (after 1971) -> _prompt_state_for(interaction, result)

# packages/ai-parrot/src/parrot/human/journal.py
async def deliveries(self, interaction_id: str) -> list[dict[str, Any]]   # line 455; raises HitlAuditUnavailable
# record keys: "attempt" (the delivery_id), "channel", "interaction_id", "recipient", "tier_level"  (lines 703-709)

# packages/ai-parrot-integrations/src/parrot/integrations/msteams/proactive.py
_SENT_PREFIX = "hitl:teams:sent:"                                           # line 158
class SentActivityStore:                                                    # line 162
    def _key(self, interaction_id: str) -> str                              # line 182
    async def set(self, interaction_id, conversation_reference, activity_id, recipient) -> None   # line 185
    async def get(self, interaction_id: str) -> Optional[Dict[str, Any]]    # line 214
    async def delete(self, interaction_id: str) -> None                     # line 239

# packages/ai-parrot-integrations/src/parrot/integrations/msteams/hitl_cards.py
class TeamsCardRenderer:                                                    # line 83
    def __init__(self, render_reject_button: bool = True) -> None           # line 96
    def render(self, interaction, render_reject_button=None) -> Dict[str, Any]          # line 101
    def render_disabled(self, interaction_id: str, reason: str = "expired") -> Dict[str, Any]   # line 143
    def _header_block(self, question: str) -> TextBlock                     # line 211
    def _submit_action(self, interaction_id, delivery_id, title="Enviar", extra_data=None) -> ActionSubmit  # line 226

# packages/ai-parrot-integrations/src/parrot/human/channels/teams.py
_TOMBSTONE_PREFIX = "hitl:result:"                                          # line 74
class TeamsHumanChannel(HumanChannel):                                      # line 77
    self._convref_store, self._sent_store, self._renderer, self._messenger  # lines 125-137
    async def on_turn(self, turn_context: TurnContext) -> None              # line 257
    async def send_interaction(self, interaction, recipient) -> bool        # line 446
    async def cancel_interaction(self, interaction_id, recipient) -> bool   # line 597
class _FakeResolvedUser:                                                    # line 704
class TeamsHitlConfig(BaseModel):                                           # line 736
async def setup_teams_hitl(app, manager, config, channel_name="teams") -> TeamsHumanChannel   # line 843
```

### Integration Points
| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| `_update_prompts` | `HitlEventJournal.deliveries` | `self._delivery_records(interaction_id)` | `manager.py:547` |
| `_update_prompts` | registered channels | `self.channels.get(record["channel"])` | `manager.py:1396` |
| prompt update at terminal | `_persist_result` | `self._spawn(...)` when the claim is won | `manager.py:411`, `manager.py:188` |
| `TeamsHumanChannel.update_interaction` | `SentActivityStore.get` | `self._sent_store` | `teams.py:128` |
| `_replace_card` | `ProactiveMessenger.send` | `self._messenger.send(_FakeResolvedUser(...), callback)` | `teams.py:658` |
| in-turn update | Bot Framework | `turn_context.update_activity(Activity(id=..., type=message, attachments=[...]))` | `teams.py:642-648` |

### Does NOT Exist (Anti-Hallucination)
- ~~`HitlCardRenderer`~~ — the issue's name; the class is `TeamsCardRenderer`.
- ~~`PromptState`~~, ~~`HumanChannel.update_interaction`~~, ~~`TeamsCardRenderer.render_resolved`~~,
  ~~`DEFAULT_TEXTS`~~ — do not exist yet; this spec adds them.
- ~~`activity.reply_to_id` usage~~ — not read anywhere under `packages/*/src`.
- ~~`HumanResponse.respondent_name`~~ — no such field; the model forbids extra fields. Use `metadata`.
- ~~`HumanInteractionManager` calling `cancel_interaction`~~ — the manager never calls it.
- ~~A return value from `receive_response` / `advance_chain`~~ — both return `None` today.
- ~~`InteractionStatus.APPROVED` / `REJECTED` / `RESOLVED`~~ — do not exist.
- ~~A multi-subscriber event bus on the manager~~ — `on_event` is one optional constructor callback.
- ~~`Action.Execute` / `adaptiveCard/action` handling in the HITL channel~~ — `on_turn` drops every
  non-message activity; invoke handling exists only in `integrations/msagentsdk/agent.py`.
- ~~A locale, i18n or gettext mechanism in the HITL packages~~ — none.
- ~~`SentActivityStore` listing by interaction~~ — there is no index or scan; this spec does not add one
  (the manager supplies each delivery id).
- ~~`packages/ai-parrot-integrations/tests/test_sent_activity_store.py`~~,
  ~~`packages/ai-parrot/tests/human/test_prompt_updates.py`~~ — new test files.

### Edit Sites (Blueprint Anchors)

Verified against: `3c6de9d7d9` (source files unchanged on `dev` up to `bcf799ab13`).

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/human/models.py` | MODIFY | `class InteractionStatus(str, Enum):` | `models.py:74` | 1 |
| `packages/ai-parrot/src/parrot/human/channels/base.py` | MODIFY | `ResponseCallback = Callable[["HumanResponse"], Awaitable[None]]` | `base.py:44` | 1 |
| `packages/ai-parrot/src/parrot/human/channels/base.py` | MODIFY | `    async def register_cancel_handler(` | `base.py:181` | 1 |
| `packages/ai-parrot/src/parrot/human/manager.py` | MODIFY | `    async def receive_response(self, response: HumanResponse) -> None:` | `manager.py:1686` | 1 |
| `packages/ai-parrot/src/parrot/human/manager.py` | MODIFY | `    async def _persist_result(` | `manager.py:411` | 1 |
| `packages/ai-parrot/src/parrot/human/manager.py` | MODIFY | `        if timeout_task and not timeout_task.done() and timeout_task is not asyncio.current_task():` | `manager.py:2511` | 1 |
| `packages/ai-parrot/src/parrot/human/manager.py` | MODIFY | `                "Tier %d (%s) is off-hours for interaction %s; skipping.",` (the call goes after the `interaction = after` that follows its `commit_progress`, `manager.py:2413`) | `manager.py:2348` | 1 |
| `packages/ai-parrot-integrations/src/parrot/integrations/msteams/proactive.py` | MODIFY | `    def _key(self, interaction_id: str) -> str:` | `proactive.py:182` | 1 |
| `packages/ai-parrot-integrations/src/parrot/integrations/msteams/hitl_cards.py` | MODIFY | `    def __init__(self, render_reject_button: bool = True) -> None:` | `hitl_cards.py:96` | 1 |
| `packages/ai-parrot-integrations/src/parrot/integrations/msteams/hitl_cards.py` | MODIFY | `    def render_disabled(` | `hitl_cards.py:143` | 1 |
| `packages/ai-parrot-integrations/src/parrot/human/channels/teams.py` | MODIFY | `    async def on_turn(self, turn_context: TurnContext) -> None:` | `teams.py:257` | 1 |
| `packages/ai-parrot-integrations/src/parrot/human/channels/teams.py` | MODIFY | `                await self._sent_store.set(` | `teams.py:517` | 1 |
| `packages/ai-parrot-integrations/src/parrot/human/channels/teams.py` | MODIFY | `        disabled_card = self._renderer.render_disabled(` | `teams.py:637` | 1 |
| `packages/ai-parrot-integrations/src/parrot/human/channels/teams.py` | MODIFY | `        self._renderer = TeamsCardRenderer(` | `teams.py:129` | 1 |
| `packages/ai-parrot-integrations/src/parrot/human/channels/teams.py` | MODIFY | `    convref_ttl: int = Field(` | `teams.py:809` | 1 |
| `packages/ai-parrot-integrations/tests/test_teams_channel.py` | MODIFY | `def _make_turn_context(` | `test_teams_channel.py:165` | 1 |
| `packages/ai-parrot-integrations/tests/test_hitl_cards.py` | MODIFY | `def test_disabled_card_variant` | `test_hitl_cards.py:233` | 1 |
| `packages/ai-parrot-integrations/tests/test_teams_hitl_integration.py` | MODIFY | `def test_late_reply_after_expiry_acks` | `test_teams_hitl_integration.py:260` | 1 |
| `wiki/integrations/hitl-teams-channel.md` | MODIFY | `- `hitl:teams:sent:{interaction_id}` — sent-activity map (for cancel/update).` | `hitl-teams-channel.md:72` | 1 |
| `packages/ai-parrot/tests/human/test_prompt_updates.py` | CREATE | — | — | — |
| `packages/ai-parrot-integrations/tests/test_sent_activity_store.py` | CREATE | — | — | — |

---

## 7. Implementation Notes & Constraints

### Patterns to Follow
- Optional channel hooks are non-abstract methods with a no-op default (`register_cancel_handler`).
- Proactive card replacement follows `cancel_interaction`: check the cached conversation reference first,
  never bootstrap a conversation for an update, wrap `update_activity` in `try/except`, log and continue.
- Manager side effects after a terminal claim run detached through `self._spawn`, so they cannot delay the
  waiting agent and are drained on `close()`.
- Channel state lives only in Redis (cross-worker); no in-memory map of sent cards.
- `HumanResponse.respondent` stays the Bot Framework validated AAD object id. The display name is
  presentation only and travels in `metadata`.
- Google-style docstrings, strict type hints, `self.logger`, no `print`.

### Known Risks / Gotchas
- **`manager.py` is the hottest HITL file** (23 commits on 2026-12-02..04, FEAT-940 and FEAT-951). The
  `receive_response` change is return values only; do not reorder or merge its exits.
- **`_persist_result` has eight callers.** The spawn must happen only when `commit_terminal` returned
  `True`, and must not change the returned value.
- **Manager test doubles.** `mock_channel` in `test_human_manager.py` is a `MagicMock`: awaiting its
  `update_interaction` raises `TypeError`. `_update_prompts` must catch every exception per delivery, or
  existing tests break.
- **An exception in `on_turn` reaches `HitlCloudAdapter.on_error`**, which posts an error message to the
  approver. The in-turn `update_activity` must be inside `try/except`.
- **Escalate click overtaken by a decision.** `advance_chain` returns nothing, so `receive_response`
  returns ESCALATED even when the advance was overtaken. The channel therefore does not touch the card
  for a non-terminal verdict when the per-delivery record is already gone (a terminal update deleted it).
- **Existing tests assert one `send_activity` per turn** and loosely match Spanish or English fragments
  (`test_hitl_cards.py:245` accepts "timeout", "expirado" or "expir"). They change with this feature.
- **Records written before deployment** have only the interaction key and no `question`; the fallback in
  `SentActivityStore.get` and the optional `question` cover them.
- **Unverified platform behaviour.** That `update_activity` on `reply_to_id` works in a personal chat and
  that `from_property.name` is populated on a card submit are Bot Framework behaviours not exercised by
  current code (see §8).
- **English defaults change what current approvers see.** A deployment that wants Spanish must set
  `TeamsHitlConfig.texts`; say so in the documentation page.

### External Dependencies
None. `botbuilder` (`Activity`, `ActivityTypes`, `CardFactory`, `TurnContext`) is already imported by
`teams.py`.

### Known Shortcuts

| Module | Shortcut | Limit | Upgrade when |
|---|---|---|---|
| M2 | card updates are detached and best-effort, with no retry | an update lost to a transport error leaves a card with live buttons; the click is still rejected server-side | lost updates are reported in production |
| M2 | the legacy non-policy escalation (`_escalate`) does not withdraw the primary target's card | that card stays live until the terminal result | policy-less escalation is used with Teams |
| M5 | texts are set in code through `TeamsHitlConfig.texts`, one language per bot | no per-recipient language | a second language must be served per recipient |

---

## Consequences

<!-- decision-audit: input_digest=sha256:8a50e8aeb623d8dc7f280abd60a83ebac9564b5f6891774ecd513c69c37ff5d4 evaluation_digest=sha256:e8ea99ea5da0ceb9885c07cbc1318cdc9327023ac99099f96bea9b94e2d0110c rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- `SPEC_BLOCK_MISSING`; path: /tmp/claude-1000/s/204836622500/scratchpad/dev-clone/sdd/specs/hitl-update-adaptive-cards.spec.md; message: no fenced yaml block under '## Decisions'

Coverage:
- Subsystems: bots, clients, config, flows, integrations, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, skills, tools
- Unmapped tags: adaptive-cards, escalation, hitl, msteams
- Targets resolved: 0/0
- Impact complete: true
- Inventory complete: true
- Omitted ids: not recorded

```json
{
  "coverage": {
    "impact_complete": true,
    "inventory_complete": true,
    "omitted_ids": [],
    "subsystems": [
      "bots",
      "clients",
      "config",
      "flows",
      "integrations",
      "knowledge-graphindex",
      "knowledge-pageindex",
      "knowledge-wiki",
      "memory",
      "outputs",
      "skills",
      "tools"
    ],
    "targets_resolved": 0,
    "targets_total": 0,
    "unmapped_tags": [
      "adaptive-cards",
      "escalation",
      "hitl",
      "msteams"
    ]
  },
  "diagnostics": [
    {
      "code": "SPEC_BLOCK_MISSING",
      "decision_id": null,
      "message": "no fenced yaml block under '## Decisions'",
      "path": "/tmp/claude-1000/s/204836622500/scratchpad/dev-clone/sdd/specs/hitl-update-adaptive-cards.spec.md"
    }
  ],
  "evaluation_digest": "sha256:e8ea99ea5da0ceb9885c07cbc1318cdc9327023ac99099f96bea9b94e2d0110c",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:8a50e8aeb623d8dc7f280abd60a83ebac9564b5f6891774ecd513c69c37ff5d4",
  "snapshot": {
    "approvals_digest": "6e5b5a5fb07d04ec7e7cdbf3afac1a634711ea195aa4061a8261bcf61b19992f",
    "config_digest": "sha256:a6bce9c0800713c30eaa78146ad0c06399f6ec0e9b083129e494abb6fd073343",
    "inventory": {
      "adr:doc:171b17ccd26bdbd2d71040746b22371a335d364d": "b22c79daae2a187f2091ea23449825e8769e2c07",
      "adr:doc:34394c36f5bf140678b8e17d43c3628e3d2c1440": "3fa15352d0e9ed972bd5de7ac1fd60e06906e60b",
      "adr:doc:666d8f740c695673063f76777db7b7b0e9d95a2e": "47f1bebe56724843f6c0981f67bbba72917b4b0b",
      "adr:doc:87781d348dff80cbfb25c253989a8940badd08d1": "49458f64f4bb614a9ff42750b53d9caa806f81a0",
      "adr:doc:89e808b78adee5c727e047ac239817bfd29e5cfe": "9feeb90ec52cb53395d978a3b946323a7b9072ab",
      "adr:doc:96dabb33251cd210186d7ab5c456ded102a4b025": "b537050f62f77a85b651af8c2595f4dc7fd4cebe",
      "adr:doc:c3c29b415ba46e730ee37c6fc520914a1905d022": "0cd9cc9f082b9d988da023e3886d310f8eed8eae",
      "adr:doc:c6b0e17a26d4b1ae2be8569a33db9a3aeedc0fbd": "804496ec336c99570df5502580ff980a38f56bfc",
      "adr:doc:e7c5ae770b06db3b35cdd4cba93001a58bfa7bef": "394f4656c71618a256427d81350fdc32335fa791"
    },
    "rules_version": 1,
    "structural_revision": "sha256:b11fe8e33d80455017c18de7c66615b790b28eae29c88d3cc6defc398db393fb",
    "taxonomy_digest": "27e82ce95be2f39f18b60533117a3fe30f38b4a95c87fb24c1911ecf4d2e4bda"
  },
  "status": "pass"
}
```

## 8. Open Questions

- [x] Should this feature cover the whole issue or only the clicked card? — *Resolved in proposal*: Whole
  issue — clicked card, other recipients' cards, earlier tiers, and timeout / exhausted / cancelled.
- [x] What should the default language of the card and reply texts be? — *Resolved in proposal*: English,
  overridable in the Teams HITL config.
- [x] How should the manager tell channels to update cards? — *Resolved in proposal*: a direct, optional
  `HumanChannel` hook called by the manager.
- [x] With consensus modes other than first-response, what does a voter's card show after an accepted
  vote? — *Resolved in proposal*: a "vote recorded" card with no buttons, replaced by the final outcome
  later.
- [ ] Does `update_activity` on `reply_to_id` behave as expected in the dev Teams tenant (personal chat),
  and is `from_property.name` populated on a card submit? — *Owner: Jesus Lara / jelitox* (needs the dev
  bot). Does not block implementation: the fallback text reply and the respondent-id fallback cover a
  negative answer.
- [ ] Should the "recorded" text reply be dropped entirely when the card was updated, as specified here,
  or kept as an extra confirmation? — *Owner: Jesus Lara*. Specified as dropped, following the proposal on
  issue #2305; decide after trying it with the dev bot.

---

## 9. Design Research Cross-Check

> Model: — · Status: skipped (the proposal's status is `review`, not `accepted`)

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

Summary: **0** confirmed · **0** rejected · **0** escalated.

---

## 10. Documentation

- **Policy**: `required`
- **Pages**:
  - `wiki/integrations/hitl-teams-channel.md` — update: card states after a response, escalation, timeout
    and cancellation; the per-delivery Redis key; the `texts` setting and how to keep Spanish; the
    `HumanChannel.update_interaction` hook for other channels.
- **API modules** (informational):
  - `parrot.human.channels.base`
  - `parrot.human.manager`
  - `parrot.integrations.msteams.hitl_cards`
  - `parrot.integrations.msteams.proactive`

---

## Worktree Strategy

- **Isolation**: one feature worktree for the spec; each task gets its own sub-worktree inside it.
- **Module dependency graph**:
  - M2 → M1 (uses `PromptState` and `HumanChannel.update_interaction`)
  - M4 → M1 (`render_resolved` takes a `PromptState`)
  - M5 → M1, M3, M4 (implements the hook; calls the new `SentActivityStore` arguments and `render_resolved`)
  - M6 → M5 (documents the final behaviour)
  - M3 has no dependency. M2, M3 and M4 can run concurrently once M1 is done.
- **Shared files**: none. Each source file belongs to one module (`models.py` and `base.py` to M1,
  `manager.py` to M2, `proactive.py` to M3, `hitl_cards.py` to M4, `teams.py` to M5), and each test file to
  one module.
- **Exclusive resources**: none (no lockfile, migration or extension rebuild).
- **Cross-feature dependencies**: none. FEAT-940 and FEAT-951 are merged in `dev`.

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-08 | Jesus Lara (with Claude Code) | Initial draft from the FEAT-993 proposal |
