# TASK-5849: PandasAgent — streaming parity for the router and model-aware split detection

**Feature**: FEAT-931 — PandasAgent Latency Reduction & Optional DatasetManager Router
**Spec**: `sdd/specs/pandas-agent-latency-and-dataset-router.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-5848, TASK-5846, TASK-5844
**Assigned-to**: unassigned

---

## Context

Spec §2 "Streaming integration" and Module 3 (ledger issue `cafeee9e16aa`). `PandasAgent` inherits
`BaseBot.ask_stream()`. TASK-5846 added the `_prepare_stream_request` hook; TASK-5848 added
`_prepare_routed_request`. This task connects them so streaming applies the same routing as `ask()`, and
refines `_client_uses_split_structured_with_tools` so the inline-JSON addendum is appended only when the
resolved model really runs in split mode (after TASK-5844 that includes `gemini-3.7/3.8-flash`).

---

## Scope

- Override `_prepare_stream_request` in `PandasAgent`, delegating to `_prepare_routed_request`.
- Change `_client_uses_split_structured_with_tools(client, model=None)` to be model-aware and pass the
  resolved model at its call site in `ask()`.
- Add streaming and mixed-entrypoint tests.

**NOT in scope**: changes to `BaseBot.ask_stream()` (TASK-5846); a custom `PandasAgent.ask_stream()` that
buffers `ask()` (forbidden); `handlers/agent.py` (TASK-5850).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/bots/data.py` | MODIFY | Stream hook override, model-aware split check |
| `packages/ai-parrot/tests/bots/test_pandasagent_dataset_router.py` | MODIFY | Split-check + mixed-entrypoint tests |
| `packages/ai-parrot/tests/bots/test_pandasagent_dataset_router_stream.py` | MODIFY | Public streaming tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.bots.base import RequestToolPreparation  # after TASK-5846 (packages/ai-parrot/src/parrot/bots/base.py)
from parrot.bots.data import PandasAgent, DataToolRoute, RoutedRequest  # RoutedRequest: after TASK-5848
from parrot.clients.google.client import GoogleGenAIClient  # verified: google/client.py:124
# data.py:28 currently imports only: from .base import with_call_identity
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/bots/base.py — after TASK-5846
@dataclass
class RequestToolPreparation:
    use_tools: bool
    structured_output: Any = None
    request_tools: Optional[List[Any]] = None
    prompt_addition: Optional[str] = None
    route: Optional[str] = None
async def _prepare_stream_request(self, question: str, *, llm: Any, rendered_history: Any, output_mode: Any,
                                  use_tools: bool, structured_output: Any,
                                  ctx: Optional[RequestContext] = None) -> RequestToolPreparation: ...

# packages/ai-parrot/src/parrot/bots/data.py
@staticmethod
def _client_uses_split_structured_with_tools(client: Any) -> bool: ...  # line 1282 — body: `return client.__class__.__name__ == "GoogleGenAIClient"`
# call site (line 1935): if use_tools and structured_cfg is not None and self._client_uses_split_structured_with_tools(client):
# llm_kwargs["model"] is `kwargs.get("model", self._llm_model)` (line 1866)
async def _prepare_routed_request(self, question, *, client, rendered_history, output_mode, use_tools,
                                  structured_output, return_structured) -> RoutedRequest: ...  # after TASK-5848

