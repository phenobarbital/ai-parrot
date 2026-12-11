---
id: FC-008
query_id: Q023
type: grep
intent: "Toolkit base machinery: tool-name generation, prefixes and collisions when the same toolkit class is registered twice."
executed_at: 2026-12-11T19:05:00Z
duration_ms: 0
parent_id: null
depth: 0
---

# FC-008 — Two GitToolkit instances in one ToolManager need distinct `tool_prefix` values

## Summary

`AbstractToolkit` has an opt-in `tool_prefix` (+ `prefix_separator`, default `_`) that renames every
generated tool to `<prefix>_<method>`. `ToolManager.register_toolkit` treats "same exact class AND
same `tool_prefix`" as a re-registration: it keeps the FIRST instance and registers nothing from the
second. `GitToolkit` sets no prefix, so a second unprefixed `GitToolkit` is silently dropped (a
warning only). With distinct prefixes the two instances coexist, but the LLM then sees the whole tool
surface twice (23 tools per instance) and the reviewer's `find_registered_toolkit(GitToolkit)` /
single `self.git_toolkit` attribute would pick just one of them.

## Citations

- path: `packages/ai-parrot/src/parrot/tools/toolkit.py`
  lines: 273-288
  symbol: `AbstractToolkit.tool_prefix`
  excerpt: |
    #: Namespace applied to every tool exposed by this toolkit.
    #: When set, every tool name is rewritten as
    #: ``f"{tool_prefix}{prefix_separator}{method_name}"``. ...
    tool_prefix: str | None = None

    #: Separator inserted between ``tool_prefix`` and the method name.
    prefix_separator: str = "_"

- path: `packages/ai-parrot/src/parrot/tools/manager.py`
  lines: 1294-1302
  symbol: `ToolManager.register_toolkit`
  excerpt: |
    def register_toolkit(self, toolkit: Union[str, "AbstractToolkit", type], **kwargs) -> List[AbstractTool]:
        """
        Register all tools from a toolkit.

        Re-registration is a no-op that keeps the FIRST registration: when a
        toolkit of the same exact class and the same ``tool_prefix`` is already
        registered, its registered tools are returned and nothing is mutated —
        a name or class is not even constructed. A name claimed by a DIFFERENT
        owner still raises ``ToolNameCollisionError``.

- path: `packages/ai-parrot/src/parrot/tools/manager.py`
  lines: 985-1001
  symbol: `ToolManager (tool registration collision branch)`
  excerpt: |
    if tool_name in self._tools:
        ...
        from_prefixed_toolkit = bool(getattr(tool, "_from_prefixed_toolkit", False))
        if from_prefixed_toolkit:
            raise ToolNameCollisionError(...)
        self.logger.warning(f"Tool '{tool_name}' is already registered.")
        return

- path: `packages/ai-parrot/src/parrot/tools/manager.py`
  lines: 2983-2986
  symbol: `ToolManager._match_registered_toolkit`
  excerpt: |
    def _match_registered_toolkit(self, toolkit_cls: type, tool_prefix: Optional[str]) -> Optional["AbstractToolkit"]:
        ...
            if type(owner) is toolkit_cls and owner.tool_prefix == tool_prefix:

- path: `packages/ai-parrot/src/parrot/bots/github_reviewer.py`
  lines: 676-722
  symbol: `_SYSTEM_PROMPT`
  excerpt: |
    ## Tool Use Guide

    When reviewing the PR diff, you have three tools to pull additional
    context from the repository. Use them sparingly — the cap is 5 calls
    per review.

    - ``get_file_content_at_ref(path, ref, start_line?, end_line?)`` —
    ...
    - ``search_repo_code(query)`` — search the PR's repository for a

## Notes

- The reviewer's system prompt names the context tools by their UNPREFIXED names
  (`get_file_content_at_ref`, `compare_pr_versions`, `search_repo_code`) and documents them WITHOUT a
  `repository` argument, i.e. the LLM is taught to rely on the toolkit's default repository. Prefixed
  per-repo instances would break those names; a single multi-repo toolkit would need the prompt (or
  the per-review tool binding) to tell the LLM which `repository` to pass when the PR is not in the
  default repo. How the LLM-facing tool calls are bound to the PR's repository during a review (lines
  2331-2436 pass `repository=repo` from wrapper methods) was not traced end to end.
- Whether `tool_prefix` can be set per INSTANCE via constructor kwarg (vs class attribute) was not
  verified; `register_toolkit` reads `kwargs.get("tool_prefix", getattr(toolkit_class, "tool_prefix", None))`
  (manager.py:1344) for the class/str input forms.
- [cross-lane: type=wiki_query, intent=documented guidance on tool_prefix and multi-instance toolkits (wiki/tools)]
