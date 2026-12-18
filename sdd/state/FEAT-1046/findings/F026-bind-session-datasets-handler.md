---
id: F026
query_id: Q005
type: wiki_query
intent: "Find the handler path that binds per-request session datasets."
executed_at: 2026-12-18T22:43:53.387Z
merged_from: [FW-005]
parent_id: null
depth: 0
---

# F026 — AgentTalk._bind_session_datasets: the per-turn binding point

## Summary

`AgentTalk._bind_session_datasets(agent, request_session, dataset_context, turn_scope: contextlib.ExitStack, *, evict_tables=True)` is the only wiki-indexed place that binds a session DatasetManager and REPL clone to a `PandasAgent` for one request. `turn_scope` is a synchronous `contextlib.ExitStack`, so it cannot await a pool shutdown; the proposal's `AsyncExitStack` change alters this signature and every caller. The method's own comment confirms that DatasetManager callbacks keep pointing at the previous turn's discarded clone until re-wired.

## Citations

- wiki_page: `sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._bind_session_datasets` (score 1.00)
  path: `packages/ai-parrot-server/src/parrot/handlers/agent.py`
  symbol: `AgentTalk._bind_session_datasets` (L1582-1667 per wiki outline, not re-read)
  excerpt: |
    turn_scope: Exit stack that unbinds the catalog and restores the REPL tool.
    evict_tables: Drop table frames left by the previous turn; ``False`` when resuming a turn.

- path: `packages/ai-parrot-server/src/parrot/handlers/agent.py`
  symbol: `AgentTalk._bind_session_datasets`
  excerpt: |
    turn_scope.enter_context(agent.session_dataset_manager_scope(user_dataset_manager))
    # Its callbacks still target the previous turn's discarded REPL clone; silence them for the
    # eviction below. This request's callbacks are wired once its clone exists.

## Notes

- Docstring: "The caller holds the agent's HTTP request lock" — a per-agent request lock already serialises this binding; stage B's per-session turn lock has to be reconciled with it.
- Related symbols named by the excerpt: `PandasAgent.session_dataset_manager_scope`, `user_objects_handler.configure_dataset_manager`, `_filter_datasets_for_user` (PBAC filter runs before the clone is bound, matching the proposal's "revalidar identidad, permisos y fuentes").
- The wiki returned no page for `PandasAgent._catalog_snapshot_operation`.
- [cross-lane: type=grep, intent=list every caller of _bind_session_datasets and where turn_scope is created/closed for streaming and resume paths]
- [cross-lane: type=read, intent=read bots/data.py _catalog_snapshot_operation for the direct-call clone path]
