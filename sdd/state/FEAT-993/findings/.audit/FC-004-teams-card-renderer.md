---
id: FC-004
query_id: Q013
type: read
intent: "Card renderer: render, render_disabled, card version, action type (Action.Submit vs Action.Execute)"
executed_at: 2026-12-08T17:08:00Z
duration_ms: 0
parent_id: null
depth: 0
---

# FC-004 — The renderer is TeamsCardRenderer: Action.Submit only, render_disabled takes just (interaction_id, reason)

## Summary

The class is `TeamsCardRenderer` (the issue calls it `HitlCardRenderer`; no such symbol exists in this file). It builds cards with the shared `parrot.outputs.cards` builder (`CardSpec` → `render_card`). Every action is an `ActionSubmit` whose `data` carries `hitl`, `interaction_id`, `delivery_id`, `value`; there is no `Action.Execute`. `render_disabled(interaction_id, reason="expired")` receives no interaction object, so it cannot show the question, outcome, respondent or time: it emits one Spanish line plus the id, with `actions = []`. Card version comes from `DEFAULT_ADAPTIVE_CARD_VERSION` (config `ADAPTIVE_CARD_VERSION` or "1.4").

## Citations

- path: `packages/ai-parrot-integrations/src/parrot/integrations/msteams/hitl_cards.py`
  lines: 83-97
  symbol: `TeamsCardRenderer`
  excerpt: |
    class TeamsCardRenderer:
        """Pure renderer: :class:`~parrot.human.models.HumanInteraction` -> Adaptive Card dict.
        ...
        def __init__(self, render_reject_button: bool = True) -> None:
            self._render_reject_button = render_reject_button

- path: `packages/ai-parrot-integrations/src/parrot/integrations/msteams/hitl_cards.py`
  lines: 101-141
  symbol: `TeamsCardRenderer.render`
  excerpt: |
    def render(
        self,
        interaction: HumanInteraction,
        render_reject_button: Optional[bool] = None,
    ) -> Dict[str, Any]:
        ...
        spec = CardSpec(sections=sections, actions=actions)
        return render_card(spec)

- path: `packages/ai-parrot-integrations/src/parrot/integrations/msteams/hitl_cards.py`
  lines: 143-184
  symbol: `TeamsCardRenderer.render_disabled`
  excerpt: |
    def render_disabled(
        self,
        interaction_id: str,
        reason: str = "expired",
    ) -> Dict[str, Any]:
        ...
                    TextBlock(
                        text=(
                            "Esta solicitud ha expirado o fue retirada"
                            f" ({reason})."
                        ),

- path: `packages/ai-parrot-integrations/src/parrot/integrations/msteams/hitl_cards.py`
  lines: 299-337
  symbol: `TeamsCardRenderer._render_approval`
  excerpt: |
    actions: List[ActionSubmit] = [
        ActionSubmit(
            title="Aprobar",
            style="positive",
            data={
                "hitl": True,
                "interaction_id": interaction.interaction_id,
                "delivery_id": interaction.delivery_id,
                "value": "approve",
            },
        ),

- path: `packages/ai-parrot-integrations/src/parrot/integrations/msteams/hitl_cards.py`
  lines: 63-64
  symbol: `_AC_VERSION`
  excerpt: |
    _AC_VERSION = DEFAULT_ADAPTIVE_CARD_VERSION
    _AC_SCHEMA = "http://adaptivecards.io/schemas/adaptive-card.json"

- path: `packages/ai-parrot/src/parrot/outputs/cards/spec.py`
  lines: 12-12
  symbol: `DEFAULT_ADAPTIVE_CARD_VERSION`
  excerpt: |
    DEFAULT_ADAPTIVE_CARD_VERSION: str = config.get("ADAPTIVE_CARD_VERSION") or "1.4"

## Notes

- `render_disabled` forces `card["actions"] = []` at line 183 ("backward compatibility").
- The Escalate button is appended in `render` (lines 125-138) for policy-bound interactions, also as `ActionSubmit`.
- A resolved-card variant needs the interaction (question/context) at update time: the channel does not keep it, the manager does (`_load_interaction`, FC-007).
