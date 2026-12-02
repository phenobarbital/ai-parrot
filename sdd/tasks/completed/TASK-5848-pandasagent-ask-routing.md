# TASK-5848: PandasAgent — route `ask()` through the dataset router

**Feature**: FEAT-931 — PandasAgent Latency Reduction & Optional DatasetManager Router
**Spec**: `sdd/specs/pandas-agent-latency-and-dataset-router.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: L (4-8h)
**Depends-on**: TASK-5847, TASK-5843
**Assigned-to**: unassigned

---

## Context

Spec §2 "Request precedence and supported providers" (Module 3; ledger issues `338233bd0d18`, `38db8436fa6f`).
TASK-5847 built the router's parts; this task adds the single request-preparation helper that applies the four
precedence rules and wires it into `PandasAgent.ask()`. TASK-5849 reuses the same helper for streaming.

---

## Scope

- Add `PandasAgent._prepare_routed_request()` returning a `RoutedRequest` with the request-local decision.
- In `ask()`: resolve the effective client (per-call `llm=` included) BEFORE the system prompt is built, call
  the helper, and build the prompt and the client kwargs from its result.
- Router enabled + client without `supports_enforced_request_tools` → `ValueError` before any classifier or
  provider call and before any registry mutation, even when `use_tools=False`.
- Caller `use_tools=False` wins over every route; no classifier call; no overlay; explicit schema preserved.
- `CONVERSATIONAL`: `use_tools=False`, no forced `PandasAgentResponse`, one-line dataset catalog summary in the prompt.
- `NON_DATA_TOOLS`: tools stay on, no data bundle, no forced `PandasAgentResponse`.
- `DATA_ANALYSIS`: `llm_kwargs["tools"] = self._collect_deferred_data_tools()`; `return_structured=False` preserved.
- Extend `test_pandasagent_dataset_router.py`.

**NOT in scope**: `ask_stream()` and `_client_uses_split_structured_with_tools` (TASK-5849); `handlers/agent.py`
(TASK-5850). With `dataset_router=False` the helper returns the caller's options untouched.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/bots/data.py` | MODIFY | `RoutedRequest`, `_prepare_routed_request`, `ask()` wiring |
| `packages/ai-parrot/tests/bots/test_pandasagent_dataset_router.py` | MODIFY | `ask()` routing tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.bots.data import PandasAgent, PandasAgentResponse, DataToolRoute, DataRouteDecision  # DataToolRoute/DataRouteDecision: after TASK-5847
from parrot.clients.google.client import GoogleGenAIClient  # supports_enforced_request_tools = True after TASK-5843
from parrot.clients.base import AbstractClient  # supports_enforced_request_tools = False (TASK-5841)
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/bots/data.py (line numbers as of dev before TASK-5847; re-locate by text)
async def ask(self, question: str, session_id=None, user_id=None, use_conversation_history: bool = True,
              memory=None, ctx=None, structured_output: Optional[Any] = None, output_mode: Any = None,
              format_kwargs: dict = None, return_structured: bool = True, use_tools: bool = True,
              **kwargs) -> AIMessage: ...  # line 1608
    # ~1697: rendered_history, compaction_result = await self.render_context_history(conversation_history)
    # ~1741: output_mode = self._apply_default_output_mode(output_mode)      (output mode is final here)
    # line 1795: system_prompt = await self.create_system_prompt(..., tools_enabled=use_tools, **kwargs)
    # line 1851: if new_llm := kwargs.pop("llm", None):
    # line 1852:     self.configure_llm(llm=new_llm, **kwargs.pop("llm_config", {}))   # return value DISCARDED today
    # line 1862: async with self._llm as client:
    # line 1863: llm_kwargs = {"prompt": ..., "history": rendered_history, "use_tools": use_tools}
    # line 1898: if return_structured and structured_output is None and self._is_conversational_query(question):
    # line 1905: if structured_output: ... elif return_structured: ... PandasAgentResponse
    # line 1935: if use_tools and structured_cfg is not None and self._client_uses_split_structured_with_tools(client):
    # line 1945: response: AIMessage = await client.ask(**llm_kwargs)
def _with_prompt_addition(self, system_prompt, addition): ...  # used throughout ask()

# after TASK-5847
self._dataset_router_enabled: bool
def _collect_deferred_data_tools(self) -> List[AbstractTool]: ...
async def _route_data_tools(self, question, *, rendered_history=None, output_mode=None,
                            structured_output=None, client=None) -> DataRouteDecision: ...

