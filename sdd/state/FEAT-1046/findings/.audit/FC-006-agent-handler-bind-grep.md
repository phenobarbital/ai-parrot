---
id: FC-006
query_id: Q015
type: grep
intent: "Locate _bind_session_datasets, its ExitStack, and every caller incl. stream/resume paths."
executed_at: 2026-12-18T22:40:18Z
duration_ms: 140
parent_id: null
depth: 0
---

# FC-006 — handlers/agent.py: _bind_session_datasets, ExitStack and call sites

## Summary

6 matches. `_bind_session_datasets` is defined at 1582 and takes a synchronous `contextlib.ExitStack` (`turn_scope`, 1587). It is called from exactly two places, both inside `post()`: the HITL-resume branch (2792, `evict_tables=False`) and the normal path (2803). `turn_scope` is created at 2754 and closed once at 3046 (follow-up grep for `turn_scope|AsyncExitStack|...`). There is no `AsyncExitStack` anywhere in the file and no reference to `_worker_pool`.

## Citations

- path: `packages/ai-parrot-server/src/parrot/handlers/agent.py`
  lines: 1582
  symbol: `_bind_session_datasets`
  excerpt: |
        async def _bind_session_datasets(

- path: `packages/ai-parrot-server/src/parrot/handlers/agent.py`
  lines: 1587
  symbol: `_bind_session_datasets (turn_scope param)`
  excerpt: |
            turn_scope: contextlib.ExitStack,

- path: `packages/ai-parrot-server/src/parrot/handlers/agent.py`
  lines: 1642
  symbol: `_bind_session_datasets (clone creation)`
  excerpt: |
                session_pandas_tool = original_pandas_tool.create_session_clone(

- path: `packages/ai-parrot-server/src/parrot/handlers/agent.py`
  lines: 2754
  symbol: `post (turn_scope creation)`
  excerpt: |
            turn_scope = contextlib.ExitStack()

- path: `packages/ai-parrot-server/src/parrot/handlers/agent.py`
  lines: 2792
  symbol: `post (HITL resume call site)`
  excerpt: |
                    await self._bind_session_datasets(

- path: `packages/ai-parrot-server/src/parrot/handlers/agent.py`
  lines: 2803
  symbol: `post (normal call site)`
  excerpt: |
                await self._bind_session_datasets(agent, request_session, dataset_context, turn_scope)

- path: `packages/ai-parrot-server/src/parrot/handlers/agent.py`
  lines: 3046
  symbol: `post (turn_scope.close)`
  excerpt: |
                    turn_scope.close()

- path: `packages/ai-parrot-server/src/parrot/handlers/agent.py`
  lines: 2014
  symbol: `_handle_hitl_resume_inner`
  excerpt: |
        async def _handle_hitl_resume_inner(

## Notes

- The handler class name was not confirmed in the lines read; cite the method by file+line.
