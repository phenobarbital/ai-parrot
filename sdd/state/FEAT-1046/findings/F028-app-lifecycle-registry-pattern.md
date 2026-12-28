---
id: F028
query_id: Q007
type: wiki_query
intent: "Find an existing app-lifecycle-owned registry pattern (on_startup/on_cleanup, per-agent resource) to reuse for a pool registry."
executed_at: 2026-12-18T22:43:53.387Z
merged_from: [FW-007]
parent_id: null
depth: 0
---

# F028 — Reusable pattern: BotManager on_cleanup per-agent teardown (FEAT-114)

## Summary

FEAT-114 is the established app-lifecycle teardown pattern in ai-parrot-server: `BotManager.setup(app)` registers `_cleanup_all_bots` on `app.on_cleanup` before `_cleanup_shared_redis`; it runs `bot.cleanup()` for every bot in `self._bots` concurrently through `_safe_cleanup`, each bounded by `BOT_CLEANUP_TIMEOUT` (default 20 s, `parrot.conf`), logging instead of raising. `AbstractBot.cleanup()` is the canonical per-bot resource-release hook (`shutdown()` is reserved for A2A/MCP protocol teardown). A per-agent REPL pool can hang off this chain (agent `cleanup()` or a sibling `on_cleanup` callback) with drain-with-deadline semantics already matching the proposal's shutdown row. No wiki page shows an existing per-agent resource registry keyed by agent name other than `BotManager._bots`.

## Citations

- wiki_page: `file:sdd/specs/FEAT-114-bot-cleanup-lifecycle.spec.md` (score 1.00)
  path: `sdd/specs/FEAT-114-bot-cleanup-lifecycle.spec.md`
  lines: 81-87 (start line verified, range approximate)
  excerpt: |
    1. A new on-cleanup callback `BotManager._cleanup_all_bots` registered
       on `self.app.on_cleanup` **before** the existing
       `_cleanup_shared_redis` callback, so bots release their per-agent
       resources before the shared Redis client is closed.
    2. An internal helper `BotManager._safe_cleanup` that wraps a single
       bot's `cleanup()` in `asyncio.wait_for(..., timeout=BOT_CLEANUP_TIMEOUT)`
       and logs — rather than raises — on exception or timeout.

- wiki_page: `file:wiki/operations/bot-cleanup-lifecycle.md` (score 0.74 / 1.00 on follow-up query)
  path: `wiki/operations/bot-cleanup-lifecycle.md`
  excerpt: |
    | `on_shutdown` | `BotManager.on_shutdown` | Cancels background tasks, shuts down integration bots (Telegram / Slack / Matrix / HITL), closes `chat_storage`. |
    | `on_cleanup` | `BotManager._cleanup_all_bots` | Iterates every bot in `_bots` concurrently; each cleanup is bounded by `BOT_CLEANUP_TIMEOUT`. |
    | `on_cleanup` | `BotManager._cleanup_shared_redis` | Closes the shared Redis client.  Runs **after** bot cleanups so bots can still use Redis during their own teardown. |

- wiki_page: `file:sdd/tasks/completed/TASK-814-botmanager-on-cleanup.md` (score 0.97)
  path: `sdd/tasks/completed/TASK-814-botmanager-on-cleanup.md`

- path: `sdd/specs/FEAT-114-bot-cleanup-lifecycle.spec.md`
  lines: 131
  excerpt: |
    | `BotManager.setup()` (`manager/manager.py:755-761`) | registers new `on_cleanup` callback | `_cleanup_all_bots` is appended **before** `_cleanup_

- related specs listed in `sdd/specs/`: `manager-test-bot-cleanup-lifecycle-fixes.spec.md`, `manager-test-bot-cleanup-lifecycle-fixes-2.spec.md`

## Notes

- Constraints inherited if the pool is closed through `bot.cleanup()`: the whole per-bot cleanup shares one 20 s budget, so pool drain plus child reaping must fit inside it or use its own bounded step with forced kill; cleanup may run twice (the wiki page has a "Double-cleanup safety" section), so the pool close must be idempotent, which the proposal already requires.
- `BotManager._bots` only covers bots registered with `add_bot()`; the proposal's "instancias temporales por usuario" are not in `_bots`, so they need a lease from a registry rather than their own `cleanup()` ownership.
- FEAT-114 non-goal: crews are not torn down separately; an agent used inside a crew is cleaned once via `_bots`.
- Cross-repo pattern worth a look (not ai-parrot): `navigator-auth::sym:navigator_auth/mfa/services.py#MfaServicesSlot.close` — "retire every object, drain their leases (bounded), then close the pools", the same retire/drain/close order the proposal describes for reload and shutdown.
- No session-end signal (logout, expiry) appeared in any wiki result for these queries.
- [cross-lane: type=read, intent=read BotManager.setup / _cleanup_all_bots / _safe_cleanup in packages/ai-parrot-server/src/parrot/manager/manager.py for the current callback order]
- [cross-lane: type=grep, intent=find where PandasAgent or AbstractBot.cleanup() closes tools (ToolManager.cleanup_toolkits) and whether PythonPandasTool has any close hook]