# packages/ai-parrot-client-google/src/parrot/clients/google/client.py
@staticmethod
def _supports_combined_tools_and_schema(model, prefixes) -> bool: ...  # line 547
self._combined_call_prefixes: tuple[str, ...]  # instance attribute set in __init__
# after TASK-5844 the defaults exclude gemini-3.8-flash / gemini-3.7-flash
```

### Does NOT Exist
- ~~`PandasAgent.ask_stream`~~ — not defined on `PandasAgent`; the public method is inherited from `BaseBot`. Do not add one.
- ~~`RequestToolPreparation.return_structured`~~ — streaming has no forced default schema; only `structured_output` travels.
- ~~`client.uses_split_mode()`~~ — use `_supports_combined_tools_and_schema` + `_combined_call_prefixes`.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/bots/data.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/bots/test_pandasagent_dataset_router.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/bots/test_pandasagent_dataset_router_stream.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/bots/data.py#PandasAgent._client_uses_split_structured_with_tools",
    "sym:packages/ai-parrot/src/parrot/bots/data.py#PandasAgent.ask",
    "sym:packages/ai-parrot/src/parrot/bots/base.py#BaseBot.ask_stream",
    "sym:packages/ai-parrot-client-google/src/parrot/clients/google/client.py#GoogleGenAIClient._supports_combined_tools_and_schema"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Streaming does not force `PandasAgentResponse` today; keep that. Pass `return_structured=False` to the
  shared helper so only an explicit `structured_output` is forwarded.
- With `dataset_router=False` the override must return exactly what the `BaseBot` default returns.
- The split check must keep returning `False` for non-Google clients and must not raise on clients lacking
  the helper attributes.

---

## Implementation Blueprint

### Steps (in order)
1. Import `RequestToolPreparation` — *why*: the override returns it.
2. Add the override next to `_prepare_routed_request` — *why*: both entry points share one decision helper.
3. Make the split check model-aware and pass the model at the call site.
4. Append the tests.

### `packages/ai-parrot/src/parrot/bots/data.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c -F 'from .base import with_call_identity' packages/ai-parrot/src/parrot/bots/data.py)
# REPLACE `from .base import with_call_identity` (verified: data.py:28) with:
from .base import RequestToolPreparation, with_call_identity
```
```python
# AFTER — insert below the `_dataset_catalog_summary` method added by TASK-5848 (locate: `def _dataset_catalog_summary(self)`)
    async def _prepare_stream_request(
        self,
        question: str,
        *,
        llm: Any,
        rendered_history: Any,
        output_mode: Any,
        use_tools: bool,
        structured_output: Any,
        ctx: Optional[Any] = None,
    ) -> RequestToolPreparation:
        """Apply the dataset router to an inherited ``ask_stream()`` call (same rules as ``ask()``)."""
        routed = await self._prepare_routed_request(
            question,
            client=llm,
            rendered_history=rendered_history,
            output_mode=output_mode,
            use_tools=use_tools,
            structured_output=structured_output,
            return_structured=False,
        )
        return RequestToolPreparation(
            use_tools=routed.use_tools,
            structured_output=routed.structured_output,
            request_tools=routed.request_tools,
            prompt_addition=routed.prompt_addition,
            route=routed.route.value if routed.route is not None else None,
        )
```
```python
# occurrences: 1 (verified: grep -c -F 'def _client_uses_split_structured_with_tools(client: Any) -> bool:' packages/ai-parrot/src/parrot/bots/data.py)
# REPLACE the signature line (verified: data.py:1282) with:
    def _client_uses_split_structured_with_tools(client: Any, model: Optional[str] = None) -> bool:
# and REPLACE the final `return client.__class__.__name__ == "GoogleGenAIClient"` of that method with:
        if client.__class__.__name__ != "GoogleGenAIClient":
            return False
        supports = getattr(client, "_supports_combined_tools_and_schema", None)
        if supports is None:
            return True
        resolved_model = model or getattr(client, "model", None)
        prefixes = getattr(client, "_combined_call_prefixes", ())
        return not supports(resolved_model, prefixes)
```
**Why**: the signature is fixed by the spec skeleton. A Google client whose resolved model is in the combined
whitelist applies the schema natively, so the inline-JSON hint would be redundant there; for split-mode models
it is what lets the client's fast-path parser skip the reformat call.
- FILL IN: at the call site (`self._client_uses_split_structured_with_tools(client)`, 1 occurrence in `ask()`)
  pass `llm_kwargs.get("model")`; update the docstring to describe the model-aware rule.
- FILL IN: confirm which attribute holds the client's default model when `model` is `None` (`client.model`) by
  reading `GoogleGenAIClient`/`AbstractClient`, and adjust `resolved_model` accordingly.

### `packages/ai-parrot/tests/bots/test_pandasagent_dataset_router.py` (MODIFY)
```python
# AFTER — append at end of file


