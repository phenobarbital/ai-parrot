---
id: FW-003
query_id: Q007
type: wiki_query
intent: "Orient: can a ToolManager hold two instances of the same toolkit (tool-name prefix / namespace)?"
executed_at: 2026-12-11T18:48:00Z
duration_ms: 3000
parent_id: null
depth: 1
---

# FW-003 — Two instances of one toolkit class coexist only with different `tool_prefix` values

## Summary

The base machinery supports namespacing: `AbstractToolkit._resolve_tool_name` prepends
`tool_prefix + prefix_separator` to every generated tool name. `ToolManager.register_toolkit` treats
"same exact class AND same `tool_prefix`" as a re-registration: it is a silent no-op that keeps the FIRST
instance. So registering a second `GitToolkit` for another repository without a distinct prefix does
nothing — the second instance's tools never reach the LLM — while a distinct prefix per instance yields a
full, separately named tool set per repository (N × the GitToolkit tool count).

## Citations

- path: `packages/ai-parrot/src/parrot/tools/toolkit.py`
  lines: 576-595
  symbol: `AbstractToolkit._resolve_tool_name`
  wiki: `sym:packages/ai-parrot/src/parrot/tools/toolkit.py#AbstractToolkit._resolve_tool_name` (score=1.00)
  excerpt: |
    if not self.tool_prefix:
        return method_name
    prefix_with_sep = f"{self.tool_prefix}{self.prefix_separator}"
    if method_name.startswith(prefix_with_sep):
        return method_name
    return f"{prefix_with_sep}{method_name}"

- path: `packages/ai-parrot/src/parrot/tools/manager.py`
  lines: 1294-1302
  symbol: `ToolManager.register_toolkit`
  wiki: `sym:packages/ai-parrot/src/parrot/tools/manager.py#ToolManager.register_toolkit` (score=0.70; method spans L1294-1415)
  excerpt: |
    Re-registration is a no-op that keeps the FIRST registration: when a
    toolkit of the same exact class and the same ``tool_prefix`` is already
    registered, its registered tools are returned and nothing is mutated —
    a name or class is not even constructed. A name claimed by a DIFFERENT
    owner still raises ``ToolNameCollisionError``.

## Notes

- Related prior research on the same conventions: `file:sdd/state/FEAT-558/findings/F012-abstracttoolkit-conventions.md`
  (tool_prefix, exclude_tools, auto_open) and the spec `file:sdd/specs/databaseagent-prefix-aware-tools.spec.md`
  (an agent whose tool set is prefix-aware) — a precedent for prefix-namespaced toolkits.
- Not established by the wiki: whether `tool_prefix` can be set per *instance* (constructor kwarg) or only
  as a class attribute, and whether `GitToolkit` declares one.
- [cross-lane: type=grep, intent=in packages/ai-parrot/src/parrot/tools/toolkit.py and gittoolkit.py, check how `tool_prefix` is set (class attribute vs constructor kwarg) and whether GitToolkit defines one]
- [cross-lane: type=read, intent=read `GitHubReviewer.post_configure` (L1230-1293) to see how the reviewer adopts/registers its single GitToolkit and whether a pre-registered one wins]