# packages/ai-parrot/src/parrot/interfaces/tools.py
def configure_llm(self, llm=None, **kwargs) -> AbstractClient: ...  # line 518 — returns the client, never assigns self._llm
```

### Does NOT Exist
- ~~`PandasAgent._prepare_routed_request`~~ / ~~`RoutedRequest`~~ — created by this task.
- ~~registering the data bundle on `self.tool_manager` for the duration of a call~~ — rejected alternative in the spec's Decisions.
- ~~`client.supports_request_tools`~~ — the attribute is `supports_enforced_request_tools`; a `tools` parameter on `ask()` is NOT evidence of support.
- ~~`DatasetManager.catalog_summary()`~~ — build the one-line summary from `self._dataset_manager` data you verify exists (see FILL IN).

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/bots/data.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/bots/test_pandasagent_dataset_router.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/bots/data.py#PandasAgent.ask",
    "sym:packages/ai-parrot/src/parrot/bots/data.py#PandasAgent._route_data_tools",
    "sym:packages/ai-parrot/src/parrot/bots/data.py#PandasAgent._collect_deferred_data_tools",
    "sym:packages/ai-parrot/src/parrot/interfaces/tools.py#ToolInterface.configure_llm",
    "sym:packages/ai-parrot/src/parrot/clients/base.py#AbstractClient"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- ONE effective client per call: the client validated by the helper, the client the classifier invokes and the
  client that receives `ask(**llm_kwargs)` must be the same object. Today `ask()` discards the client returned
  by `configure_llm`; resolve `effective_llm` once (`self.configure_llm(...)` if `llm=` was passed, else
  `self._llm`) and use `async with effective_llm as client`. Recheck the capability on that object.
- The prompt (`tools_enabled=`) and the client kwargs come from the SAME `RoutedRequest`.
- History is loaded once; the helper receives `rendered_history`.
- Persistent `self.tool_manager` is never mutated by routing — assert `dict(agent.tool_manager._tools)` in tests.
- The existing "conversational → skip forced structured output" block (data.py:1898) stays for router-disabled
  agents; with the router on, the decision comes from `RoutedRequest.return_structured`.

---

## Implementation Blueprint

### Steps (in order)
1. Add `RoutedRequest` and `_prepare_routed_request` — *why*: one helper shared by `ask()` and the stream hook.
2. Move effective-client resolution above the prompt build in `ask()` and call the helper — *why*: spec rule 1.
3. Build the prompt and `llm_kwargs` from the result — *why*: spec rule 4.
4. Append the tests.

### `packages/ai-parrot/src/parrot/bots/data.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c -F 'class PandasAgent(IntentRouterMixin, BasicAgent):' packages/ai-parrot/src/parrot/bots/data.py)
# BEFORE — insert above `class PandasAgent(IntentRouterMixin, BasicAgent):` (below DataRouteDecision from TASK-5847)
class RoutedRequest(BaseModel):
    """Request-local outcome of the dataset router for one ask()/ask_stream() call."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    route: Optional[DataToolRoute] = None  # None = router disabled or skipped (caller use_tools=False)
    use_tools: bool
    return_structured: bool
    structured_output: Optional[Any] = None
    request_tools: Optional[List[Any]] = None  # None = send no `tools` overlay key
    prompt_addition: Optional[str] = None


```
```python
# occurrences: 1 (verified: grep -c -F 'async def ask(' packages/ai-parrot/src/parrot/bots/data.py)
# BEFORE — insert above the `@with_call_identity`-style decorators / `async def ask(` of PandasAgent
# (verified: data.py:1608 — keep any decorator attached to ask()).
    async def _prepare_routed_request(
        self,
        question: str,
        *,
        client: Any,
        rendered_history: Optional[Sequence[Any]],
        output_mode: Any,
        use_tools: bool,
        structured_output: Optional[Any],
        return_structured: bool,
    ) -> RoutedRequest:
        """Apply the dataset-router precedence rules (spec §2) and return this request's options."""
        if not self._dataset_router_enabled:
            return RoutedRequest(
                use_tools=use_tools, return_structured=return_structured, structured_output=structured_output
            )
        # Rule 1 — supported client, checked before anything else (even when tools are disabled).
        if not getattr(client, "supports_enforced_request_tools", False):
            raise ValueError(
                f"{type(self).__name__}: dataset_router=True requires an LLM client with enforced request tools; "
                f"{type(client).__name__} does not support them. Use a Google client or set dataset_router=False."
            )
        # Rule 2 — the caller's use_tools=False wins: no classifier, no overlay, explicit schema preserved.
        if not use_tools:
            return RoutedRequest(
                use_tools=False, return_structured=return_structured, structured_output=structured_output
            )
        # Rule 3 — classify (explicit schema / visual modes short-circuit inside _route_data_tools).
        decision = await self._route_data_tools(
            question,
            rendered_history=rendered_history,
            output_mode=output_mode,
            structured_output=structured_output,
            client=client,
        )
        if decision.route == DataToolRoute.CONVERSATIONAL:
            return RoutedRequest(
                route=decision.route,
                use_tools=False,
                return_structured=False,
                structured_output=structured_output,
                prompt_addition=self._dataset_catalog_summary(),
            )
        if decision.route == DataToolRoute.NON_DATA_TOOLS:
            return RoutedRequest(
                route=decision.route, use_tools=True, return_structured=False, structured_output=structured_output
            )
        return RoutedRequest(
            route=DataToolRoute.DATA_ANALYSIS,
            use_tools=True,
            return_structured=return_structured,
            structured_output=structured_output,
            request_tools=self._collect_deferred_data_tools(),
        )

    def _dataset_catalog_summary(self) -> Optional[str]:
        """Return a one-line dataset inventory for tool-less turns, or ``None`` when there are no datasets."""
        # FILL IN: one line listing dataset names (and descriptions when cheap) from self._dataset_manager —
        # verify the accessor you use exists in tools/dataset_manager/tool.py (e.g. list_dataframes(), used at
        # handlers/agent.py:1942) — bounded by spec M3 "compact 1-line dataset catalog summary".
