---
id: F004
query_id: Q014
type: read
intent: "Read create_session_clone and the DatasetManager binding code in pythonpandas.py."
executed_at: 2026-12-18T22:43:53.387Z
merged_from: [FC-005]
parent_id: null
depth: 1
---

# F004 — create_session_clone: what a clone copies, shares and owns

## Summary

The clone is built with `object.__new__` + `AbstractTool.__init__` (skipping `PythonREPLTool.__init__`). It SHARES by reference: `_repl_executor` (the source tool's thread pool), `_worker_config` (the same `WorkerConfig` object), `_code_sanitizer`, `args_schema`, `_policy_route`. It OWNS: a new `_session_id` (`pythonrepl-<uuid4>`), `_worker_pool = None` (its own pool is created lazily on first worker touch), `_inprocess_handle = None`, and its DatasetManager reference (`_dataset_manager = dm`). `_get_worker_handle()` re-seeds DataFrames when the handle identity changes; `redirect_to()` binds source->clone in the `_REPL_REDIRECTS` ContextVar for the current context only.

## Citations

- path: `packages/ai-parrot/src/parrot/tools/pythonpandas.py`
  lines: 280-283
  symbol: `PythonPandasTool.create_session_clone (construction)`
  excerpt: |
            clone = object.__new__(PythonPandasTool)
            AbstractTool.__init__(
                clone,
                name=self.name,

- path: `packages/ai-parrot/src/parrot/tools/pythonpandas.py`
  lines: 302-303
  symbol: `create_session_clone (dataset manager)`
  excerpt: |
            clone._dataset_manager = dm
            clone._df_guide_cache = ""

- path: `packages/ai-parrot/src/parrot/tools/pythonpandas.py`
  lines: 324
  symbol: `create_session_clone (shared executor)`
  excerpt: |
            clone._repl_executor = self._repl_executor

- path: `packages/ai-parrot/src/parrot/tools/pythonpandas.py`
  lines: 336-339
  symbol: `create_session_clone (worker identity)`
  excerpt: |
            clone._session_id = f"pythonrepl-{_uuid.uuid4().hex}"
            clone._worker_config = getattr(self, "_worker_config", None)
            clone._worker_pool = None
            clone._pending_worker_reset = False

- path: `packages/ai-parrot/src/parrot/tools/pythonpandas.py`
  lines: 344-345
  symbol: `create_session_clone (execution mode)`
  excerpt: |
            clone._execution_mode = getattr(self, "_execution_mode", "worker")
            clone._inprocess_handle = None

- path: `packages/ai-parrot/src/parrot/tools/pythonpandas.py`
  lines: 188-193
  symbol: `PythonPandasTool._get_worker_handle (reseed on handle swap)`
  excerpt: |
            handle = await super()._get_worker_handle()
            if id(handle) != self._seeded_worker_handle_id:
                self._seeded_df_names = set()
                self._seeded_worker_handle_id = id(handle)
            new_names = set(self.df_locals) - self._seeded_df_names
            if new_names:

- path: `packages/ai-parrot/src/parrot/tools/pythonpandas.py`
  lines: 225-228
  symbol: `PythonPandasTool.active_instance`
  excerpt: |
        def active_instance(self) -> "PythonPandasTool":
            """Return the instance serving this tool in the current context: a bound session clone, or ``self``."""
            redirects = _REPL_REDIRECTS.get()
            return redirects.get(id(self), self) if redirects else self

- path: `packages/ai-parrot/src/parrot/tools/pythonpandas.py`
  lines: 244-248
  symbol: `PythonPandasTool.redirect_to`
  excerpt: |
            token = _REPL_REDIRECTS.set({**(_REPL_REDIRECTS.get() or {}), id(self): session_tool})
            try:
                yield session_tool
            finally:
                _REPL_REDIRECTS.reset(token)

## Notes

- Because `_worker_config` is shared by reference, 'fijar cero reservas ... sin mutar el objeto del tool original' requires a copied config on the clone (WorkerConfig is a Pydantic model, FC-015).
- The clone's pool is passed the SHARED `_repl_executor`, sized once for ONE pool (ceiling + prewarm threads, FC-003); N live per-turn pools multiply the blocking readers on it. A turn-end close must not shut this executor down (the clone does not own it) - matches the proposal's 'conservar el executor prestado'.
- `_seeded_df_names` / `_seeded_worker_handle_id` (188-207) is the existing 'seguimiento de datos ya enviados' that stage B must invalidate on a new turn of the same session.
- Lines 346-460 (rest of the clone body, namespace copy) were not read.
