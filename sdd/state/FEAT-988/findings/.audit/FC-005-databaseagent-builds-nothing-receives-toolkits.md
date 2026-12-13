---
id: FC-005
query_id: Q007
type: read
intent: "DatabaseAgent: how toolkits are constructed/configured and whether a per-request context exists."
executed_at: 2026-12-08T00:45:00Z
duration_ms: 0
parent_id: null
depth: 0
lane_id: FC-005
---

# FC-005 — `DatabaseAgent` receives ready-made toolkits and shares them across requests; schema scope is merged at configure time

## Summary

`DatabaseAgent.__init__` takes `toolkits: Optional[List[DatabaseToolkit]]` and stores them; it does not build
them. `configure()` merges every toolkit's `allowed_schemas` into one `SchemaQueryRouter`, keys each toolkit as
`f"{database_type}_{primary_schema}"`, creates a cache partition per toolkit, wires the schema plane, and calls
`tk.start()` (which pre-warms `tk.tables`). All of that is instance state computed once per agent, not per
request or per user.

## Citations

- path: `packages/ai-parrot/src/parrot/bots/database/agent.py`
  lines: 203-224
  symbol: `DatabaseAgent.__init__`
  excerpt: |
    def __init__(
        ...
        toolkits: Optional[List[DatabaseToolkit]] = None,
    ...
    self.toolkits: List[DatabaseToolkit] = toolkits or []

- path: `packages/ai-parrot/src/parrot/bots/database/agent.py`
  lines: 340-382
  symbol: `DatabaseAgent.configure`
  excerpt: |
    self.query_router = SchemaQueryRouter(primary_schema=primary_schema, allowed_schemas=allowed_schemas)
    for tk in self.toolkits:
        tk_id = f"{tk.database_type}_{tk.primary_schema}"
        self._toolkit_map[tk_id] = tk
        ...
        partition = self.cache_manager.create_partition(CachePartitionConfig(**config_kwargs))
        tk.cache_partition = partition
        ...
        await tk.start()

## Notes

- Data-catalog meaning: **constraint**. The agent's router, cache partitions and prompt context are built from
  the toolkit's static schema list, shared by every user of the agent. A per-user catalog view cannot be
  expressed by mutating `allowed_schemas` / `tables` on the shared toolkit; the filter has to be applied per
  call (in `_pre_execute` and inside `search_schema` / the SQL gate), and the shared metadata cache must not be
  what decides visibility (a table cached for one user is still in the cache for the next).
- Line 83 of `agent.py` lists `"permission_context"` among names in a set near the top of the module (context
  not read); the agent passes kwargs through `ask()` (line 588), so a context does reach tool execution through
  the normal `AbstractTool.execute` path of FC-001.
- The system prompt of the agent (line 548, `create_system_prompt`) is built from schema knowledge; whether it
  embeds table lists that would leak uncatalogued tables was not read.
  [cross-lane: type=read, intent=DatabaseAgent.create_system_prompt and DatabaseAgentToolkit — do they inject schema/table names into the prompt independently of search_schema]