```
**Why this shape**: the four `if` blocks are the four rules of spec §2 in order; nothing else decides routing.
`return_structured=False` on the two non-analytical routes means "no FORCED `PandasAgentResponse`" — an explicit
`structured_output` still travels in the result and is applied by `ask()`.

```python
# occurrences: 1 (verified: grep -c -F 'system_prompt = await self.create_system_prompt(' packages/ai-parrot/src/parrot/bots/data.py)
# In ask(): BEFORE the comment block that precedes `system_prompt = await self.create_system_prompt(` (verified: data.py:1793-1795) insert:
            effective_llm = self._llm
            if new_llm := kwargs.pop("llm", None):
                effective_llm = self.configure_llm(llm=new_llm, **kwargs.pop("llm_config", {}))
            routed = await self._prepare_routed_request(
                question,
                client=effective_llm,
                rendered_history=rendered_history,
                output_mode=output_mode,
                use_tools=use_tools,
                structured_output=structured_output,
                return_structured=return_structured,
            )
            use_tools = routed.use_tools
            return_structured = routed.return_structured
# occurrences: 1 (verified: grep -c -F 'if new_llm := kwargs.pop("llm", None):' packages/ai-parrot/src/parrot/bots/data.py)
# DELETE the old block (verified: data.py:1850-1852: `# Configure LLM if needed` / `if new_llm := ...` / `self.configure_llm(...)`).
# occurrences: 1 (verified: grep -c -F 'async with self._llm as client:' packages/ai-parrot/src/parrot/bots/data.py)
# REPLACE `async with self._llm as client:` (verified: data.py:1862) with:
            async with effective_llm as client:
# occurrences: 1 (verified: grep -c -F 'response: AIMessage = await client.ask(**llm_kwargs)' packages/ai-parrot/src/parrot/bots/data.py)
# BEFORE `response: AIMessage = await client.ask(**llm_kwargs)` (verified: data.py:1945) insert:
                if routed.request_tools is not None:
                    llm_kwargs["tools"] = routed.request_tools
```
- FILL IN: append `routed.prompt_addition` to `system_prompt` with `self._with_prompt_addition` right after the
  prompt is created (before the output-mode additions).
- FILL IN: `create_system_prompt(**kwargs)` no longer receives `llm`/`llm_config` — confirm it never read them.
- FILL IN: if `async with` enters a different object than `effective_llm` (`client is not effective_llm`),
  re-check `supports_enforced_request_tools` on `client` — bounded by spec rule 1 "Recheck after client replacement".

### `packages/ai-parrot/tests/bots/test_pandasagent_dataset_router.py` (MODIFY)
```python
# AFTER — append at end of file (file created by TASK-5847)
# FILL IN: `_capturing_google_client()` — a GoogleGenAIClient-compatible fake with
# supports_enforced_request_tools=True whose ask() records kwargs and returns a canned AIMessage, and
# `_unsupported_client()` with the flag False.


@pytest.mark.asyncio
async def test_pandas_agent_router_conversational_skips_tools_and_schema(sample_sales_df) -> None:
    """The self-introduction and 'what can you do?' send use_tools=False, no `tools`, no PandasAgentResponse
    schema, 0 router LLM calls, a dataset catalog line in the prompt, and leave tool_manager unmutated."""
    # FILL IN


