---
id: FC-009
query_id: Q019
type: grep
intent: "Hard-coded Spanish user-facing strings in the Teams HITL path and any locale/i18n mechanism"
executed_at: 2026-12-08T17:11:00Z
duration_ms: 0
parent_id: null
depth: 0
---

# FC-009 — Spanish strings are hard-coded in teams.py and hitl_cards.py; no locale mechanism exists

## Summary

Nine user-facing Spanish literals: three replies in `teams.py` (`on_turn`) and six in `hitl_cards.py` (disabled-card text, button titles, placeholder). A grep for `locale|i18n|gettext|language` over `parrot/human` (integrations), `hitl_cards.py` and core `human/models.py` found only an unrelated Telegram voice-transcription `language` argument: there is no locale/template mechanism to hook into. By contrast, `HitlCloudAdapter.on_error` and the Telegram channel reply in English.

## Citations

- path: `packages/ai-parrot-integrations/src/parrot/human/channels/teams.py`
  lines: 330-330
  symbol: `TeamsHumanChannel.on_turn`
  excerpt: |
    "Esta solicitud ya ha vencido o fue resuelta. " "No se registrará esta respuesta."

- path: `packages/ai-parrot-integrations/src/parrot/human/channels/teams.py`
  lines: 364-367
  symbol: `TeamsHumanChannel.on_turn`
  excerpt: |
    "Esta solicitud ya ha vencido o fue resuelta. " "La respuesta se registró como tardía."
    ...
    await turn_context.send_activity("Respuesta registrada.")

- path: `packages/ai-parrot-integrations/src/parrot/integrations/msteams/hitl_cards.py`
  lines: 167-168
  symbol: `TeamsCardRenderer.render_disabled`
  excerpt: |
    "Esta solicitud ha expirado o fue retirada"
    f" ({reason})."

- path: `packages/ai-parrot-integrations/src/parrot/integrations/msteams/hitl_cards.py`
  lines: 230-230
  symbol: `TeamsCardRenderer._submit_action`
  excerpt: |
    title: str = "Enviar",

- path: `packages/ai-parrot-integrations/src/parrot/integrations/msteams/hitl_cards.py`
  lines: 284-293
  symbol: `TeamsCardRenderer._render_free_text`
  excerpt: |
    placeholder="Escribe tu respuesta…",
    ...
    title="Enviar",

- path: `packages/ai-parrot-integrations/src/parrot/integrations/msteams/hitl_cards.py`
  lines: 317-327
  symbol: `TeamsCardRenderer._render_approval`
  excerpt: |
    title="Aprobar",
    ...
    title="Rechazar",

- path: `packages/ai-parrot-integrations/src/parrot/integrations/msteams/hitl_cards.py`
  lines: 397-397
  symbol: `TeamsCardRenderer._render_multi_choice`
  excerpt: |
    title="Confirmar selección",

- path: `packages/ai-parrot-integrations/src/parrot/integrations/msteams/hitl_cards.py`
  lines: 440-440
  symbol: `TeamsCardRenderer._render_form`
  excerpt: |
    title="Enviar formulario",

- path: `packages/ai-parrot-integrations/src/parrot/human/channels/telegram.py`
  lines: 296-300
  symbol: `cancel_interaction`
  excerpt: |
    await self.bot.edit_message_text(
        chat_id=int(recipient),
        message_id=msg_id,
        text="⚠️ _This interaction has been cancelled._",

## Notes

- Tests assert on Spanish/English fragments loosely: `packages/ai-parrot-integrations/tests/test_hitl_cards.py:245` accepts "timeout", "expirado" or "expir" — an English default passes if the text keeps the `reason` or contains "expir".
- The Escalate button label comes from `escalate_option()` (`hitl_cards.py:126`, core helper) — its language was not inspected.
- [cross-lane: type=wiki_query, intent=is there a documented decision that HITL Teams texts are Spanish on purpose (spec hitl-teams-channel) or a planned i18n mechanism]
