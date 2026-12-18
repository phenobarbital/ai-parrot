---
id: F008
query_id: Q018
type: read
intent: "Read _catalog_snapshot_operation and neighbours."
executed_at: 2026-12-18T22:43:53.387Z
merged_from: [FC-009]
parent_id: null
depth: 1
---

# F008 — _catalog_snapshot_operation: direct-call mirror manager + REPL clone

## Summary

The method yields untouched when no snapshot cache/policy exists. If a session DatasetManager is already bound (handler path) it adopts THAT manager in place and creates NO clone. Only a direct call (no bound manager) builds a private mirror (`_build_direct_mirror(own)`), binds it, creates a clone from the shared tool, binds it with `session_data_tool_scope` / `redirect_to`, and wires `manager.set_on_change(self._sync_dataframes_from_dm)` and `manager.set_repl_locals_getter(clone.snapshot)`. Scopes live on a sync `contextlib.ExitStack` inside the async context manager; the `finally` only calls `_release_snapshots(manager)`. The clone's pool is never shut down here either. The agent's `cleanup()` (870-875) closes catalog snapshots and calls `super().cleanup()` - no REPL pool handling.

## Citations

- path: `packages/ai-parrot/src/parrot/bots/data.py`
  lines: 944-948
  symbol: `_catalog_snapshot_operation (early exits)`
  excerpt: |
            policy = self._effective_cache_policy()
            own = self.__dict__.get("_agent_dataset_manager")
            if self.__dict__.get("_catalog_snapshot_cache") is None or policy is None:
                yield
                return

- path: `packages/ai-parrot/src/parrot/bots/data.py`
  lines: 957-966
  symbol: `_catalog_snapshot_operation (mirror + clone)`
  excerpt: |
                    manager = await self._build_direct_mirror(own)
                    scope.enter_context(self.session_dataset_manager_scope(manager))
                    shared_tool = self._get_python_pandas_tool()
                    if shared_tool is not None:
                        clone = shared_tool.create_session_clone(dataset_manager=manager)
                        scope.enter_context(self.session_data_tool_scope(clone))
                        if not self._dataset_router_enabled:
                            scope.enter_context(shared_tool.redirect_to(clone))
                        manager.set_on_change(self._sync_dataframes_from_dm)
                        manager.set_repl_locals_getter(clone.snapshot)

- path: `packages/ai-parrot/src/parrot/bots/data.py`
  lines: 967-972
  symbol: `_catalog_snapshot_operation (pin/adopt/release)`
  excerpt: |
                self._pin_snapshots(manager)
                try:
                    await self._adopt_catalog_snapshots(manager)
                    yield
                finally:
                    self._release_snapshots(manager)

- path: `packages/ai-parrot/src/parrot/bots/data.py`
  lines: 2667-2668
  symbol: `ask path (refresh stack)`
  excerpt: |
                await _refresh_stack.enter_async_context(self._catalog_snapshot_operation())
                await _refresh_stack.enter_async_context(self._refresh_operation())

- path: `packages/ai-parrot/src/parrot/bots/data.py`
  lines: 3739-3745
  symbol: `session_data_tool_scope`
  excerpt: |
        def session_data_tool_scope(self, pandas_tool: Optional[PythonPandasTool]) -> Iterator[None]:
            """Use ``pandas_tool`` as this request's REPL without registering it anywhere (router-enabled agents)."""
            token = self._session_pandas_tool_var.set(pandas_tool)
            try:
                yield
            finally:
                self._session_pandas_tool_var.reset(token)

- path: `packages/ai-parrot/src/parrot/bots/data.py`
  lines: 3749-3757
  symbol: `_get_python_pandas_tool`
  excerpt: |
            if (session_tool := self._session_pandas_tool_var.get()) is not None:
                return session_tool
            registered = next(
                (tool for tool in self.tool_manager.get_tools() if isinstance(tool, PythonPandasTool)),
                None,
            )
            if registered is not None:
                return registered
            return next((tool for tool in self._deferred_data_tools if isinstance(tool, PythonPandasTool)), None)

- path: `packages/ai-parrot/src/parrot/bots/data.py`
  lines: 870-875
  symbol: `cleanup`
  excerpt: |
        async def cleanup(self) -> None:
            """Drain an owned snapshot cache, then run the inherited cleanup. A borrower never terminates refresh."""
            try:
                await self._close_catalog_snapshots()
            finally:
                await super().cleanup()

## Notes

- The proposal's 'si ya hay un clon ligado, respetar al propietario exterior' is already structurally true: the clone is created only in the `else` branch (no bound session manager). The gap is that this branch has no close for the clone it owns.
- Being an `asynccontextmanager`, the `finally` at 971-972 can await a tool close directly; `_refresh_stack` (2667) is already an async exit stack.
- The clone's session var is a per-agent ContextVar (`_session_pandas_tool_var`); a pool task created under this scope inherits it (FC-001, FC-011).