def test_client_uses_split_structured_with_tools_model_aware() -> None:
    """True for gemini-3.8-flash / gemini-3.7-flash, False for gemini-3.6-flash / gemini-4-argon (real
    GoogleGenAIClient defaults), False for a non-Google client."""
    # FILL IN


@pytest.mark.asyncio
async def test_pandas_agent_mixed_entrypoint_isolation(sample_sales_df) -> None:
    """Interleave ask, ask_stream and the router's invoke, then a NON_DATA_TOOLS turn; distinct tool names and
    execution spies prove visibility, dispatch and persistent-registry isolation after success, cancellation
    and early stream closure."""
    # FILL IN
```

### `packages/ai-parrot/tests/bots/test_pandasagent_dataset_router_stream.py` (MODIFY)
```python
# AFTER — append at end of file (file created by TASK-5846)


@pytest.mark.asyncio
async def test_router_streaming_public_entrypoint() -> None:
    """Through the inherited public PandasAgent.ask_stream(): DATA_ANALYSIS sends the data bundle and tools
    execute; a greeting sends zero declarations; NON_DATA_TOOLS omits data tools; the first chunk is yielded
    before the stream completes."""
    # FILL IN


@pytest.mark.asyncio
async def test_router_streaming_respects_caller_tool_disable() -> None:
    """ask_stream(use_tools=False): no classifier call, no overlay, explicit structured_output preserved."""
    # FILL IN


@pytest.mark.asyncio
async def test_router_streaming_rejects_unsupported_client() -> None:
    """ask_stream on a router-enabled agent with an unsupported client (configured or per-call llm=) raises
    ValueError before any provider call."""
    # FILL IN


@pytest.mark.asyncio
async def test_router_disabled_pandas_agent_stream_is_unchanged() -> None:
    """dataset_router=False: the stream sends the caller's kwargs and no `tools` key."""
    # FILL IN


@pytest.mark.asyncio
async def test_pandas_agent_deferred_tool_policy_denial_stream() -> None:
    """A TOOL_CALL denial for python_repl_pandas blocks the callable when the model requests it via ask_stream()."""
    # FILL IN
```

### FILL IN checklist
- [ ] Call site passes the resolved model; docstring updated
- [ ] Default-model attribute confirmed for `resolved_model`
- [ ] Seven test bodies

---

## Acceptance Criteria

- [ ] Analytical `PandasAgent.ask_stream()` retains DatasetManager/REPL access and incremental streaming
- [ ] Conversational / non-data streaming routes match `ask()` tool visibility
- [ ] `use_tools=False` and unsupported-client rules hold on the streaming entry point
- [ ] `_client_uses_split_structured_with_tools` is `True` for 3.7/3.8 Flash and `False` for 3.6 Flash / Gemini 4
- [ ] On `gemini-3.8-flash`, `PandasAgent.ask()` with tools appends the inline-JSON addendum (fast path)
- [ ] `ruff check packages/ai-parrot/src/parrot/bots/data.py` is clean

---

## Validation Commands

- `pytest packages/ai-parrot/tests/bots/test_pandasagent_dataset_router_stream.py packages/ai-parrot/tests/bots/test_pandasagent_dataset_router.py -q`

---

## Test Specification

See the two MODIFY blocks. Provider responses mocked; no credentials.

---

## Agent Instructions

1. Work in the feature worktree; never on `dev`. Confirm TASK-5848, TASK-5846 and TASK-5844 are `done`.
2. Verify the Codebase Contract — re-locate anchors by text.
3. Mark `in-progress`, implement, complete every `FILL IN`, run the Validation Command with
   `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-tools/src:packages/ai-parrot-client-google/src`.
4. Commit only this task's files; close with `parrot sdd task close TASK-5849 pandas-agent-latency-and-dataset-router verified`.

---

## Completion Note


- Task: TASK-5849
- Feature: pandas-agent-latency-and-dataset-router
- Implementation SHA: 2d5b580b7d3e0382b78aa3dfd5b3b8760c4f9da4
- Closed at (UTC): 2026-12-01T23:14:23+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra · Attempts: 1 · Duration: n/a · Tokens: n/a |
