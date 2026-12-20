---
id: FG-002
query_id: Q041
type: git_log
intent: "Inspect ccbd738fda (evict prewarmed spares of an idle pool): what changed vs 3.0.2."
executed_at: 2026-12-18T22:31:39Z
duration_ms: 320
parent_id: null
depth: 0
---

# FG-002 — ccbd738fda: idle pool now kills its prewarmed spares

## Summary

`ccbd738fda` (2026-12-17, Jesus Lara) changes 2 files, +74/-3: `pool.py` (+23/-3) and `tests/repl_worker/test_pool.py` (+51). Before it, `WorkerPool._evict_idle()` only killed session-bound workers; spares (2 by default, "~240 MB each" per the message) stayed until host shutdown. It adds a pool-wide `_last_used` timestamp, stamped in `acquire()` and `release()`, and `_evict_idle()` now drains `_prewarmed` when the pool has no session and `_last_used` is older than `idle_ttl_seconds`. It kills processes only: the maintenance task, the pool object and its owner are not stopped, and the next `acquire` tops the spares up again.

## Citations

- sha: `ccbd738fda11d7808c99dbd637fb110587870257` | 2026-12-17 | Jesus Lara | fix(repl-worker): evict the prewarmed spares of an idle pool
  files: `packages/ai-parrot/src/parrot/tools/repl_worker/pool.py`, `packages/ai-parrot/tests/repl_worker/test_pool.py`
  message body: "The idle sweep only stopped workers bound to a session. A pool usually belongs to one chat session, so its spares (2 by default, ~240 MB each) stayed resident until host shutdown after the session expired. They are now stopped once the pool has no session and was unused for the TTL."

- path: `packages/ai-parrot/src/parrot/tools/repl_worker/pool.py`
  lines: 149-151 (from hunk header @@ +146,9)
  symbol: `WorkerPool.__init__`
  excerpt: |
    +        #: Monotonic time of the last `acquire()`/`release()` on any session;
    +        #: tells `_evict_idle()` when the spares serve nobody anymore.
    +        self._last_used: float = time.monotonic()

- path: `packages/ai-parrot/src/parrot/tools/repl_worker/pool.py`
  lines: 364-395 (from hunk headers @@ +362,16 and @@ +383,16)
  symbol: `WorkerPool._evict_idle`
  excerpt: |
    +        spares: list[WorkerHandle] = []
         async with self._lock:
    ...
    +            if not self._sessions and now - self._last_used > self._config.idle_ttl_seconds:
    +                spares = list(self._prewarmed)
    +                self._prewarmed.clear()
    ...
    +        if spares:
    +            logger.info("WorkerPool: evicting %d prewarmed spare(s) of an idle pool", len(spares))
    +        for handle in spares:
    +            await handle.kill()

- path: `packages/ai-parrot/src/parrot/tools/repl_worker/pool.py`
  lines: ~545 (hunk @@ +542,7)
  symbol: `WorkerPool.acquire`
  excerpt: |
         async with self._lock:
    +            self._last_used = time.monotonic()
                 existing = self._sessions.get(session_id)

- path: `packages/ai-parrot/src/parrot/tools/repl_worker/pool.py`
  lines: ~615 (hunk @@ +612,7)
  symbol: `WorkerPool.release`
  excerpt: |
             if session_id in self._sessions:
    -                self._last_active[session_id] = time.monotonic()
    +                self._last_active[session_id] = self._last_used = time.monotonic()

- path: `packages/ai-parrot/tests/repl_worker/test_pool.py`
  lines: 109-158 (hunk @@ +106,57)
  symbol: `TestWorkerPool.test_idle_pool_evicts_prewarmed_spares`, `TestWorkerPool.test_spares_survive_while_a_session_is_active`
  excerpt: |
    +            await asyncio.sleep(config.idle_ttl_seconds + 2)
    +            assert bound.is_alive is False
    +            assert spare.is_alive is False
    +            assert pool._prewarmed == []
    +            again = await pool.acquire("a")
    +            assert again.is_alive

## Notes

- Line numbers are derived from hunk headers at this commit; `0df3794ff5` does not touch `pool.py`, so they should hold on origin/dev, but they were not re-read.
- This is the only `pool.py` change between tag 3.0.2 and origin/dev (FG-004). It matches the source's "local checkout: zero children but three tasks with managers alive" observation: processes go, tasks and references stay.
- `release()` stamps `_last_used` only when the session is still mapped; the source proposal's remark that "release() updates activity" refers to this line.
- The module docstring now says spares are killed "once the pool holds no session and has been unused for that long".
- [cross-lane: type=read, intent=confirm in pool.py that _evict_idle leaves the maintenance task running and what _ensure_started/shutdown do with it]
