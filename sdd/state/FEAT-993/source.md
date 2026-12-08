---
kind: inline
jira_key: null
fetched_at: 2026-12-08T16:52:44Z
summary_oneline: "Update HITL Adaptive Cards in Teams after they are sent (disable buttons, show the outcome) via update_activity — GitHub issue #2305"
---

# Source — /sdd-proposal hitl-update-adaptive-cards

## Inline request (verbatim)

based on this issue: `https://github.com/phenobarbital/ai-parrot/issues/2305` we need a way when an adaptive card is sent to an user, do some changes as "disable buttons", updating the adaptive card, etc, one way is using the `turn_context.update_activity()` like this:

```python
from botbuilder.core import CardFactory, TurnContext
from botbuilder.schema import Activity, ActivityTypes


async def actualizar_tarjeta(
    turn_context: TurnContext,
    original_activity_id: str,
):
    card = {
        "$schema": "http://adaptivecards.io/schemas/adaptive-card.json",
        "type": "AdaptiveCard",
        "version": "1.4",
        "body": [
            {
                "type": "TextBlock",
                "text": "✅ Respuesta registrada",
                "wrap": True,
            }
        ],
        "actions": [],
    }

    replacement = Activity(
        type=ActivityTypes.message,
        id=original_activity_id,
        attachments=[CardFactory.adaptive_card(card)],
    )

    await turn_context.update_activity(replacement)
```

