# HOTFIX-tool-source-documents-1: Collect tool sources and return them in the response

**Feature**: tool-source-documents — source_documents from retrieval tools
**Spec**: `sdd/briefs/tool-source-documents.brief.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: owner request 2026-12-14

---

## Context

A tool can attach `ToolResult.metadata["source_documents"]` today, but nobody reads it: the manager and the client
keep only `result.result`. This task defines the contract, collects the sources during the turn, and puts them in
`AIMessage.source_documents` together with those of the vector store. It also makes `ask_stream` return sources,
which it never did.

## Scope

1. Create `packages/ai-parrot/src/parrot/tools/sources.py`. Its module docstring states the contract (see the brief,
   "Assumptions"). It contains:
   - `SOURCE_DOCUMENTS_KEY = "source_documents"`;
   - a module `ContextVar` with the list of the current turn, default `None`;
   - `bind_tool_sources() -> tuple[list[dict], Token]` and `reset_tool_sources(token)`;
   - `record_tool_sources(metadata)`: appends the dicts under the key to the current list. It does nothing when no
     turn is bound, when the key is missing or when the value is not a list; it ignores entries that are not dicts. It
     never raises;
   - `merge_source_documents(*groups) -> list`: concatenates in order and drops duplicates. Entries may be dicts or
     `SourceDocument` objects and are returned as they came. Two entries are the same when `parent_document_id` (or
     else `source`, or else `filename`), `chunk_id`, `page_number` and `chunk_index` are equal. The first one wins.
2. `packages/ai-parrot/src/parrot/tools/manager.py`: call `record_tool_sources(meta)` just before each of the two
   `self._run_result_hooks(tool_name, out, meta)` calls (lines 2464 and 2877).
3. `packages/ai-parrot/src/parrot/bots/base.py`:
   - bind the list at the start of the turn in `ask`, `ask_stream` and `conversation`, and reset it in the same
     `finally` that resets `current_agent_name`;
   - add one private helper that sets `response.source_documents` (merge of vector store and tools) and
     `response.context_sources` (file names without repeats), and use it in the three methods;
   - `ask_stream`: call `set_vector_context_info` on the final message with the same arguments as `ask`, then the
     helper;
   - with `return_sources=False`, add no tool sources.
4. `packages/ai-parrot/src/parrot/bots/flows/agents/orchestrator.py:280`: merge `merged_sources` with the
   orchestrator's own sources through `merge_source_documents`, instead of replacing them.
5. Add the two test files below.

**NOT in scope**: producing sources in any real tool (tasks 2 and 3); `PandasAgent`, the database agent, voice bots and
`invoke()`; the `<metadata>` block of the prompt; `ToolCall`.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/tools/sources.py` | CREATE | Contract, per-turn collector, merge |
| `packages/ai-parrot/src/parrot/tools/manager.py` | MODIFY | Record the sources of each successful call |
| `packages/ai-parrot/src/parrot/bots/base.py` | MODIFY | Bind, merge and return in the three entry points |
| `packages/ai-parrot/src/parrot/bots/flows/agents/orchestrator.py` | MODIFY | Merge instead of replace |
| `packages/ai-parrot/tests/unit/tools/test_tool_sources.py` | CREATE | Collector and merge tests |
| `packages/ai-parrot/tests/unit/bots/test_tool_source_documents.py` | CREATE | Tests through the bot |

## Codebase Contract (Anti-Hallucination)

Verified on `origin/dev` at `b1f7a1ea38`.

### Verified Imports

```python
from parrot.models.responses import AIMessage, SourceDocument
from parrot.tools.abstract import ToolResult
from parrot.tools.manager import ToolManager
from parrot.tools.toolkit import AbstractToolkit
```

### Existing Signatures to Use

- `ToolManager.execute_tool(self, tool_name, parameters, ..., return_tool_result=False)`. The default mode keeps
  `out = result.result` (`manager.py:2449`); the full-result mode finishes in `_finish_abstract_tool_full_result`
  (`:2754`). Both call `_postprocess_result` and then `_run_result_hooks`, and only for successful results.
- `AIMessage.set_vector_context_info(used, context_length, search_results_count, search_type, score_threshold,
  sources, source_documents)` (`models/responses.py:334`). It **extends** `source_documents`.
- `SourceDocument` is a dataclass with `to_dict()` (`models/responses.py:32`).
- `bots/base.py`: `conversation` `:457` (sources `:839`), `ask` `:1404` (sources `:1979-1996`), `ask_stream` `:2384`
  (final message filled from `:3016`; `vector_meta` from `:2645`). Turn tokens: `current_agent_name.set` at `:553`,
  `:1506` and `:2466`; reset at `:587`, `:2363` and `:3171`.
- Offline stub client and bot: `packages/ai-parrot/tests/unit/bots/test_ask_stream_data_fill.py`.

### Does NOT Exist

