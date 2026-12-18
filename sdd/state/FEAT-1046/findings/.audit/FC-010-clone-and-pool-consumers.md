---
id: FC-010
query_id: Q019
type: grep
intent: "Find every other create_session_clone / WorkerPool consumer across all packages (blast radius)."
executed_at: 2026-12-18T22:40:18Z
duration_ms: 160
parent_id: null
depth: 0
---

# FC-010 — Blast radius: create_session_clone / WorkerPool( / _acquire_worker_pool consumers

## Summary

The grep hit its 60-line cap (many hits are parrot-formdesigner's unrelated `SubprocessWorkerPool` / `GVisorWorkerPool`), so this listing is NOT exhaustive. Production consumers seen across this lane: `handlers/agent.py:1642` and `bots/data.py:961` (create_session_clone), `tools/pythonrepl.py:947` (the only REPL `WorkerPool(` construction seen), and `services/agent_service.py:105` (a different `WorkerPool`). Tests that construct clones or pools directly: server `test_dataset_context_profiles.py`, `test_scoped_bot_lifecycle.py`, `test_agent_uploads.py`; core `test_pythonrepl_executor.py`, `test_pythonpandas_integration.py`, `repl_worker/test_callsites.py`, `test_e2e.py`, `test_pool.py`.

## Citations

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

- Other packages (ai-parrot-tools, integrations: Telegram/Slack wrappers) were not confirmed free of `create_session_clone` because of the cap; a spec-time probe should re-run this grep scoped to `packages/*/src` only.
- `test_agent_uploads.py:379` mocks `create_session_clone` on a mock tool - an async close added to the handler path must tolerate mocked tools.