(documentation: https://learn.microsoft.com/en-us/python/api/botbuilder-core/botbuilder.core.botframeworkadapter?view=botbuilder-py-latest)
where `original_activity_id` need to be the ID of the message with the original adaptive card:

```python
response = await turn_context.send_activity(original_activity)
original_activity_id = response.id  # Guardarlo junto al conversation.id
```

(documentation of send and receive message: https://learn.microsoft.com/en-us/microsoftteams/platform/bots/build-conversational-capability?tabs=dotnet-v2-1%2Capp-manifest-v112-or-later&pivots=teams-sdk-csharp)

## GitHub issue #2305 (fetched 2026-12-08T16:52:44Z)

**Title**: Teams HITL: update the Adaptive Card after a decision (disable buttons, show outcome, sync other approvers)
**State**: OPEN · **Author**: jelitox · **Created**: 2026-12-07T23:20:44Z · **Labels**: bug, enhancement

### Body

## Summary

When an approver answers a HITL Adaptive Card in Microsoft Teams, the card is not updated: the Approve / Reject (and Escalate) buttons stay active and the card does not show the outcome. Other approvers of the same tier also keep a live card after someone else has decided.

Found while testing a tiered approval policy (`EscalationTier.interact` → Teams) with `HumanApprovalTool` (`WaitStrategy.SUSPEND`), on `dev` @ `fd98012dfd`.

## Current behavior

- `TeamsHumanChannel.on_turn` turns the click into a `HumanResponse` and calls the response callback, but never updates the clicked activity. The card looks exactly as before the decision.
- A second click is discarded (no duplicate decision), and the bot replies with a hard-coded Spanish text: "Esta solicitud ya ha vencido o fue resuelta. No se registrará esta respuesta." (`human/channels/teams.py` ~L330; similar text at ~L364).
- `cancel_interaction()` can swap a card for a disabled one, but:
  - it is only used for cancellation, not for a resolved interaction;
  - `HitlCardRenderer.render_disabled()` only says "Esta solicitud ha expirado o fue retirada (…)", so it cannot show "Approved by X";
  - it is hard-coded in Spanish.
- `SentActivityStore` keeps one sent activity per `interaction_id` (`hitl:teams:sent:{interaction_id}`). With several approvers in a tier, there is no record of the other recipients' cards, so they cannot be updated or withdrawn when one approver decides (the first-response-wins case).

## Expected behavior

1. After a response is accepted, the clicked card is replaced (`update_activity` on the card's activity, `turn_context.activity.reply_to_id`) by a **resolved** variant:
   - no actions;
   - the outcome (Approved / Rejected / Escalated);
   - who decided and when;
   - the original question kept for context.
2. The cards of the other recipients of the same interaction (same tier and earlier tiers still showing) are updated to the same resolved state, e.g. "Approved by X", or "No longer needed" for tiers that timed out.
3. Once an interaction times out or is exhausted, its cards switch to an expired variant instead of staying clickable.
4. Card and reply texts are in English by default (or come from a locale or template), not hard-coded in Spanish.

## Suggested changes

- `HitlCardRenderer.render_resolved(interaction, outcome, respondent_display, decided_at)`, plus English defaults for `render_disabled`.
- `SentActivityStore`: store the activity per recipient (for example `hitl:teams:sent:{interaction_id}:{recipient}`, or a hash), so every sent card can be updated.
- `TeamsHumanChannel`:
  - after `_response_callback` succeeds, update the clicked card;
  - add a `resolve_interaction(interaction_id, outcome, respondent)` that updates every stored card for that interaction.
- `HumanInteractionManager`: call the channel's resolve/withdraw on `approved` / `rejected` / `exhausted` / `cancelled`, for every recipient that received a card.

## Impact

Finance approvers can't tell from Teams whether a billing approval is still pending or already decided, and in multi-approver tiers they keep seeing live buttons for requests a colleague already handled.


### Comments

#### jelitox — 2026-12-08T01:48:57Z

Thanks for the context, @phenobarbital. Agreed that a card already rendered in Teams can't run any logic of its own. A message the bot sent can still be replaced from the backend through `update_activity()` if we keep its activity id, and the channel already does most of that work. Proposal below. Please confirm the approach before I open a PR.

### What the code does today (`packages/ai-parrot-integrations/src/parrot/human/channels/teams.py`)

- `send_interaction` already stores the sent activity id and conversation reference per interaction in `_sent_store` (L509–522).
- `cancel_interaction` (L597–679) already replaces the card through `turn_context.update_activity(...)` with `render_disabled(...)` (`integrations/msteams/hitl_cards.py:143`). Nothing in `src` calls it today.
- When the approver clicks, `on_turn` (L257–368) forwards the `HumanResponse` and replies with a separate "Respuesta registrada." message. The original card keeps its buttons enabled.
- That submit turn carries `activity.reply_to_id`, the id of the card that was clicked, on a live `TurnContext`. The card can be replaced in that same turn, without the proactive path or the convref cache.

### Proposal A: replace the card through `update_activity` (recommended)

1. **On a decision (approve/reject):** if the manager accepted the response, `on_turn` replaces the card at `reply_to_id` with a resolved version: the original summary, the outcome ("✅ Approved by X · timestamp" or "❌ Rejected · reason") and no actions. That card replaces the "Respuesta registrada." message. The `_sent_store` record is removed afterwards.
   - The response callback has to return whether it accepted the response. Today its return value is ignored. Without that, a click from someone other than the recipient, or a late click, would close the card.
2. **On the other tier outcomes:** generalize `cancel_interaction(interaction_id, recipient, reason=...)` and have the manager call it for the previous tier on `escalated`, on `timeout`, when all tiers are exhausted, and on `cancelled`. Today the previous tier's card stays live after an escalation.
3. **Card texts:** the disabled/ack texts are hard-coded in Spanish. They should be configurable, at least their language.

Clicking the card is not what invalidates the request. That has to stay server-side through the existing tombstone. I'll add a test that a second click after a decision is rejected.

### Alternatives considered

- **B. `Action.Execute` (Universal Actions):** the bot answers the `adaptiveCard/action` invoke with the new card, and Teams swaps it immediately. It also allows a different card per user through `refresh`. It needs invoke handling in `on_turn`, which today only processes message activities, plus Adaptive Cards 1.4 and a fast invoke response. Worth it once a tier has several approvers. For one approver per tier, A is enough.
- **C. Delete the card and send a new one:** this leaves two messages and loses the context in the approver's chat. It adds nothing over A.

If A is fine with you, I'll open a PR on `dev` with tests and validate it end to end with our dev bot.


