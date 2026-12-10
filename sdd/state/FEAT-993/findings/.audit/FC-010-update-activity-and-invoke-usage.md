---
id: FC-010
query_id: Q020
type: grep
intent: "Existing update_activity / delete_activity / invoke (adaptiveCard/action) usage in the integrations package"
executed_at: 2026-12-08T17:11:00Z
duration_ms: 0
parent_id: null
depth: 0
---

# FC-010 — update_activity is used once (cancel_interaction); adaptiveCard/action invoke exists only in the msagentsdk agent

## Summary

Under `packages/ai-parrot-integrations/src/parrot`: `update_activity` is called exactly once (`teams.py:648`); `delete_activity`, `Action.Execute` and `reply_to_id` have no occurrences. `adaptiveCard/action` invoke handling exists only in `integrations/msagentsdk/agent.py` (a FEAT-303 compatibility shim for a different bot stack), not in the HITL channel, whose `on_turn` drops every non-message activity (FC-001).

## Citations

- path: `packages/ai-parrot-integrations/src/parrot/human/channels/teams.py`
  lines: 648-648
  symbol: `TeamsHumanChannel.cancel_interaction`
  excerpt: |
    await turn_context.update_activity(update)

- path: `packages/ai-parrot-integrations/src/parrot/integrations/msagentsdk/agent.py`
  lines: 244-244
  symbol: `adaptiveCard/action`
  excerpt: |
    elif name == "adaptiveCard/action":

- path: `packages/ai-parrot-integrations/src/parrot/integrations/msagentsdk/agent.py`
  lines: 614-617
  symbol: `adaptiveCard/action`
  excerpt: |
    """Handle an ``adaptiveCard/action`` invoke (FEAT-303 compatibility shim).
    ...
    as an ``adaptiveCard/action`` Universal-Action invoke instead of a

## Notes

- No matches (proves absence in this tree): `delete_activity`, `Action.Execute`, `ActivityTypes.invoke` (only `ActivityTypes.invoke_response` at `msagentsdk/agent.py:880`), `reply_to_id`.
- Moving the HITL cards to `Action.Execute` would need: a new action type in the shared card builder (only `ActionSubmit` is used, FC-004), an invoke branch in `TeamsHumanChannel.on_turn`, and an invoke response — none exists today.
- The enclosing method names at `msagentsdk/agent.py` lines 244 and 614 were not read (grep hits only).
