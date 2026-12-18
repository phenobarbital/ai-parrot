---
id: F003
query_id: Q013
type: grep
intent: "Locate create_session_clone and what a clone shares/owns (id, executor, pool, dataset manager links)."
executed_at: 2026-12-18T22:43:53.387Z
merged_from: [FC-004]
parent_id: null
depth: 0
---

# F003 — pythonpandas.py: create_session_clone and worker-identity matches

## Summary

19 matches. `create_session_clone` is defined at line 250; inside it the clone shares `_repl_executor` (324), gets a fresh `_session_id` (336) and `_worker_pool = None` (338). The other `callback`/`getter` hits (266, 461, 463, 1007) are comments: the DatasetManager `on_change` / `repl_locals_getter` wiring is NOT done in this file - it is done by the callers (handlers/agent.py and bots/data.py, FC-007/FC-009).

## Citations

- path: `packages/ai-parrot/src/parrot/tools/pythonpandas.py`
  lines: 250
  symbol: `PythonPandasTool.create_session_clone`
  excerpt: |
        def create_session_clone(

- path: `packages/ai-parrot/src/parrot/tools/pythonpandas.py`
  lines: 289
  symbol: `create_session_clone (AbstractTool executor)`
  excerpt: |
                executor=getattr(self, "executor", None),

- path: `packages/ai-parrot/src/parrot/tools/pythonpandas.py`
  lines: 324
  symbol: `create_session_clone (_repl_executor shared)`
  excerpt: |
            clone._repl_executor = self._repl_executor

- path: `packages/ai-parrot/src/parrot/tools/pythonpandas.py`
  lines: 336
  symbol: `create_session_clone (_session_id)`
  excerpt: |
            clone._session_id = f"pythonrepl-{_uuid.uuid4().hex}"

- path: `packages/ai-parrot/src/parrot/tools/pythonpandas.py`
  lines: 338
  symbol: `create_session_clone (_worker_pool)`
  excerpt: |
            clone._worker_pool = None

- path: `packages/ai-parrot/src/parrot/tools/pythonpandas.py`
  lines: 461
  symbol: `sync callback comment`
  excerpt: |
            DatasetManager ``on_change`` callback. Session-scoped tool and manager

## Notes

- Two different 'executor' attributes exist on a clone: `executor` (AbstractTool execution-policy routing, line 289) and `_repl_executor` (the REPL thread pool, line 324). Only the second matters for the pool lifecycle.