- ~~`parrot.tools.sources`~~: this task creates it.
- ~~`ToolCall.metadata`~~: the model has no such field; do not add it.
- `ask_stream` has no `set_vector_context_info` call today.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/tools/sources.py", "action": "CREATE"},
    {"path": "packages/ai-parrot/src/parrot/tools/manager.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/bots/base.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/bots/flows/agents/orchestrator.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/unit/tools/test_tool_sources.py", "action": "CREATE"},
    {"path": "packages/ai-parrot/tests/unit/bots/test_tool_source_documents.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/tools/manager.py#ToolManager.execute_tool",
    "sym:packages/ai-parrot/src/parrot/tools/manager.py#ToolManager._finish_abstract_tool_full_result",
    "sym:packages/ai-parrot/src/parrot/tools/manager.py#ToolManager._run_result_hooks",
    "sym:packages/ai-parrot/src/parrot/bots/base.py#BaseBot.conversation",
    "sym:packages/ai-parrot/src/parrot/bots/base.py#BaseBot.ask",
    "sym:packages/ai-parrot/src/parrot/bots/base.py#BaseBot.ask_stream",
    "sym:packages/ai-parrot/src/parrot/models/responses.py#AIMessage.set_vector_context_info",
    "sym:packages/ai-parrot/src/parrot/models/responses.py#SourceDocument"
  ]
}
```

## Implementation Notes

- Do **not** use `add_result_hook`: `ToolManager.clone()` drops hooks, and sessions run on clones.
- Parallel tool calls run in child tasks. They copy the context but share the list, so appending works and rebinding
  the variable does not.
- Build the response from the local list returned by `bind_tool_sources()`, never from the `ContextVar`:
  `ask_stream` is an async generator and its consumer can change the context between two items.
- A nested turn (an agent used as a tool) binds its own list and restores the outer one when it ends.
- Entries must be dicts. The secrets guardrail redacts strings inside dicts and leaves dataclass instances as they are.
- `sources.py` must not import `parrot.bots` or `parrot.clients` (import cycle with `tools/manager.py`).

## Acceptance Criteria

- [ ] **AC-1**: With a tool that returns `metadata["source_documents"]`, `ask`, `ask_stream` and `conversation`
      return those sources in `AIMessage.source_documents`.
- [ ] **AC-2**: `ask_stream` returns the vector-store sources, equal to those of `ask` for the same question.
- [ ] **AC-3**: With both origins, the vector store goes first, and a passage found by both appears once.
- [ ] **AC-4**: Two concurrent turns on the same bot never see each other's sources. Parallel calls inside one turn
      are all collected.
- [ ] **AC-5**: A session `ToolManager.clone()` collects sources like the original.
- [ ] **AC-6**: `return_sources=False` returns no tool sources. A failed tool call adds none.
- [ ] **AC-7**: The value the model gets from the tool is the same with and without sources in the metadata.
- [ ] **AC-8**: The orchestrator in synthesis mode returns its own sources and those of its agents.
- [ ] **AC-9**: `ruff check` passes on the changed files, and the existing tests below pass unchanged.

## Validation Commands

- `PYTHONPATH=packages/ai-parrot/src pytest packages/ai-parrot/tests/unit/tools/test_tool_sources.py -q`
- `PYTHONPATH=packages/ai-parrot/src pytest packages/ai-parrot/tests/unit/bots/test_tool_source_documents.py -q`
- `PYTHONPATH=packages/ai-parrot/src pytest packages/ai-parrot/tests/unit/bots/test_ask_stream_data_fill.py -q`
- `PYTHONPATH=packages/ai-parrot/src pytest packages/ai-parrot/tests/test_orchestrator_agent.py -q`

## Test Specification

Offline. The stub client must call its tool through `self._execute_tool(...)`, so the test covers the real path.

`test_tool_sources.py`: record without a bound turn; malformed metadata; default and full-result mode; a clone;
parallel calls; two concurrent turns; nested binding; merge order, duplicates, and mixed dicts and objects.

`test_tool_source_documents.py`: AC-1 in the three entry points; AC-2 and AC-3 with `_build_vector_context`
replaced by a stub; AC-6; AC-7; AC-8.

## Agent Instructions

1. Work in this worktree only; verify every anchor above before editing.
2. `ruff check --fix` on the changed files; run the validation commands.
3. Commit only the listed files:
   `feat(tool-source-documents): HOTFIX-tool-source-documents-1 — return the sources of tools in AIMessage`.

## Completion Note

Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 · Duration: 380s · Tokens: 4653267 in / 17950 out

Delivered all six files listed. Task-tier validation: 45 passed (the four declared commands). Ruff clean on changed files.

Notes:
- The merge-tier sweep timed out (widened to unrelated voice/storage suites); it is not counted as green. Failures there are outside this task's files.
- Running the four declared test files in ONE pytest session in the order tool_sources, tool_source_documents, ask_stream_data_fill, orchestrator fails 10 tests: `tests/test_orchestrator_agent.py` pops `parrot.*` from `sys.modules` at collection, which splits class identity. Each file passes alone and in the engine's sorted order; the cause predates this task.
- `orchestrator.py` keeps one `B905` (`zip` without `strict`) that exists on origin/dev.
- Review: zero correction commits (review_ref recorded).
