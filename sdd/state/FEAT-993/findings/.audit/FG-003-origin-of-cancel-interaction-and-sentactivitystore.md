---
id: FG-003
query_id: Q032
type: git_log
intent: "When cancel_interaction / SentActivityStore were introduced and whether a caller ever existed"
executed_at: 2026-12-08T16:54:57Z
duration_ms: 2500
parent_id: null
depth: 0
---

# FG-003 — Origin of cancel_interaction and SentActivityStore; no manager caller in history

## Summary

Pickaxe (`git log origin/dev -S`) over `packages/`: `SentActivityStore` was introduced by FEAT-205 `hitl-teams-channel` on 2026-05-29 (TASK-004 in `msteams/proactive.py`, wired into `teams.py` by TASK-005) and its occurrence count has not changed in any file since. `TeamsHumanChannel.cancel_interaction` arrived in the same TASK-005 commit and was adjusted once by the same-day code-review fix. `cancel_interaction` itself predates Teams: it is on the base channel/CLI/Telegram since the monorepo migration (2026-03-23) and on `WebHumanChannel` since 2026-05-05. No commit in the history of `packages/` ever added or removed the string `cancel_interaction` in `packages/ai-parrot/src/parrot/human/manager.py` — the only non-channel source hits are `integrations/agentd/service.py` (2026-08-20) and unrelated `gemini4.py`. This supports the issue comment's claim that nothing in the manager calls the channel's cancel path.

## Citations

- path: `packages/ai-parrot-integrations/src/parrot/integrations/msteams/proactive.py`
  symbol: `SentActivityStore`
  commit: `ee947059f0` · 2026-05-29 · Jesus Lara
  message: "feat(hitl-teams-channel): TASK-004 — Proactive 1:1 bootstrap + ConversationReference cache" (also `packages/ai-parrot-integrations/tests/test_proactive.py`)
- path: `packages/ai-parrot-integrations/src/parrot/human/channels/teams.py`
  symbol: `TeamsHumanChannel.cancel_interaction`
  commit: `eac3decef6` · 2026-05-29 · Jesus Lara
  message: "feat(hitl-teams-channel): TASK-005 — TeamsHumanChannel assembly + inbound demux + registry" (also `packages/ai-parrot-integrations/tests/test_teams_channel.py`)
- path: `packages/ai-parrot-integrations/src/parrot/human/channels/teams.py`
  symbol: `TeamsHumanChannel.cancel_interaction`
  commit: `e58d308ff6` · 2026-05-29 · Jesus Lara
  message: "fix(hitl-teams-channel): address code review issues (security, race condition, resource cleanup)"
- path: `packages/ai-parrot-integrations/src/parrot/integrations/msteams/hitl_cards.py`
  commit: `f6e8c8bb4b` · 2026-05-29 · Jesus Lara
  message: "feat(hitl-teams-channel): TASK-003 — TeamsCardRenderer InteractionType → Adaptive Card"
- path: `packages/ai-parrot/src/parrot/human/channels/base.py`
  symbol: `cancel_interaction`
  commit: `4953611047` · 2026-03-23 · Jesus Lara
  message: "feat(monorepo-migration): TASK-398 — Workspace Scaffolding" (also `channels/cli.py`, `channels/telegram.py`)
- path: `packages/ai-parrot/src/parrot/human/channels/telegram.py`
  commit: `5a6814d7da` · 2026-04-17 · Jesus Lara
  message: "cancel command to the human in the loop cycle"
- path: `packages/ai-parrot/src/parrot/human/channels/web.py`
  commit: `7c332c7283` · 2026-05-05 · Jesus Lara
  message: "feat(web-hitl-and-demo-agent): TASK-1003 — Implement WebHumanChannel" (also `packages/ai-parrot/tests/human/test_web_channel.py`)
- path: `packages/ai-parrot-integrations/src/parrot/integrations/agentd/service.py`
  commit: `168633e025` · 2026-08-20 · Jesus
  message: "feat(claude-agent-tool-bridge): TASK-2290 — bridged HITL wiring (real confirmation through the daemon channel)"
- path: `packages/ai-parrot/tests/human/test_hitl_audit_integration.py`
  commit: `40150b296c` · 2026-12-04 · Jesus Lara
  message: "feat(hitl-audit): TASK-5987 — engine-committed coder deliverable" (test-only occurrence)
- path: `packages/ai-parrot/tests/human/test_user_notifications.py`
  commit: `49f1101241` · 2026-06-13 · Claude
  message: "feat(hitl): multi-tier escalation user notifications + async-notify channels" (test-only occurrence)

## Notes

- Caveat: `-S` only reports commits that change the *number* of occurrences; "manager never called it" is inferred from absence and from the pre-monorepo history not being visible under `packages/` (the 2026-03-23 scaffolding commit is the floor). A grep of current `manager.py` settles it.
- Telegram's channel file moved from core (`packages/ai-parrot/src/parrot/human/channels/telegram.py`) to the integrations distribution at some later point; this query did not trace the move.
- `SentActivityStore` is defined in `msteams/proactive.py`, not in `teams.py` — the per-recipient key change proposed in the issue lands there.
- [cross-lane: type=grep, intent=grep "cancel_interaction" in packages/ai-parrot/src/parrot/human/manager.py and agentd/service.py on current dev to confirm no manager caller]
