---
id: FC-005
query_id: Q014
type: grep
intent: "Every caller/implementer of cancel_interaction (is it called from the manager at all?)"
executed_at: 2026-12-08T17:08:00Z
duration_ms: 0
parent_id: null
depth: 0
---

# FC-005 — Nothing in the manager calls channel.cancel_interaction; only Telegram calls its own

## Summary

`cancel_interaction` is declared abstract on `HumanChannel` and implemented by teams, telegram, cli (two classes), web, the agentd service and a server-side factory channel. The only CALL site in `packages/*/src` is Telegram's own `/cancel` handler (`telegram.py:1159`). `packages/ai-parrot/src/parrot/human/manager.py` contains no `cancel_interaction` reference at all: the manager never withdraws a prompt on approve, reject, escalate, timeout, exhaustion or cancel.

## Citations

- path: `packages/ai-parrot/src/parrot/human/channels/base.py`
  lines: 150-155
  symbol: `HumanChannel.cancel_interaction`
  excerpt: |
    @abstractmethod
    async def cancel_interaction(
        self,
        interaction_id: str,
        recipient: str,
    ) -> bool:

- path: `packages/ai-parrot-integrations/src/parrot/human/channels/telegram.py`
  lines: 1158-1159
  symbol: `TelegramHumanChannel._handle_cancel_command`
  excerpt: |
    for interaction_id in pending:
        await self.cancel_interaction(interaction_id, str(chat_id))

- path: `packages/ai-parrot-integrations/src/parrot/human/channels/teams.py`
  lines: 597-597
  symbol: `TeamsHumanChannel.cancel_interaction`
  excerpt: |
    async def cancel_interaction(

- path: `packages/ai-parrot/src/parrot/human/channels/web.py`
  lines: 130-134
  symbol: `WebHumanChannel.cancel_interaction`
  excerpt: |
    async def cancel_interaction(
        self,
        interaction_id: str,
        recipient: str,
    ) -> bool:

- path: `packages/ai-parrot/src/parrot/human/channels/cli.py`
  lines: 161-161
  symbol: `cancel_interaction`
  excerpt: |
    async def cancel_interaction(

## Notes

- Other implementers (signature must stay compatible if the abstract method changes): `packages/ai-parrot/src/parrot/human/channels/cli.py:557`, `packages/ai-parrot-integrations/src/parrot/integrations/agentd/service.py:126`, `packages/ai-parrot-server/src/parrot/handlers/agents/factory.py:97`.
- `packages/ai-parrot-client-google/src/parrot/clients/google/gemini4.py:833` has an unrelated `cancel_interaction` (Gemini interactions API).
- The class name `TelegramHumanChannel` for line 1159 is inferred from the file; the method name `_handle_cancel_command` is read at line 1146.
