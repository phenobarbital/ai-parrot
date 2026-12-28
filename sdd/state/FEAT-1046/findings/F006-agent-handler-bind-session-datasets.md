---
id: F006
query_id: Q016
type: read
intent: "Read _bind_session_datasets and its call sites in the agent handler."
executed_at: 2026-12-18T22:43:53.387Z
merged_from: [FC-007]
parent_id: null
depth: 1
---

# F006 — _bind_session_datasets body, its callers and the end-of-request cleanup

## Summary

For a `PandasAgent`, each request binds the session DatasetManager (`session_dataset_manager_scope`), creates a clone (`create_session_clone`), binds it with `session_data_tool_scope` and (non-router agents) `redirect_to`, then wires `dm.set_on_change(lambda: self._sync_session_pandas(session_pandas_tool, dm))` and `dm.set_repl_locals_getter(session_pandas_tool.snapshot)`. All four scopes are synchronous context managers on the sync `ExitStack`; `post()`'s `finally` restores the tool manager and calls `turn_scope.close()`. Nothing awaits the clone's pool: after the scope closes the clone (and its lazily created `WorkerPool`, maintenance task and worker) is simply dropped. Streaming is awaited inline (`return await self._handle_stream_response(...)` at 2832) inside the same `try`, and the HITL-resume branch binds through the same `turn_scope`, so one close point at 3046 covers JSON, stream and resume responses.

## Citations

- path: `packages/ai-parrot-server/src/parrot/handlers/agent.py`
  lines: 1619-1622
  symbol: `_bind_session_datasets (manager scope + silenced callback)`
  excerpt: |
                turn_scope.enter_context(agent.session_dataset_manager_scope(user_dataset_manager))
                # Its callbacks still target the previous turn's discarded REPL clone; silence them for the
                # eviction below. This request's callbacks are wired once its clone exists.
                user_dataset_manager.set_on_change(_ignore_dataset_change)

- path: `packages/ai-parrot-server/src/parrot/handlers/agent.py`
  lines: 1639-1646
  symbol: `_bind_session_datasets (clone + tool scope)`
  excerpt: |
            original_pandas_tool = agent._get_python_pandas_tool()
            if original_pandas_tool:
                dm = user_dataset_manager or getattr(agent, "_dataset_manager", None)
                session_pandas_tool = original_pandas_tool.create_session_clone(
                    dataset_manager=dm,
                )
                # Bound to this request only; turn_scope unbinds it. The shared registry is never written.
                turn_scope.enter_context(agent.session_data_tool_scope(session_pandas_tool))

- path: `packages/ai-parrot-server/src/parrot/handlers/agent.py`
  lines: 1650-1654
  symbol: `_bind_session_datasets (redirect + DM callbacks)`
  excerpt: |
                    turn_scope.enter_context(original_pandas_tool.redirect_to(session_pandas_tool))
                # Point the sync callback and repl_locals at the session tool
                if dm:
                    dm.set_on_change(lambda: self._sync_session_pandas(session_pandas_tool, dm))
                    dm.set_repl_locals_getter(session_pandas_tool.snapshot)

- path: `packages/ai-parrot-server/src/parrot/handlers/agent.py`
  lines: 1662-1667
  symbol: `_bind_session_datasets (sync / no-REPL rebind)`
  excerpt: |
                if session_pandas_tool is not None:
                    self._sync_session_pandas(session_pandas_tool, user_dataset_manager)
                else:
                    # No REPL: re-point the DatasetManager's callbacks away from the previous turn's clone.
                    user_dataset_manager.set_on_change(agent._sync_dataframes_from_dm)
                    user_dataset_manager.set_repl_locals_getter(agent._get_repl_locals)

- path: `packages/ai-parrot-server/src/parrot/handlers/agent.py`
  lines: 2788-2795
  symbol: `post (HITL resume branch)`
  excerpt: |
                if hitl_response is not None:
                    # The resumed tool loop runs with the user's tools, as the suspended turn did. A second
                    # ask_human during it is suspended by the HumanInteractionInterrupt handler below, with
                    # this resume's dataset context.
                    await self._bind_session_datasets(
                        agent, request_session, dataset_context, turn_scope, evict_tables=False
                    )
                    return await self._handle_hitl_resume(

- path: `packages/ai-parrot-server/src/parrot/handlers/agent.py`
  lines: 2803-2807
  symbol: `post (normal path)`
  excerpt: |
                await self._bind_session_datasets(agent, request_session, dataset_context, turn_scope)
    
                self._turn_auth_pending = turn_scope.enter_context(collect_auth_requirements())
                turn_scope.enter_context(track_turn())
                async with agent.session(

- path: `packages/ai-parrot-server/src/parrot/handlers/agent.py`
  lines: 2831-2833
  symbol: `post (streaming awaited inline)`
  excerpt: |
                    if use_stream:
                        return await self._handle_stream_response(
                            bot=bot,

- path: `packages/ai-parrot-server/src/parrot/handlers/agent.py`
  lines: 3042-3046
  symbol: `post (finally: turn_scope.close)`
  excerpt: |
                # FEAT-146: Reset the current_web_session ContextVar
                try:
                    reset_current_web_session(_hitl_token)
                finally:
                    turn_scope.close()

- path: `packages/ai-parrot-server/src/parrot/handlers/agent.py`
  lines: 3779-3781
  symbol: `_handle_stream_response (detach event, ask_stream)`
  excerpt: |
            client_gone = False
            detach = asyncio.Event() if sse else None
            try:

## Notes

- Retention path independent of the pool: the session DatasetManager lives across turns (comment at 1620: 'Its callbacks still target the previous turn's discarded REPL clone') and holds STRONG references to the last clone through the `on_change` lambda (which also captures the handler `self`, hence the request) and the bound method `session_pandas_tool.snapshot`. The next turn replaces `on_change` first (1622) but the getter only at 1654/1667. Stage A.4 is therefore real work, and DatasetManager has no 'clear if still mine' API (FC-020).
- The proposal says the cleanup must be registered 'incluidas las reanudaciones': the resume branch (2792) already shares `turn_scope`, so converting that one stack to an async-aware close covers it. Not verified: whether a suspended HITL turn keeps a clone alive between the pausing request and the resuming one (each request creates a new clone here; `evict_tables=False` only preserves table frames).
- Not verified: the SSE path creates `detach = asyncio.Event()` (3780, FEAT-973 `client_gone`); if a detached stream keeps running after `post()` returns, `turn_scope.close()` at 3046 would run before the last REPL consumer. `_handle_stream_response` beyond line 3790 was not read - open question for the spec.
- `turn_scope.close()` sits in a nested `finally` after `reset_current_web_session`; an awaited pool shutdown added there runs during cancellation too, so it needs shielding/deadline as the proposal states.
