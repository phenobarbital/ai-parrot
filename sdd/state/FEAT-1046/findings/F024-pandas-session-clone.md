---
id: F024
query_id: Q003
type: wiki_query
intent: "Locate the session-clone machinery of the pandas tool."
executed_at: 2026-12-18T22:43:53.387Z
merged_from: [FW-003]
parent_id: null
depth: 0
---

# F024 — PythonPandasTool session clones: create_session_clone and redirect_to

## Summary

`PythonPandasTool.create_session_clone(dataset_manager=None)` builds a clone with `object.__new__` plus `AbstractTool.__init__`, sharing the source tool's `executor` and copying eagerly loaded DataFrames; `redirect_to(session_tool)` routes the shared tool to the clone for the current context through the `_REPL_REDIRECTS` ContextVar. An existing test asserts `clone._session_id != source._session_id` and has to shut down both `_worker_pool` objects by hand in a `finally`, which documents that a clone lazily owns a private pool and that the tool has no close API today.

## Citations

- wiki_page: `sym:packages/ai-parrot/src/parrot/tools/pythonpandas.py#PythonPandasTool.create_session_clone` (score 1.00)
  path: `packages/ai-parrot/src/parrot/tools/pythonpandas.py`
  symbol: `PythonPandasTool.create_session_clone` (L250-398 per wiki outline, not re-read)
  excerpt: |
    The clone shares the heavy infrastructure (library imports,
    executor) but gets its own ``locals`` / ``globals`` dicts so
    concurrent requests cannot overwrite each other's DataFrames.

- wiki_page: `sym:packages/ai-parrot/src/parrot/tools/pythonpandas.py#PythonPandasTool.redirect_to` (score 0.80)
  path: `packages/ai-parrot/src/parrot/tools/pythonpandas.py`
  symbol: `PythonPandasTool.redirect_to` (L231-248 per wiki outline)
  excerpt: |
    token = _REPL_REDIRECTS.set({**(_REPL_REDIRECTS.get() or {}), id(self): session_tool})
    try:
        yield session_tool
    finally:
        _REPL_REDIRECTS.reset(token)

- wiki_page: `sym:packages/ai-parrot/tests/repl_worker/test_callsites.py#TestPythonPandasToolWorkerSeeding.test_session_clone_gets_isolated_worker` (score 0.66)
  path: `packages/ai-parrot/tests/repl_worker/test_callsites.py`
  symbol: `test_session_clone_gets_isolated_worker` (L92-106 per wiki outline)
  excerpt: |
    clone = source.create_session_clone()
    try:
        assert clone._session_id != source._session_id
        value = await clone.get_var("my_df")
        pd.testing.assert_frame_equal(value, df)
    finally:
        if source._worker_pool is not None:
            await source._worker_pool.shutdown()
        if clone._worker_pool is not None:
            await clone._worker_pool.shutdown()

- wiki_page: `sym:packages/ai-parrot/tests/repl_worker/test_inprocess.py#test_pandas_clone_helpers_are_rebound_to_the_clone` (score 0.39)
  path: `packages/ai-parrot/tests/repl_worker/test_inprocess.py`

- wiki_page: `file:sdd/tasks/completed/TASK-5859-policy-routing-review-followups.md` (score 0.13)
  path: `sdd/tasks/completed/TASK-5859-policy-routing-review-followups.md`

## Notes

- `redirect_to` is a sync context manager on a ContextVar: any task created while it is set (pool maintenance, top-up) inherits the redirect map and therefore a reference to the clone. This supports the proposal's stage A item 5 (clean context for long-lived tasks).
- Tests that must keep passing or be updated: `test_callsites.py` (isolated worker per clone), `test_execution_policy_dispatch.py#test_pandas_session_clone_carries_policy_route`, `test_inprocess.py` clone tests.
- [cross-lane: type=read, intent=read create_session_clone L250-398 for which attributes are shared (executor, _worker_config) vs fresh (_session_id, _worker_pool)]
