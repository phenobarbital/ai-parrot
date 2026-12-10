---
id: FC-012
query_id: Q022
type: read
intent: "hitl_adapter: how proactive turns (continue_conversation) are created for card updates outside a user turn"
executed_at: 2026-12-08T17:11:00Z
duration_ms: 0
parent_id: null
depth: 0
---

# FC-012 — HitlCloudAdapter is a plain CloudAdapter; proactive turns come from ProactiveMessenger; bootstrap wires teams lazily

## Summary

`HitlCloudAdapter(CloudAdapter)` only configures authentication for the dedicated HITL bot identity and an `on_error` handler (English text); it adds nothing for updates. Proactive turns for sends and updates are created by `ProactiveMessenger._warm_send` via `adapter.continue_conversation(ref, callback, app_id)` (FC-003). `setup_hitl_policy` (core `human/bootstrap.py`) registers the Teams channel on the manager when any tier has `channel_type == "teams"`, via `setup_teams_hitl(app, manager, config, "teams")` followed by `manager.startup()`, which registers `receive_response` / `cancel_pending` on the channel (FC-007).

## Citations

- path: `packages/ai-parrot-integrations/src/parrot/integrations/msteams/hitl_adapter.py`
  lines: 63-63
  symbol: `HitlCloudAdapter`
  excerpt: |
    class HitlCloudAdapter(CloudAdapter):

- path: `packages/ai-parrot-integrations/src/parrot/integrations/msteams/hitl_adapter.py`
  lines: 113-129
  symbol: `HitlCloudAdapter.on_error`
  excerpt: |
    async def on_error(self, context: TurnContext, error: Exception) -> None:
        ...
            await context.send_activity(
                "The HITL bot encountered an error. Please contact the administrator."
            )

- path: `packages/ai-parrot/src/parrot/human/bootstrap.py`
  lines: 68-72
  symbol: `setup_hitl_policy`
  excerpt: |
    needs_teams = any(tier.channel_type == "teams" for tier in policy.tiers)
    if needs_teams and "teams" not in resolved.channels:
        await _setup_teams(app, resolved)

    resolved.register_policy(policy, notify=notify)

- path: `packages/ai-parrot/src/parrot/human/bootstrap.py`
  lines: 84-102
  symbol: `_setup_teams`
  excerpt: |
    from .channels.teams import TeamsHitlConfig, setup_teams_hitl

    config = TeamsHitlConfig()
    ...
    await setup_teams_hitl(app, manager, config, "teams")
    await manager.startup()

## Notes

- Covers Q022 and Q025 (bootstrap).
- An exception raised inside `on_turn` (e.g. a failing in-turn `update_activity`) reaches `on_error`, which posts an error message to the approver: in-turn card updates must be wrapped in try/except like `cancel_interaction` does (FC-002).
- `TeamsHitlConfig` / `setup_teams_hitl` are defined in `teams.py` after line 714 (section header "TeamsHitlConfig"); bodies not read — a card-language setting would naturally live on that config.
