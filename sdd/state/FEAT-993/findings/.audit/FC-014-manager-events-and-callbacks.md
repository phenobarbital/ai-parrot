---
id: FC-014
query_id: Q024
type: grep
intent: "Tier events / callbacks emitted by the manager (FEAT-940/951) that a channel could subscribe to for resolve/withdraw"
executed_at: 2026-12-08T17:14:00Z
duration_ms: 0
parent_id: null
depth: 0
---

# FC-014 — The manager already emits every outcome as an event, but to one manager-wide subscriber and per-tier callbacks, not to channels

## Summary

`HitlTierEvent.kind` covers entered / approved / rejected / escalated / timeout / advanced / action_executed / action_failed / exhausted / cancelled and carries `interaction_id`, `tier_level`, `respondent`, `value`, `question`, `timestamp`. `HumanInteractionManager._emit(event_name, payload, interaction)` delivers to a single optional `on_event` constructor callback and to a tier/policy `TierCallback` (`tier.on_event` / `policy.on_event`). Emission points exist for `hitl.tier.decided`, `hitl.tier.advanced`, `hitl.tier.entered`, `hitl.chain.exhausted`, `hitl.interaction.cancelled`. Channels are not subscribers; there is no multi-subscriber registry.

## Citations

- path: `packages/ai-parrot/src/parrot/human/events.py`
  lines: 145-156
  symbol: `TierEventKind`
  excerpt: |
    TierEventKind = Literal[
        "entered",
        "approved",
        "rejected",
        "escalated",
        "timeout",
        "advanced",
        "action_executed",
        "action_failed",
        "exhausted",

- path: `packages/ai-parrot/src/parrot/human/events.py`
  lines: 159-184
  symbol: `HitlTierEvent`
  excerpt: |
    class HitlTierEvent(BaseModel):
        ...
        kind: TierEventKind
        interaction_id: str
        policy_id: Optional[str] = None
        tier_level: int = 0
        ...
        respondent: Optional[str] = None
        value: Any = None

- path: `packages/ai-parrot/src/parrot/human/manager.py`
  lines: 159-186
  symbol: `HumanInteractionManager._emit`
  excerpt: |
    async def _emit(
        self,
        event_name: str,
        payload: Any,
        interaction: Optional[HumanInteraction] = None,
    ) -> None:
        ...
        if self._on_event is not None:
            try:
                await self._on_event(event_name, payload)

- path: `packages/ai-parrot/src/parrot/human/manager.py`
  lines: 89-107
  symbol: `HumanInteractionManager.__init__`
  excerpt: |
    on_event: Optional[Callable[[str, Any], Awaitable[None]]] = None,
    ...
    self.channels: Dict[str, HumanChannel] = channels or {}
    ...
    self._on_event: Optional[Callable[[str, Any], Awaitable[None]]] = on_event

- path: `packages/ai-parrot/src/parrot/human/manager.py`
  lines: 132-136
  symbol: `HumanInteractionManager.register_policy`
  excerpt: |
    if tier.on_event is not None:
        self._tier_callbacks[(policy_id, tier.level)] = tier.on_event
    ...
    if policy.on_event is not None:
        self._policy_callbacks[policy_id] = policy.on_event

- path: `packages/ai-parrot/src/parrot/human/manager.py`
  lines: 2514-2535
  symbol: `HumanInteractionManager._escalate_to_next_tier`
  excerpt: |
    await self._emit(
        "hitl.tier.advanced",
        HitlTierAdvancedEvent(
            interaction_id=interaction.interaction_id,
            policy_id=interaction.policy_id,
            from_level=source_level,
            to_level=next_level,
            cause=cause,
        ),

## Notes

- Emission line numbers in `manager.py` (event name on that line): 880 `hitl.tier.entered`, 1267 `hitl.chain.exhausted`, 1956 `hitl.tier.decided`, 2415 / 2515 / 2975 `hitl.tier.advanced`, 2527 `hitl.tier.entered`, 2987 `hitl.chain.exhausted`, 2060 `hitl.interaction.cancelled`.
- `hitl.tier.decided` is emitted only for APPROVAL interactions with a boolean consolidated value (`manager.py:1945-1970`); FREE_TEXT / CHOICE / FORM completions emit no tier event — an event-driven card update would miss them.
- A tier callback runs detached (`self._spawn`, line 186) and "never interrupts the interaction lifecycle" — a suitable failure mode for best-effort card updates, but `on_event` is a single slot that applications (and FEAT-951 audit) may already occupy.
- Two design routes follow: (a) the manager calls a channel method directly at the outcome points; (b) channels subscribe to events. (a) matches how `send_interaction`/`send_notification` are driven today.
- [cross-lane: type=wiki_query, intent=who consumes HumanInteractionManager on_event today (hitl-audit subscriber, FEAT-951) and whether a multi-subscriber bus is planned]
