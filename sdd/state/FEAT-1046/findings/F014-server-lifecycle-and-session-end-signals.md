---
id: F014
query_id: Q027
type: grep
intent: "Find server-side session-end signals (logout, expiry, cleanup hooks) that stage B must connect to."
executed_at: 2026-12-18T22:43:53.387Z
merged_from: [FC-018]
parent_id: null
depth: 0
---

# F014 — Server app-lifecycle hooks and session-end signals

## Summary

70 lines returned (cap 70 - CAP HIT, listing not exhaustive). App lifecycle: the bot manager registers `on_startup`, `on_shutdown` and `on_cleanup` hooks on the aiohttp app (manager.py:2725-2731); `_cleanup_all_bots` cleans scoped entries then awaits each bot's `cleanup()` through `cleanup_bot_instance` with `BOT_CLEANUP_TIMEOUT` and exception isolation; a background `_cleanup_expired_bots` task removes temporary bot instances every 300 s. Session end: no server-side logout or session-expiry hook was found in ai-parrot-server - the `logout` hits are browser JS in autonomous/admin.py calling `/api/v1/logout` and comments in handlers/stream.py and voice_ws.py. The closest per-session primitives are `invalidate_user_bot(session, chatbot_id)` and the Studio cache's lease/TTL entries (`leases == 0`, `_session_expired`).

## Citations

- path: `packages/ai-parrot-server/src/parrot/manager/manager.py`
  lines: 2725-2731
  symbol: `BotManager setup (hook registration)`
  excerpt: |
            self.app.on_startup.append(self.on_startup)
            self.app.on_shutdown.append(self.on_shutdown)
            # Register per-bot cleanup BEFORE shared-Redis cleanup so bots can
            # still use app['redis'] inside their own cleanup() coroutines.
            self.app.on_cleanup.append(self._cleanup_all_bots)
            # Close shared catalog-store pools AFTER the bots' own cleanup.
            self.app.on_cleanup.append(self._close_catalog_stores)

- path: `packages/ai-parrot-server/src/parrot/manager/manager.py`
  lines: 2083-2087
  symbol: `_cleanup_all_bots`
  excerpt: |
            scoped = self._scoped.all_entries()
            await self._cleanup_scoped_entries(scoped)
            if not self._bots:
                self.logger.debug("BotManager: no bots to clean up")
                return

- path: `packages/ai-parrot-server/src/parrot/manager/manager.py`
  lines: 240-248
  symbol: `cleanup_bot_instance`
  excerpt: |
        try:
            await asyncio.wait_for(bot.cleanup(), timeout=BOT_CLEANUP_TIMEOUT)
        except asyncio.TimeoutError:
            _cleanup_logger.warning("BotManager: cleanup of bot '%s' timed out after %ds", label, BOT_CLEANUP_TIMEOUT)
            return False
        except Exception:  # noqa: BLE001 — teardown must not raise
            _cleanup_logger.exception("BotManager: cleanup of bot '%s' raised an unexpected exception", label)
            return False
        return True

- path: `packages/ai-parrot-server/src/parrot/manager/manager.py`
  lines: 2121-2127
  symbol: `_safe_cleanup`
  excerpt: |
            if name in self._cleaned_up:
                self.logger.debug("BotManager: bot '%s' already cleaned up", name)
                return True
            if not await cleanup_bot_instance(bot, label=name):
                return False
            self._cleaned_up.add(name)
            return True

- path: `packages/ai-parrot-server/src/parrot/manager/manager.py`
  lines: 3127-3133
  symbol: `_cleanup_expired_bots`
  excerpt: |
            while True:
                try:
                    await asyncio.sleep(300)  # Check every 5 minutes
                    current_time = time.time()
    
                    # Find all expired bots
                    expired = [name for name, expiry in self._bot_expiration.items() if current_time > expiry]

- path: `packages/ai-parrot-server/src/parrot/manager/manager.py`
  lines: 1542-1549
  symbol: `invalidate_user_bot`
  excerpt: |
        def invalidate_user_bot(cls, session: Any, chatbot_id: Any) -> None:
            """Drop a user-bot from the session cache (used after PATCH/DELETE)."""
            if session is None:
                return
            cache = session.get(cls.USER_BOTS_SESSION_KEY)
            if not cache:
                return
            cache.pop(str(chatbot_id), None)

- path: `packages/ai-parrot-server/src/parrot/manager/manager.py`
  lines: 3751-3759
  symbol: `on_shutdown`
  excerpt: |
        async def on_shutdown(self, app: web.Application) -> None:
            """On shutdown."""
            # Cancel background cleanup task
            if self._cleanup_task:
                self._cleanup_task.cancel()
                try:
                    await self._cleanup_task
                except asyncio.CancelledError:
                    pass

- path: `packages/ai-parrot-server/src/parrot/manager/studio_cache.py`
  lines: 111
  symbol: `Studio cache TTL sweep (lease-aware)`
  excerpt: |
                e for e in self._sessions.values() if e.leases == 0 and self._session_expired(e, now, session_ttl)

- path: `packages/ai-parrot-server/src/parrot/manager/studio_cache.py`
  lines: 124
  symbol: `_session_expired`
  excerpt: |
        def _session_expired(entry: StudioCacheEntry, now: float, session_ttl: float) -> bool:

- path: `packages/ai-parrot-server/src/parrot/manager/studio_runtime.py`
  lines: 415
  symbol: `studio runtime on_cleanup`
  excerpt: |
        app.on_cleanup.append(shutdown_studio_runtime)

- path: `packages/ai-parrot-server/src/parrot/autonomous/admin.py`
  lines: 364
  symbol: `client-side logout call (JS)`
  excerpt: |
                    await fetch('/api/v1/logout', {

- path: `packages/ai-parrot-server/src/parrot/handlers/voice_ws.py`
  lines: 312
  symbol: `voice WS session_expired close`
  excerpt: |
                    await ws.close(code=WS_CLOSE_UNAUTHORIZED, message=b"session_expired")

## Notes

- Natural owner for a per-agent pool registry: the bot manager (it already owns bot lifecycle, a per-bot `cleanup()` with timeout, and on_cleanup ordering). The data agent's `cleanup()` (data.py:870-875) is the per-agent hook that could close an agent-owned pool; `AbstractBot.cleanup` is at bots/abstract.py:7235 (grep hit only, not read).
- `cleanup_bot_instance` enforces `BOT_CLEANUP_TIMEOUT` with `asyncio.wait_for`: a pool drain inside `bot.cleanup()` is bounded by it, and a timeout CANCELS the cleanup mid-drain - the registry needs its own forced-kill path.
- The proposal's 'confirmar que evento del servidor representa el fin de sesion en cada canal' has no ready answer in this code: logout/expiry live in navigator-auth / navigator-session (outside this repo). Idle TTL is the de-facto session-end signal unless a hook is added.
- `self._scoped.all_entries()` / `_cleanup_scoped_entries` (manager.py:2083-2084) is the scoped-bot lifecycle ('instancias temporales por usuario') - where a per-user temporary agent instance would borrow from the registry. Its implementation was not read.
- All hooks are per server process (gunicorn worker), consistent with 'un pool por agente y proceso servidor'.
- [cross-lane: type=wiki_query, intent=scoped bot lifecycle (BotManager._scoped, ScopedBotBuildError) and how per-user agent instances are built/retired]
- [cross-lane: type=wiki_query, intent=Studio cache lease/retire pattern (studio_cache.py leases) as a reusable borrow/TTL design]
