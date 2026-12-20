---
id: FC-002
query_id: Q011
type: grep
intent: "Locate pool acquisition, ownership and close paths in the REPL tool."
executed_at: 2026-12-18T22:40:18Z
duration_ms: 140
parent_id: null
depth: 0
---

# FC-002 — pythonrepl.py: pool creation/ownership matches and absence of any close path

## Summary

35 matches. `PythonREPLTool.__init__` builds a dedicated `ThreadPoolExecutor` (`_repl_executor`, line 328) and sets `_worker_pool = None` (347); `_acquire_worker_pool()` (928) lazily builds the instance's private `WorkerPool` with that executor (947-959); `_worker_session()` releases via `pool.release()` (1063-1065). The alternation `async def (close|aclose|cleanup|shutdown)` matched NOTHING. Follow-up grep `shutdown|def close|__del__|cleanup|aclose` over pythonrepl.py + pythonpandas.py also returned zero matches, and a cross-package grep (`_worker_pool\b|_repl_executor|pool\.shutdown\(` under packages/ai-parrot/src, ai-parrot-server/src, ai-parrot-tools/src, excluding repl_worker/) found no production caller of `WorkerPool.shutdown()` for a REPL tool and no shutdown of `_repl_executor`.

## Citations

- path: `packages/ai-parrot/src/parrot/tools/pythonrepl.py`
  lines: 328
  symbol: `PythonREPLTool.__init__ (_repl_executor)`
  excerpt: |
            self._repl_executor = ThreadPoolExecutor(

- path: `packages/ai-parrot/src/parrot/tools/pythonrepl.py`
  lines: 347
  symbol: `PythonREPLTool.__init__ (_worker_pool)`
  excerpt: |
            self._worker_pool = None

- path: `packages/ai-parrot/src/parrot/tools/pythonrepl.py`
  lines: 928
  symbol: `PythonREPLTool._acquire_worker_pool`
  excerpt: |
        async def _acquire_worker_pool(self):

- path: `packages/ai-parrot/src/parrot/tools/pythonrepl.py`
  lines: 947
  symbol: `PythonREPLTool._acquire_worker_pool (WorkerPool construction)`
  excerpt: |
                self._worker_pool = WorkerPool(

- path: `packages/ai-parrot/src/parrot/tools/pythonrepl.py`
  lines: 958
  symbol: `PythonREPLTool._acquire_worker_pool (executor pass-through)`
  excerpt: |
                    executor=self._repl_executor,

- path: `packages/ai-parrot/src/parrot/tools/pythonrepl.py`
  lines: 1063
  symbol: `PythonREPLTool._worker_session`
  excerpt: |
                pool = self._worker_pool

- path: `packages/ai-parrot-server/src/parrot/services/agent_service.py`
  lines: 105
  symbol: `AgentService._worker_pool (unrelated WorkerPool)`
  excerpt: |
            self._worker_pool = WorkerPool(max_workers=self.config.max_workers)

- path: `packages/ai-parrot-server/src/parrot/services/agent_service.py`
  lines: 176
  symbol: `AgentService shutdown of its own pool`
  excerpt: |
                await self._worker_pool.shutdown(

## Notes

- Absence is the finding: today nothing in production code ever stops a REPL tool's pool - `WorkerPool.shutdown()` is called from tests only. Idle-TTL eviction removes processes, never the maintenance task.
- `packages/ai-parrot-server/src/parrot/services/agent_service.py` uses a `WorkerPool(max_workers=...)` with `.submit` / `.active_count` / `.available_slots` - an API the repl_worker `WorkerPool` does not have, so it appears to be a different class with the same name (its import was not read). A new registry/class name should avoid the collision.
- The follow-up greps are depth-1 follow-ups folded into this digest (no query id of their own).