@pytest.mark.asyncio
async def test_pandas_agent_router_data_analysis_injects_dm_tools(sample_sales_df) -> None:
    """An analytical question sends tools=[python_repl_pandas, ..., dataset_*] per call, keeps
    PandasAgentResponse, and leaves tool_manager unmutated."""
    # FILL IN


@pytest.mark.asyncio
async def test_pandas_agent_router_non_data_tools_omits_dm_tools(sample_sales_df) -> None:
    """NON_DATA_TOOLS: use_tools=True, no `tools` overlay, no forced schema; persistent non-data tools remain."""
    # FILL IN


@pytest.mark.asyncio
async def test_router_rejects_unsupported_effective_client(sample_sales_df) -> None:
    """Unsupported configured client AND unsupported per-call `llm=` override raise ValueError before any
    classifier/provider call and before registry mutation — also with use_tools=False. A router-disabled agent
    with the same client still works."""
    # FILL IN


@pytest.mark.asyncio
@pytest.mark.parametrize("question", ["hello", "what does EBITDA mean in the glossary?", "total sales by month"])
async def test_router_respects_caller_tool_disable(sample_sales_df, question: str) -> None:
    """use_tools=False → zero declarations, no overlay, no classifier call (stub would time out if called),
    regardless of explicit schema or visual output mode."""
    # FILL IN


@pytest.mark.asyncio
async def test_router_preserves_output_overrides(sample_sales_df) -> None:
    """Explicit schema survives use_tools=False; return_structured=False survives DATA_ANALYSIS; a visual mode
    forces DATA_ANALYSIS only when tools are permitted."""
    # FILL IN


@pytest.mark.asyncio
async def test_pandas_agent_concurrent_conversational_and_analytical_turns(sample_sales_df) -> None:
    """A greeting and an analytical query run concurrently on one agent: the greeting gets 0 tools, the
    analytical call gets the data bundle; tool_manager is unchanged afterwards."""
    # FILL IN


@pytest.mark.asyncio
async def test_pandas_agent_deferred_tool_policy_denial_ask(sample_sales_df) -> None:
    """With a real TOOL_CALL denial for python_repl_pandas and one dataset_* tool, a model tool request made
    through ask() never reaches either callable (real GoogleGenAIClient with a mocked SDK)."""
    # FILL IN
```

### FILL IN checklist
- [ ] `_dataset_catalog_summary` body (verified accessor)
- [ ] `routed.prompt_addition` appended to the system prompt
- [ ] `create_system_prompt` does not read `llm`/`llm_config`
- [ ] Capability re-check after `async with`
- [ ] Test doubles and eight test bodies

---

## Acceptance Criteria

- [ ] `PandasAgent(dataset_router=True).ask("Hi, my name is Jesus Lara, I'm testing this bot, is OK?")` sends 0 tool declarations and no `PandasAgentResponse` schema, without mutating `self.tool_manager`
- [ ] Router opt-in rejects clients without `supports_enforced_request_tools` (configured or per-call override) before any LLM call or registration
- [ ] Explicit `use_tools=False` skips the classifier and sends zero tools, whatever the schema or output mode; explicit output contracts stay intact
- [ ] Fail-open reaches `DATA_ANALYSIS` only when tools were permitted
- [ ] With `dataset_router=False`, `ask()` builds the same client kwargs as before for the configured client
- [ ] `ruff check packages/ai-parrot/src/parrot/bots/data.py` is clean

---

## Validation Commands

- `pytest packages/ai-parrot/tests/bots/test_pandasagent_dataset_router.py -q`

---

## Test Specification

See the MODIFY block. Provider responses mocked; no credentials.

---

## Agent Instructions

1. Work in the feature worktree; never on `dev`. Confirm TASK-5847 and TASK-5843 are `done`.
2. Verify the Codebase Contract — TASK-5847 edited `data.py`; re-locate anchors by text.
3. Mark `in-progress`, implement, complete every `FILL IN`, run the Validation Commands with
   `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-tools/src:packages/ai-parrot-client-google/src`.
4. Commit only this task's files; close with `parrot sdd task close TASK-5848 pandas-agent-latency-and-dataset-router verified`.

---

## Completion Note


- Task: TASK-5848
- Feature: pandas-agent-latency-and-dataset-router
- Implementation SHA: 6069f6b1fca06ac553cc9fe98a00da9cdaa54e55
- Closed at (UTC): 2026-12-01T22:53:52+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: n/a · Tokens: n/a |
