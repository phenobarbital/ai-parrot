---
id: FC-007
query_id: Q017
type: read
intent: "Manager: response acceptance (return value), duplicate/late handling, and what it tells channels on resolve/escalate/timeout/cancel"
executed_at: 2026-12-08T17:08:00Z
duration_ms: 0
parent_id: null
depth: 0
---

# FC-007 — receive_response returns None on every path; the manager talks to channels only via send_interaction / send_notification

## Summary

`HumanInteractionManager.receive_response(response) -> None` has many silent exits: unknown interaction, late (result exists), delivery error (wrong recipient/unknown delivery), escalate sentinel → `advance_chain`, incompatible type, escalation intent, stale tier, duplicate respondent/delivery, partial consensus (`PARTIAL`), and lost race (`not won`). Only the final fall-through is a terminal acceptance (result persisted, future resolved or rehydration triggered, `hitl.tier.decided` emitted for APPROVAL). The caller cannot distinguish these. `_dispatch_to_channel` sends one independently journaled delivery per `target_humans` entry, each with a fresh `delivery_id` on a snapshot of the same `interaction_id`. `cancel_pending` and the tier-advance path emit events but never call back into the channel to withdraw cards.

## Citations

- path: `packages/ai-parrot/src/parrot/human/manager.py`
  lines: 1686-1694
  symbol: `HumanInteractionManager.receive_response`
  excerpt: |
    async def receive_response(self, response: HumanResponse) -> None:
        """Record an authenticated submission before classification and consensus."""
        interaction = await self._load_interaction(response.interaction_id)
        if interaction is None:
            ...
            return

- path: `packages/ai-parrot/src/parrot/human/manager.py`
  lines: 1726-1749
  symbol: `HumanInteractionManager.receive_response`
  excerpt: |
    if await self.get_result(interaction.interaction_id) is not None:
        await self._append_ignored_response(
            ...
            reason="late",
        )
        await self._reconcile_local_waiter(interaction.interaction_id)
        return

    if delivery_error is not None:
        await self._append_ignored_response(

- path: `packages/ai-parrot/src/parrot/human/manager.py`
  lines: 1756-1767
  symbol: `HumanInteractionManager.receive_response`
  excerpt: |
    if interaction.policy is not None and isinstance(response.value, str) and response.value == ESCALATE_OPTION_KEY:
        ...
        await self.advance_chain(
            response.interaction_id,
            cause="reject",
            actor_id=response.respondent,
            response=response,
        )
        return

- path: `packages/ai-parrot/src/parrot/human/manager.py`
  lines: 1841-1862
  symbol: `HumanInteractionManager.receive_response`
  excerpt: |
    acc = await self._load_responses(interaction.interaction_id)
    duplicate = any(
        item.respondent == response.respondent
        or (response.delivery_id is not None and item.delivery_id == response.delivery_id)
        for item in acc
    )
    if duplicate:
        ...
        return

- path: `packages/ai-parrot/src/parrot/human/manager.py`
  lines: 1879-1900
  symbol: `HumanInteractionManager.receive_response`
  excerpt: |
    if not reached:
        before = interaction.model_copy(deep=True)
        after = interaction.model_copy(deep=True, update={"status": InteractionStatus.PARTIAL})
        ...
        return

    result = InteractionResult(
        interaction_id=interaction.interaction_id,
        status=InteractionStatus.COMPLETED,

- path: `packages/ai-parrot/src/parrot/human/manager.py`
  lines: 1954-1971
  symbol: `HumanInteractionManager.receive_response`
  excerpt: |
    if approved is not None:
        await self._emit(
            "hitl.tier.decided",
            HitlTierEvent(
                kind="approved" if approved else "rejected",
                ...
                respondent=response.respondent,
                value=approved,
    ...
    self._spawn(self._notify_originator(interaction, self._build_user_decision_message(interaction, approved)))

- path: `packages/ai-parrot/src/parrot/human/manager.py`
  lines: 1400-1422
  symbol: `HumanInteractionManager._dispatch_to_channel`
  excerpt: |
    for human_id in interaction.target_humans:
        delivery_id = str(uuid4())
        state_before = interaction.model_copy(deep=True)
        delivery_snapshot = state_before.model_copy(
            deep=True,
            update={"channel": channel, "delivery_id": delivery_id},
        )
        ...
                delivered = bool(await channel_impl.send_interaction(delivery_snapshot, human_id))

- path: `packages/ai-parrot/src/parrot/human/manager.py`
  lines: 1977-1981
  symbol: `HumanInteractionManager.cancel_pending`
  excerpt: |
    async def cancel_pending(
        self,
        interaction_id: str,
        reason: str = "user_cancelled",
    ) -> bool:

- path: `packages/ai-parrot/src/parrot/human/manager.py`
  lines: 2049-2061
  symbol: `HumanInteractionManager.cancel_pending`
  excerpt: |
    event = HitlTierEvent(
        kind="cancelled",
        interaction_id=interaction_id,
        ...
        action_metadata={"reason": reason},
    )
    await self._emit("hitl.interaction.cancelled", event, interaction=interaction)
    return True

- path: `packages/ai-parrot/src/parrot/human/manager.py`
  lines: 2473-2483
  symbol: `HumanInteractionManager._escalate_to_next_tier`
  excerpt: |
    after_updates: dict[str, Any] = {
        "current_tier_level": next_level,
        "status": InteractionStatus.ESCALATED,
    }
    if next_tier.action_type == EscalationActionType.INTERACT:
        after_updates.update(
            target_humans=next_tier.target_humans,
            timeout=next_tier.timeout,
            channel=next_tier.channel_type or channel,
        )

- path: `packages/ai-parrot/src/parrot/human/manager.py`
  lines: 1098-1102
  symbol: `HumanInteractionManager.startup`
  excerpt: |
    async def startup(self) -> None:
        ...
            await channel.register_response_handler(self.receive_response)
            await channel.register_cancel_handler(self.cancel_pending)

## Notes

- On tier advance `interaction.target_humans` is REPLACED by the next tier's targets (line 2479): the previous tier's recipients are no longer on the interaction. They survive only in the journal's delivery records — `_delivery_records(interaction_id)` is defined at `manager.py:547` and `delivery_id_for(interaction_id, recipient)` at `manager.py:720` (bodies not read; depth budget).
- The next tier may use a different channel (`next_tier.channel_type or channel`), so "withdraw previous tier" must address the channel each delivery went through, not the current one.
- Timeout / exhaustion go through `_finish_chain` (line 2900) → `_run_timeout_effects` (line 2966), which emit `hitl.tier.advanced` / `hitl.chain.exhausted` (lines 2975, 2987); no channel call there either (no `cancel_interaction` in the file, FC-005).
- With a non-FIRST_RESPONSE consensus mode an accepted vote can leave the interaction `PARTIAL` (line 1881): "accepted" ≠ "resolved"; a per-recipient card update must distinguish "your vote was recorded" from "the request is decided".
- An accept/ignore verdict for the channel would have to be threaded through all the return points above (or derived by the channel from `get_result` + journal).
