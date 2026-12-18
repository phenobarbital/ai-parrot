---
id: F005
query_id: Q015, Q019
type: grep
intent: "Locate _bind_session_datasets, its ExitStack, and every caller incl. stream/resume paths."
executed_at: 2026-12-18T22:43:53.387Z
merged_from: [FC-006, FC-010]
parent_id: null
depth: 0
---

# F005 — handlers/agent.py: _bind_session_datasets, ExitStack and call sites

## Summary

(FC-006) 6 matches. `_bind_session_datasets` is defined at 1582 and takes a synchronous `contextlib.ExitStack` (`turn_scope`, 1587). It is called from exactly two places, both inside `post()`: the HITL-resume branch (2792, `evict_tables=False`) and the normal path (2803). `turn_scope` is created at 2754 and closed once at 3046 (follow-up grep for `turn_scope|AsyncExitStack|...`). There is no `AsyncExitStack` anywhere in the file and no reference to `_worker_pool`.

(FC-010) The grep hit its 60-line cap (many hits are parrot-formdesigner's unrelated `SubprocessWorkerPool` / `GVisorWorkerPool`), so this listing is NOT exhaustive. Production consumers seen across this lane: `handlers/agent.py:1642` and `bots/data.py:961` (create_session_clone), `tools/pythonrepl.py:947` (the only REPL `WorkerPool(` construction seen), and `services/agent_service.py:105` (a different `WorkerPool`). Tests that construct clones or pools directly: server `test_dataset_context_profiles.py`, `test_scoped_bot_lifecycle.py`, `test_agent_uploads.py`; core `test_pythonrepl_executor.py`, `test_pythonpandas_integration.py`, `repl_worker/test_callsites.py`, `test_e2e.py`, `test_pool.py`.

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

- path: `packages/ai-parrot-server/src/parrot/handlers/agent.py`
  lines: 1642
  symbol: `_bind_session_datasets`
  excerpt: |
                session_pandas_tool = original_pandas_tool.create_session_clone(

- path: `packages/ai-parrot-server/src/parrot/services/agent_service.py`
  lines: 105
  symbol: `AgentService (unrelated WorkerPool)`
  excerpt: |
            self._worker_pool = WorkerPool(max_workers=self.config.max_workers)

- path: `packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py`
  lines: 621
  symbol: `test (clone)`
  excerpt: |
        clone = source.create_session_clone(dataset_manager=await _context_manager(agent))

- path: `packages/ai-parrot-server/tests/manager/test_scoped_bot_lifecycle.py`
  lines: 439
  symbol: `test (scoped bot clone)`
  excerpt: |
                tool = agent._get_python_pandas_tool().create_session_clone(dataset_manager=session)

- path: `packages/ai-parrot-server/tests/handlers/test_agent_uploads.py`
  lines: 379
  symbol: `test (mocked clone)`
  excerpt: |
        original_tool.create_session_clone.return_value = session_tool

- path: `packages/ai-parrot/tests/test_pythonrepl_executor.py`
  lines: 72
  symbol: `test (_acquire_worker_pool)`
  excerpt: |
                    await tool._acquire_worker_pool()

- path: `packages/ai-parrot/tests/test_pythonpandas_integration.py`
  lines: 236
  symbol: `test (clone)`
  excerpt: |
            clone = base.create_session_clone(dataset_manager=dm)

- path: `packages/ai-parrot/tests/repl_worker/test_callsites.py`
  lines: 97
  symbol: `test (clone without manager)`
  excerpt: |
            clone = source.create_session_clone()

- path: `packages/ai-parrot/tests/repl_worker/test_e2e.py`
  lines: 30
  symbol: `test (real pool)`
  excerpt: |
        pool = WorkerPool(real_worker_config, output_dir=str(repl_output_dir))

- path: `packages/parrot-formdesigner/src/parrot_formdesigner/services/sandbox/pool.py`
  lines: 133
  symbol: `SubprocessWorkerPool (unrelated)`
  excerpt: |
    class SubprocessWorkerPool(SandboxProvider):

## Notes

- The handler class name was not confirmed in the lines read; cite the method by file+line.
- Other packages (ai-parrot-tools, integrations: Telegram/Slack wrappers) were not confirmed free of `create_session_clone` because of the cap; a spec-time probe should re-run this grep scoped to `packages/*/src` only.
- `test_agent_uploads.py:379` mocks `create_session_clone` on a mock tool - an async close added to the handler path must tolerate mocked tools.
