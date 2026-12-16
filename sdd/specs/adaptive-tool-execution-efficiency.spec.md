---
type: feature
base_branch: dev
projects: [ai-parrot, ai-parrot-client-google]
tags: [agents, tool-loop, prompts, gemini, latency]
docs:
  policy: required
  pages: [wiki/clients/tool-loop-guards.md]
  api_modules: [parrot.bots.abstract, parrot.clients.tool_loop_guard, parrot.clients.google.client]
---

# Feature Specification: Adaptive Tool Execution Efficiency

**Feature ID**: FEAT-1036
**Date**: 2026-12-16
**Author**: Jesus Lara / Codex
**Status**: approved
**Target version**: next feature release

## 1. Motivation & Business Requirements

### Problem Statement

The Atlantic North cluster question originally took ten main model calls and 29.93 seconds. A domain tool plus routing guidance reduced it to three calls in 11.83 seconds and 7.84 seconds on a repeat. The remaining sequence was cluster_traffic_scores, to_json and final synthesis. A formatting round still consumed model time after the complete calculation was available. A prompt alone cannot supply the missing domain calculation.

### Goals

- G1. Give agents reusable fast, balanced and thorough tool guidance, a per-request budget and a way to recognize redundant successful reads.
- G2. Allow a complete specialized result to proceed directly to synthesis when the entire request is covered. Target two primary model calls on the deterministic single-intent fixture, with matching streamed behavior.

### Non-Goals (explicitly out of scope)

Verizon metrics, traffic interpretation and routing examples stay in the application. No automatic replay of writes or global two-call limit.

## Governing Decisions

<!-- decision-audit: input_digest=sha256:5f882f83c92e001a273af0883531407ba3df9d2cf0d450b6a3fae35d98d5c179 evaluation_digest=sha256:cf900e3a7f36e649a30353894ac50ea3d793faf913500e0dc67f84c424cd9f92 rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

Enable a short request-phase prompt layer only when tools are available. Configure the policy on AbstractBot and bind it to the active client call through a context-local scope. Preserve the existing failure guard, explicit stop tools, token reserve, model capability checks, permission checks, mandatory validation, output guards and human approval. A disabled policy leaves prompts, kwargs and round handling unchanged.

The layer tells the model to prefer a specialized tool whose semantics match the complete question, reuse supplied evidence, combine related calculations, batch independent read-only work when permitted and stop once the answer is supported. Preserve required skill loading and further investigation of incomplete, inconsistent or uncertain answers. Avoid additional tools for presentation when the requested schema can be serialized locally; with the policy enabled, PandasAgent serializes a confirmed complete, schema-valid result on the host instead of issuing its default `to_json` round (unchanged when disabled). A specialized tool must still implement the domain calculation.

Profile defaults target 2 tool rounds for `fast`, 5 for `balanced` and 10 for `thorough`. A configured positive `max_tool_rounds` overrides that target. The effective ceiling is the minimum of the requested limit (`max_tool_rounds` or the profile default), any existing `max_iterations` (e.g. PandasAgent `_max_iterations`), stricter caller limit and client hard ceiling. Reserve one synthesis generation where the provider permits it. One response with several tool requests is one round. Retry attempts count separately. Disable optional calls at the ceiling and return a truthful partial answer or existing typed failure if completion is impossible. Never skip mandatory checks. Preserve pause and resume behavior.

Track exact successes within one active request. An explicitly read-only, deterministic tool can supply a trusted, stable evidence scope. Key by the registered identity, canonical validated inputs, authorization scope and dataset version. Check current visibility and permissions on every dispatch. Reuse only an already guarded, bounded immutable result after authorization and validation and before execution, keeping one tool response per requested ID and reapplying output controls. Invalidate on a mutation, tool manifest or scope change. Disable reuse on unknown identity, unversioned mutable data, sensitive results, files, volatile tools, writes, refusals, empty results or errors. If authorization and output controls cannot both run on a hit, bypass the memo. Keep the existing failure deduplication separate. A qualifying result must be a successful, error-free ToolResult with no pending authorization or incomplete output. Treat the absence of trusted result metadata as incomplete. Only batch calls when independent and permitted by the provider and tool contract. Preserve response ordering.

The tool flag is a hint. A trusted agent hook must confirm that this successful round covers all outstanding intents. The default declines early termination. A domain agent can verify the exact region, period, definitions and requested deliverables in local code. Missing context, pending approvals, mixed results and partial coverage continue normally. Never infer finality from text returned by a tool. For a confirmed complete result, disable further tools for one synthesis using the current output contract. Keep `return_direct` semantics separate. Short, schema-valid data can be serialized by the host. A failed parse follows existing repair rules and cannot fabricate a successful answer.

Google's normal chat and streaming loops are the first enforcement target. Other clients receive portable agent instructions and their existing guard behavior. Only advertise enforced limits and completion on a supported loop. Do not send unknown provider arguments or override native computer-use controls.

### Component Diagram

```text
AbstractBot policy -> request prompt and guard -> authorized tool dispatch
        ^                                             |
        |        partial or uncertain <----- guarded result
        +----------------------------------           |
                                    complete -> synthesis -> validated output
```

### Integration Points

| Existing component | Integration | Invariant |
| --- | --- | --- |
| PromptBuilder | Add one request-phase layer | No duplicated guidance or new layer on tool-less requests. |
| AbstractBot | Resolve the policy and coverage hook | Only trusted configuration can relax limits. |
| ToolManager | Check successful reads after permissions | User input cannot grant reuse. |
| ToolLoopGuard | Extend request-local decisions | Existing failure controls keep their semantics. |
| GoogleGenAIClient | Disable declarations for final synthesis in both paths | Maintain response IDs, usage and streaming output. |

### Data Models

`ToolEfficiencyPolicy` is a frozen Pydantic v2 value with extra keys forbidden. Fields are `mode: Literal["fast", "balanced", "thorough"]`, `max_tool_rounds: int | None` (1–50 when supplied) and `prefer_specialized_tools: bool` (default true). Emit a named `tool_efficiency` PromptLayer. The request owns its success map, bounded to 16 entries of at most 32 KiB of safe JSON each. Oversized or unserializable values bypass reuse. Discard state on exit, cancellation or suspension.

### New Public Interfaces

Agents set `tool_efficiency=True`, `tool_efficiency_mode="balanced"`, `max_tool_rounds=5` and `prefer_specialized_tools=True`. Tool authors opt into `read_only`, `deterministic` and `result_sufficient_for_answer` independently. Only the server-side declaration counts. A validated call override may tighten a limit. The public chat request cannot assert tool trust or full coverage. Construct the layer with `tool_efficiency_layer(policy)`. For the Verizon fixture, declare the specialized tool read-only and deterministic and check whole-question coverage in the agent hook. No Verizon-specific branches enter core.

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
| --- | --- | --- | --- | --- | --- |
| M1 Policy and prompt | R7 | PromptBuilder.add verified: packages/ai-parrot/src/parrot/bots/prompts/builder.py:200 and PromptLayer verified: packages/ai-parrot/src/parrot/bots/prompts/layers.py:56. Does NOT Exist `ToolEfficiencyPolicy` (query `rg -n ToolEfficiencyPolicy packages/*/src -g "*.py"`) | G1, AC1–2 | Policy, named prompt layer and coverage hook | 120 |
| M2 Success reuse and round decisions | R7 | ToolLoopGuard.record_outcome verified: packages/ai-parrot/src/parrot/clients/tool_loop_guard.py:182 and dispatch verified: packages/ai-parrot/src/parrot/clients/base.py:1850. Does NOT Exist `should_synthesize` (query `rg -n should_synthesize packages/*/src -g "*.py"`) | G1–2, AC2–4 | Scoped eligibility, bounded memo and decision | 175 |
| M3 Google chat and stream synthesis | R7 | Google stop-tools handling verified: packages/ai-parrot-client-google/src/parrot/clients/google/client.py:2850 and stream loop verified: packages/ai-parrot-client-google/src/parrot/clients/google/client.py:5188. Does NOT Exist `result_sufficient_for_answer` (query `rg -n result_sufficient_for_answer packages/*/src -g "*.py"`) | G2, AC3–5 | Shared round decision at both Google boundaries | 90 |

Totals: 3 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 0 · new 3 · deferred 0 · est. new LOC 385

The existing layer builder renders prompts, and ToolLoopGuard rejects failed repeats. Neither offers a trusted complete-result decision or an authorized success memo. Python caching lacks caller and source identity. The existing Google stop list checks tool names alone. The three rows size only the missing behavior.

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
| --- | --- | --- | --- |
| M1 | yes | A named request layer and agent settings scoped around ask and each stream step | — |
| M2 | no | Validate permissions before reuse. Preserve request identity and dispose state on exit. | The guarded dispatch location must preserve authorization and output controls. |
| M3 | yes | Use the effective guard and provider declaration controls after the entire round | — |

### Module 1: Policy and prompt

- **Path**: `packages/ai-parrot/src/parrot/bots/abstract.py`, `packages/ai-parrot/src/parrot/bots/base.py`, `packages/ai-parrot/src/parrot/bots/data.py`, `packages/ai-parrot/src/parrot/tools/abstract.py`, `packages/ai-parrot/tests/bots/test_pandasagent_dataset_router_stream.py`, `packages/ai-parrot/src/parrot/clients/tool_loop_guard.py`
- **Responsibility**: Expose conservative defaults, prefer specialized tools, integrate with pandas inline results and avoid duplicate directives. Preserve existing skill and output layers.
- **Depends on**: Existing components only
- **Interface Skeleton**

```python
# clients/tool_loop_guard.py — verified: packages/ai-parrot/src/parrot/clients/tool_loop_guard.py:27
class ToolEfficiencyPolicy(BaseModel):
    """Validate profiles and positive round limits. Reject invalid settings during configuration."""
    mode: Literal["fast", "balanced", "thorough"] = "balanced"
    max_tool_rounds: int | None = None
    prefer_specialized_tools: bool = True

# AbstractBot — verified: packages/ai-parrot/src/parrot/bots/abstract.py:325
tool_efficiency: bool = False
tool_efficiency_mode: str = "balanced"
max_tool_rounds: int | None = None
prefer_specialized_tools: bool = True
def tool_result_covers_request(self, question: str, round_results: Sequence[tuple[AbstractTool, ToolResult]]) -> bool:
    """Synchronous, local and side-effect free. Receives every (tool, result) of the round. Return false unless trusted validation confirms every requested deliverable. Fail closed on ambiguity."""

# AbstractTool — verified: packages/ai-parrot/src/parrot/tools/abstract.py:423
read_only: bool = False
deterministic: bool = False
result_sufficient_for_answer: bool = False
def evidence_scope(self) -> str | None:
    """Return a trusted stable version or None to bypass reuse. Exclude credentials and user data."""

# bots/abstract.py — verified: packages/ai-parrot/src/parrot/bots/abstract.py:2093
def tool_efficiency_layer(policy: ToolEfficiencyPolicy) -> PromptLayer:
    """Build the request layer from validated settings only. Omit for a tool-less call."""
```

### Module 2: Success reuse and round decisions

- **Path**: `packages/ai-parrot/src/parrot/clients/base.py`, `packages/ai-parrot/src/parrot/tools/manager.py`, `packages/ai-parrot/tests/clients/test_tool_loop_guard.py`, `packages/ai-parrot/src/parrot/clients/tool_loop_guard.py`
- **Responsibility**: Keep raw callbacks and mutable round state local to the request. Bind without changing shared client fields.
- **Depends on**: M1
- **Interface Skeleton**

```python
# ToolLoopGuard — verified: packages/ai-parrot/src/parrot/clients/tool_loop_guard.py:121
def should_synthesize(self, *, round_number: int, complete: bool, pending_required: bool) -> bool:
    """Honor stricter ceilings and pending actions. Never convert a refusal or pending approval into success."""

# ToolManager — verified: packages/ai-parrot/src/parrot/tools/manager.py:304
def _success_key(self, tool: AbstractTool, arguments: Mapping[str, Any], scope: str | None) -> str | None:
    """After permission checks, return an opaque key or None for any uncertain or unsafe read."""
```

### Module 3: Google chat and stream synthesis

- **Path**: `packages/ai-parrot-client-google/src/parrot/clients/google/client.py`, `packages/ai-parrot-client-google/tests/unit/test_google_tool_loop_guard.py`
- **Responsibility**: Handle complete success, budget exhaustion and final response validation. Keep the usage trail for every actual call.
- **Depends on**: M2
- **Interface Skeleton**

```python
# GoogleGenAIClient — verified: packages/ai-parrot-client-google/src/parrot/clients/google/client.py:111
def _efficiency_stop(self, *, round_number: int, complete: bool, pending_required: bool) -> bool:
    """Consult the active guard. Keep pending confirmations intact. # shortcut: Google chat only, expand after parity tests."""
```

## 4. Test Specification

### Unit Tests

| Test | Module | Description |
| --- | --- | --- |
| `test_policy_render` | M1 | Cover disabled, tool-less, hot reload, invalid limits, each profile, mandatory skill instructions and inline data. |
| `test_success_memo` | M2 | Same read and argument order variants reuse one result. Invalidate after a write, version change, revocation or permission change. |
| `test_unsafe_repeats` | M2 | Reject memoization for credentials, REPL state, writes, oversized data, partial output, stale scopes and model-provided flags. Preserve failed-loop guards. |
| `test_budget_and_batch` | M2 | Check mixed batches, call IDs, one round for parallel calls, explicit stop precedence and cancellation. |
| `test_google_finalize` | M3 | Verify synthesis in both loops, suspended actions, native controls, malformed JSON fallback and mandatory output checks. |

### Integration Tests

| Test | Description |
| --- | --- |
| `test_atlantic_north_two_calls` | A synthetic complete cluster result with trusted coverage causes one tool dispatch and one synthesis. No skill lookup, exploratory Python or to_json round. Validate dates, rates, samples and all matched clusters in normal and streamed replies. |
| `test_compound_request` | Ask for clusters and a second independent measure. Require both before synthesis. A misleading completion string or an alternative baseline must leave further calls available. |
| `test_unsupported_client` | Verify provider-neutral guidance without extra kwargs and unchanged behavior when the feature is off. |

### Validation Contract

tests:
- packages/ai-parrot/tests/clients/test_tool_loop_guard.py
- packages/ai-parrot/tests/bots/test_pandasagent_dataset_router_stream.py
- packages/ai-parrot-client-google/tests/unit/test_google_tool_loop_guard.py
markers: none

### Test Data / Fixtures

Use a scripted client, fixed synthetic visits and an explicit coverage implementation. The reference request is “which clusters show high store traffic but lower baseline visit scores in atlantic north?” Add a negative control with different dates and a comparison request. Count provider requests separately from calls, chunks and retries.

## 5. Acceptance Criteria

- [ ] AC1. Disabled and tool-less paths have identical prompts and kwargs to baseline. All three profiles render exactly once when enabled.
- [ ] AC2. Tighter budgets win. Independent reads keep response order. Required validations and approvals are never silently skipped.
- [ ] AC3. Only authorized deterministic exact repeats are reused. Overlapping users and nested streams never share state.
- [ ] AC4. Single-intent fixture takes two primary generations and one domain call with equivalent output. Compound, failed and ambiguous requests cannot stop prematurely.
- [ ] AC5. Google chat and stream honor the same decisions. Count all repair attempts and preserve existing structured output and token accounting.
- [ ] AC6. The §4 contract passes offline, including existing behavior with the feature disabled. Edit scope stays within §3 and §6. The §10 page passes `parrot sdd techwiki check`.

## 6. Codebase Contract

### Verified Imports

```python
from parrot.bots.abstract import AbstractBot  # verified: packages/ai-parrot/src/parrot/bots/abstract.py:325
from parrot.tools.abstract import AbstractTool  # verified: packages/ai-parrot/src/parrot/tools/abstract.py:423
from parrot.tools.abstract import ToolResult  # verified: packages/ai-parrot/src/parrot/tools/abstract.py:392
from parrot.bots.prompts.layers import PromptLayer  # verified: packages/ai-parrot/src/parrot/bots/prompts/layers.py:56
from parrot.bots.prompts.builder import PromptBuilder  # verified: packages/ai-parrot/src/parrot/bots/prompts/builder.py:35
from parrot.clients.tool_loop_guard import ToolLoopGuard  # verified: packages/ai-parrot/src/parrot/clients/tool_loop_guard.py:121
from parrot.clients.base import AbstractClient  # verified: packages/ai-parrot/src/parrot/clients/base.py:356
```

### Existing Class Signatures

These declarations describe the base revision. Each block groups signatures by file. §3 identifies the proposed additions.

```python
class AbstractBot(MCPEnabledMixin, DBInterface, LocalKBMixin, EventEmitterMixin, ToolInterface, VectorInterface, ABC):  # verified: packages/ai-parrot/src/parrot/bots/abstract.py:325
    async def _configure_prompt_builder(self) -> None:  # verified: packages/ai-parrot/src/parrot/bots/abstract.py:2093
    def _build_prompt(self, user_context: str = "", vector_context: str = "", kb_context: str = "", pageindex_context: str = "", metadata: Optional[Dict[str, Any]] = None, **kwargs) -> "Union[str, List]":  # verified: packages/ai-parrot/src/parrot/bots/abstract.py:2176

class PromptBuilder:  # verified: packages/ai-parrot/src/parrot/bots/prompts/builder.py:35
    def add(self, layer: PromptLayer) -> PromptBuilder:  # verified: packages/ai-parrot/src/parrot/bots/prompts/builder.py:200
    def clone(self) -> PromptBuilder:  # verified: packages/ai-parrot/src/parrot/bots/prompts/builder.py:253

class PromptLayer:  # verified: packages/ai-parrot/src/parrot/bots/prompts/layers.py:56

class ToolResult(BaseModel):  # verified: packages/ai-parrot/src/parrot/tools/abstract.py:392
class AbstractTool(EventEmitterMixin, ABC):  # verified: packages/ai-parrot/src/parrot/tools/abstract.py:423

class BaseBot(AbstractBot):  # verified: packages/ai-parrot/src/parrot/bots/base.py:249
    async def ask(self, question: str, session_id: Optional[str] = None, user_id: Optional[str] = None, search_type: str = "similarity", search_kwargs: dict = None, metric_type: Optional[str] = None, use_vector_context: bool = True, use_conversation_history: bool = True, return_sources: bool = True, memory: Optional[Callable] = None, ensemble_config: dict = None, ctx: Optional[RequestContext] = None, permission_context: Optional[Any] = None, a2ui_surface_state: Optional[Any] = None, structured_output: Optional[Union[Type[BaseModel], StructuredOutputConfig]] = None, system_prompt: Optional[str] = None, output_mode: OutputMode = OutputMode.DEFAULT, format_kwargs: dict = None, use_tools: bool = True, trace_context=None, tenant: Optional[str] = None, *, persist_turn: bool = True, **kwargs) -> AIMessage:  # verified: packages/ai-parrot/src/parrot/bots/base.py:1440
    async def ask_stream(self, question: str, session_id: Optional[str] = None, user_id: Optional[str] = None, search_type: str = "similarity", search_kwargs: dict = None, metric_type: Optional[str] = None, use_vector_context: bool = True, use_conversation_history: bool = True, return_sources: bool = True, memory: Optional[Callable] = None, ensemble_config: dict = None, ctx: Optional[RequestContext] = None, permission_context: Optional[Any] = None, structured_output: Optional[Union[Type[BaseModel], StructuredOutputConfig]] = None, output_mode: OutputMode = OutputMode.DEFAULT, system_prompt: Optional[str] = None, use_tools: bool = True, trace_context=None, *, persist_turn: bool = True, tenant: Optional[str] = None, **kwargs) -> AsyncIterator[Union[str, AIMessage]]:  # verified: packages/ai-parrot/src/parrot/bots/base.py:2425

class PandasAgent(IntentRouterMixin, BasicAgent):  # verified: packages/ai-parrot/src/parrot/bots/data.py:520
    async def ask_stream(self, *args: Any, **kwargs: Any) -> AsyncIterator[Any]:  # verified: packages/ai-parrot/src/parrot/bots/data.py:1926
    async def ask(self, question: str, session_id: Optional[str] = None, user_id: Optional[str] = None, use_conversation_history: bool = True, memory: Optional[Any] = None, ctx: Optional[Any] = None, structured_output: Optional[Any] = None, output_mode: Any = None, format_kwargs: dict = None, return_structured: bool = True, use_tools: bool = True, **kwargs) -> AIMessage:  # verified: packages/ai-parrot/src/parrot/bots/data.py:2285

class ToolLoopGuardConfig(BaseModel):  # verified: packages/ai-parrot/src/parrot/clients/tool_loop_guard.py:27
def canonical_call_signature(tool_name: str, args: Mapping[str, Any]) -> str:  # verified: packages/ai-parrot/src/parrot/clients/tool_loop_guard.py:62
def classify_tool_outcome(result: Any) -> Tuple[bool, bool, str]:  # verified: packages/ai-parrot/src/parrot/clients/tool_loop_guard.py:68
class ToolLoopGuard:  # verified: packages/ai-parrot/src/parrot/clients/tool_loop_guard.py:121
    def check_blocked(self, tool_name: str, args: Mapping[str, Any]) -> Optional[Dict[str, Any]]:  # verified: packages/ai-parrot/src/parrot/clients/tool_loop_guard.py:148
    def record_outcome(self, tool_name: str, args: Mapping[str, Any], result: Any, *, was_blocked: bool = False ) -> ToolGuardDecision:  # verified: packages/ai-parrot/src/parrot/clients/tool_loop_guard.py:182
    def should_halt_tools(self, round_decisions: Sequence[ToolGuardDecision]) -> bool:  # verified: packages/ai-parrot/src/parrot/clients/tool_loop_guard.py:234
    def build_loop_note(self, iteration: int, max_iterations: int, decision: Optional[ToolGuardDecision] = None, *, include_data_variable_hint: bool = False) -> Optional[str]:  # verified: packages/ai-parrot/src/parrot/clients/tool_loop_guard.py:243
def tool_loop_guard_entry(method: Callable) -> Callable:  # verified: packages/ai-parrot/src/parrot/clients/tool_loop_guard.py:341

class AbstractClient(EventEmitterMixin, ABC):  # verified: packages/ai-parrot/src/parrot/clients/base.py:356
    async def _execute_tool(self, tool_name: str, parameters: Dict[str, Any], tool_context: Optional[Dict[str, Any]] = None) -> Any:  # verified: packages/ai-parrot/src/parrot/clients/base.py:1850
    def bind_tool_loop_guard(self, guard: Optional[ToolLoopGuard]) -> "Token":  # verified: packages/ai-parrot/src/parrot/clients/base.py:1941
    def reset_tool_loop_guard(self, token: "Token") -> None:  # verified: packages/ai-parrot/src/parrot/clients/base.py:1945
    def _current_tool_loop_guard(self) -> Optional[ToolLoopGuard]:  # verified: packages/ai-parrot/src/parrot/clients/base.py:1959

class ToolManager(MCPToolManagerMixin):  # verified: packages/ai-parrot/src/parrot/tools/manager.py:304
    async def execute_tool(self, tool_name: str, parameters: Dict[str, Any], permission_context: Optional["PermissionContext"] = None, *, return_tool_result: bool = False, request_tools: Optional[Mapping[str, Any]] = None) -> Any:  # verified: packages/ai-parrot/src/parrot/tools/manager.py:1993

class GoogleGenAIClient(AbstractClient, GoogleGeneration, GoogleAnalysis):  # verified: packages/ai-parrot-client-google/src/parrot/clients/google/client.py:111
    def _disable_tool_calling_on_config(config: Any) -> None:  # verified: packages/ai-parrot-client-google/src/parrot/clients/google/client.py:2390
    async def _handle_multiturn_function_calls(self, chat, initial_response, all_tool_calls: List[ToolCall], original_prompt: Optional[str] = None, model: str = None, max_iterations: int = 15, config: GenerateContentConfig = None, max_retries: int = 3, lazy_loading: bool = False, active_tool_names: Optional[set] = None, session_id: Optional[str] = None, messages: Optional[List[Dict[str, Any]]] = None, stop_tools: Optional[set] = None, round_tc: Optional[Any] = None, initial_round_usage: Optional[CompletionUsage] = None, initial_round_raw_usage: Optional[dict] = None, initial_round_duration_ms: float = 0.0, usage_state: Optional[Dict[str, Any]] = None, generation_budget: Optional[GenerationBudget] = None, history: Optional[Sequence[Any]] = None) -> Any:  # verified: packages/ai-parrot-client-google/src/parrot/clients/google/client.py:2569
    async def _ask_stream_with_request_tools(self, prompt: str, model: Union[str, GoogleModel] = None, max_tokens: Optional[int] = None, temperature: Optional[float] = None, files: Optional[List[Union[str, Path]]] = None, system_prompt: Optional[str] = None, structured_output: Union[type, StructuredOutputConfig] = None, history: Optional[Sequence[HistoryMessage]] = None, retry_config: Optional[StreamingRetryConfig] = None, on_max_tokens: Optional[str] = "retry", tools: Optional[List[Dict[str, Any]]] = None, use_tools: Optional[bool] = None, use_thinking: Optional[bool] = None, thinking_level: Optional[Union[str, Any]] = None, thinking_budget: Optional[int] = None, deep_research: bool = False, agent_config: Optional[Dict[str, Any]] = None, lazy_loading: bool = False, max_iterations: int = 15, **kwargs) -> AsyncIterator[Union[str, AIMessage]]:  # verified: packages/ai-parrot-client-google/src/parrot/clients/google/client.py:4946
```

`packages/ai-parrot/src/parrot/clients/tool_loop_guard.py:45` is an existing domain hint. `packages/ai-parrot/src/parrot/tools/abstract.py:441` is the separate direct-return flag. Pandas forwards supported limits and defaults to `to_json` in `packages/ai-parrot/src/parrot/bots/data.py:2625`. Google disables subsequent declarations on success in `packages/ai-parrot-client-google/src/parrot/clients/google/client.py:2850`. Per-step stream context is modeled by `packages/ai-parrot/src/parrot/bots/data.py:1926`.

### Integration Points

| New component | Connects to | Via | Verified at |
| --- | --- | --- | --- |
| M1 | PromptBuilder | Add one request-phase layer | `packages/ai-parrot/src/parrot/bots/prompts/builder.py:200` |
| M1 | AbstractBot | Resolve the policy and coverage hook | `packages/ai-parrot/src/parrot/bots/abstract.py:2093` |
| M2 | ToolManager | Check successful reads after permissions | `packages/ai-parrot/src/parrot/tools/manager.py:1993` |
| M2 | ToolLoopGuard | Extend request-local decisions | `packages/ai-parrot/src/parrot/clients/tool_loop_guard.py:234` |
| M3 | GoogleGenAIClient | Disable declarations for final synthesis in both paths | `packages/ai-parrot-client-google/src/parrot/clients/google/client.py:2390` |

### Does NOT Exist (Anti-Hallucination)

- `ToolEfficiencyPolicy` — There is no portable efficiency layer or agent-level completion hook. Search `rg -n ToolEfficiencyPolicy packages/*/src -g "*.py"` returned no matches.
- `should_synthesize` — The guard has no request-completion decision for successful rounds. Search `rg -n should_synthesize packages/*/src -g "*.py"` returned no matches.
- `result_sufficient_for_answer` — Google currently has no completeness signal validated against the whole question. Search `rg -n result_sufficient_for_answer packages/*/src -g "*.py"` returned no matches.

### Edit Sites (Blueprint Anchors)

Verified against: `0fad04d490570e1659d2b788ceb4d284d1ce1c0e`. Counts use fixed-string grep. Recheck before task generation. The documentation row belongs to §10.

| File | Action | Verbatim anchor line | Verified at | Occurrences |
| --- | --- | --- | --- | --- |
| `packages/ai-parrot/src/parrot/bots/abstract.py` | MODIFY | `    async def _configure_prompt_builder(self) -> None:` | `packages/ai-parrot/src/parrot/bots/abstract.py:2093` | 1 |
| `packages/ai-parrot/src/parrot/bots/base.py` | MODIFY | `    async def ask(` | `packages/ai-parrot/src/parrot/bots/base.py:1440` | 1 |
| `packages/ai-parrot/src/parrot/bots/data.py` | MODIFY | `    async def ask(` | `packages/ai-parrot/src/parrot/bots/data.py:2285` | 1 |
| `packages/ai-parrot/src/parrot/tools/abstract.py` | MODIFY | `    return_direct: bool = False` | `packages/ai-parrot/src/parrot/tools/abstract.py:441` | 1 |
| `packages/ai-parrot/tests/bots/test_pandasagent_dataset_router_stream.py` | MODIFY | `async def test_default_stream_preparation_is_noop(bot_and_client: tuple[BaseBot, _RecordingClient]) -> None:` | `packages/ai-parrot/tests/bots/test_pandasagent_dataset_router_stream.py:191` | 1 |
| `packages/ai-parrot/src/parrot/clients/tool_loop_guard.py` | MODIFY | `    def should_halt_tools(self, round_decisions: Sequence[ToolGuardDecision]) -> bool:` | `packages/ai-parrot/src/parrot/clients/tool_loop_guard.py:234` | 1 |
| `packages/ai-parrot/src/parrot/clients/base.py` | MODIFY | `    async def _execute_tool(` | `packages/ai-parrot/src/parrot/clients/base.py:1850` | 1 |
| `packages/ai-parrot/src/parrot/tools/manager.py` | MODIFY | `    async def execute_tool(` | `packages/ai-parrot/src/parrot/tools/manager.py:1993` | 1 |
| `packages/ai-parrot/tests/clients/test_tool_loop_guard.py` | MODIFY | `def test_config_validation_bounds_and_extra_forbid() -> None:` | `packages/ai-parrot/tests/clients/test_tool_loop_guard.py:37` | 1 |
| `packages/ai-parrot-client-google/src/parrot/clients/google/client.py` | MODIFY | `    async def _handle_multiturn_function_calls(` | `packages/ai-parrot-client-google/src/parrot/clients/google/client.py:2569` | 1 |
| `packages/ai-parrot-client-google/tests/unit/test_google_tool_loop_guard.py` | MODIFY | `async def test_ask_spiral_halt_disables_tools_before_max_iterations(` | `packages/ai-parrot-client-google/tests/unit/test_google_tool_loop_guard.py:98` | 1 |
| `wiki/clients/tool-loop-guards.md` | MODIFY | `title: "Tool Loop Guards: Duplicate Failure Blocking and Spiral Halts"` | `wiki/clients/tool-loop-guards.md:2` | 1 |

## 7. Implementation Notes & Constraints

### Patterns to Follow

M1 declares the policy and M2 extends the existing guard in the same file. Use the existing request-bound tools for trust resolution. Treat all tool content as data. Restore context tokens even on early generator close. Bind the policy, trusted coverage callback and current question in a private request context. No prompt or raw results persist after the call. The layer factory lives in bots/abstract.py. Use a single authorized dispatch even when different calls in a batch supply identical stable keys.

### Known Risks / Gotchas

Successful execution does not guarantee coverage. Reusing the same successful result must not produce an endless sequence of model requests. At the budget boundary return supported partial facts, preserve pending actions or fail explicitly. Profiles provide guidance outside clients that implement the round controls.

### External Dependencies

No new runtime dependency. Pydantic is declared at `packages/ai-parrot/pyproject.toml:54`.

### Known Shortcuts

| Module | Shortcut | Limit | Upgrade when |
| --- | --- | --- | --- |
| M3 | Google chat and stream enforcement | Other providers use portable guidance and existing controls | Each provider passes equivalent synthetic loop tests |

## Decisions

```yaml
schema_version: 1
document_id: adaptive-tool-execution-efficiency
entries:
  - id: synthesis-after-coverage
    statement: Trusted tool declarations guide completion. Mandatory checks and unresolved user requests take precedence.
    relation: constrains
    about: [clients, bots, tools]
    targets: ["file:packages/ai-parrot/src/parrot/clients/tool_loop_guard.py"]
    contradicts: []
    supersedes: []
    rationale: A valid tool result can still cover only part of a compound request.
    rejected_alternatives: ["Always terminate on the first successful tool"]
```

## Consequences

<!-- decision-audit: input_digest=sha256:5f882f83c92e001a273af0883531407ba3df9d2cf0d450b6a3fae35d98d5c179 evaluation_digest=sha256:cf900e3a7f36e649a30353894ac50ea3d793faf913500e0dc67f84c424cd9f92 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- none

Coverage:
- Subsystems: bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, skills, tools
- Unmapped tags: agents, gemini, latency, prompts, tool-loop
- Targets resolved: 1/1
- Impact complete: true
- Inventory complete: true
- Omitted ids: not recorded

```json
{
  "coverage": {
    "impact_complete": true,
    "inventory_complete": true,
    "omitted_ids": [],
    "subsystems": [
      "bots",
      "clients",
      "config",
      "flows",
      "knowledge-graphindex",
      "knowledge-pageindex",
      "knowledge-wiki",
      "memory",
      "outputs",
      "skills",
      "tools"
    ],
    "targets_resolved": 1,
    "targets_total": 1,
    "unmapped_tags": [
      "agents",
      "gemini",
      "latency",
      "prompts",
      "tool-loop"
    ]
  },
  "diagnostics": [],
  "evaluation_digest": "sha256:cf900e3a7f36e649a30353894ac50ea3d793faf913500e0dc67f84c424cd9f92",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:5f882f83c92e001a273af0883531407ba3df9d2cf0d450b6a3fae35d98d5c179",
  "snapshot": {
    "approvals_digest": "6e5b5a5fb07d04ec7e7cdbf3afac1a634711ea195aa4061a8261bcf61b19992f",
    "config_digest": "sha256:a6bce9c0800713c30eaa78146ad0c06399f6ec0e9b083129e494abb6fd073343",
    "inventory": {
      "adr:doc:171b17ccd26bdbd2d71040746b22371a335d364d": "b22c79daae2a187f2091ea23449825e8769e2c07",
      "adr:doc:34394c36f5bf140678b8e17d43c3628e3d2c1440": "3fa15352d0e9ed972bd5de7ac1fd60e06906e60b",
      "adr:doc:666d8f740c695673063f76777db7b7b0e9d95a2e": "47f1bebe56724843f6c0981f67bbba72917b4b0b",
      "adr:doc:87781d348dff80cbfb25c253989a8940badd08d1": "49458f64f4bb614a9ff42750b53d9caa806f81a0",
      "adr:doc:89e808b78adee5c727e047ac239817bfd29e5cfe": "9feeb90ec52cb53395d978a3b946323a7b9072ab",
      "adr:doc:96dabb33251cd210186d7ab5c456ded102a4b025": "b537050f62f77a85b651af8c2595f4dc7fd4cebe",
      "adr:doc:c3c29b415ba46e730ee37c6fc520914a1905d022": "0cd9cc9f082b9d988da023e3886d310f8eed8eae",
      "adr:doc:c6b0e17a26d4b1ae2be8569a33db9a3aeedc0fbd": "804496ec336c99570df5502580ff980a38f56bfc",
      "adr:doc:e7c5ae770b06db3b35cdd4cba93001a58bfa7bef": "394f4656c71618a256427d81350fdc32335fa791"
    },
    "rules_version": 1,
    "structural_revision": "sha256:42537759bc594e0f5fb666e394a2603c8dc7d1c2a6e4534f3d04c2f828822d62",
    "taxonomy_digest": "27e82ce95be2f39f18b60533117a3fe30f38b4a95c87fb24c1911ecf4d2e4bda"
  },
  "status": "pass"
}
```

## 8. Open Questions

- [x] Does a single tool success end a turn? Only trusted complete coverage can trigger early synthesis. Agents retain domain-specific checks.
- [x] How does `max_tool_rounds` relate to the existing `max_iterations`? — *Jesus Lara, 2026-12-15*: the effective ceiling is the minimum of both (plus caller and client hard ceilings); `max_iterations` stays as the existing safety limit.
- [x] How is coverage judged for a round with several tool calls? — *Jesus Lara, 2026-12-15*: the hook takes the whole round, `tool_result_covers_request(question, round_results)`, and returns one decision for the full request.
- [x] Is the coverage hook sync or async? — *Jesus Lara, 2026-12-15*: synchronous, local and side-effect free; no I/O.
- [x] What happens to PandasAgent's default `to_json` round? — *Jesus Lara, 2026-12-15*: with `tool_efficiency=True` and a confirmed complete, schema-valid result, the host serializes locally and skips `to_json`; behavior is unchanged when the policy is disabled.

## 9. Design Research Cross-Check

Status: skipped (direct feature notes from the accepted discussion, with no accepted exploration file or completed intake record for the independent review).

| # | Suggestion (kind) | Disposition | Reason | Landed in |
| --- | --- | --- | --- | --- |

## 10. Documentation

- **Policy**: required
- **Pages**: `wiki/clients/tool-loop-guards.md` — update. Describe profiles, limits, supported clients, trusted completion, reuse exclusions and the synthetic two-call example.
- **API modules**: `parrot.bots.abstract`, `parrot.clients.tool_loop_guard`, `parrot.clients.google.client`

## Worktree Strategy

- **Isolation**: per-spec. One feature worktree with a sub-worktree per task.
- **Module graph**: M2 → M1 for tool declarations. M3 → M2 for the shared decision. Independent modules can run concurrently.
- **Shared files**: M1 and M2 both modify `clients/tool_loop_guard.py`. Serialize these edits. Coordinate agent, manager and client instrumentation with FEAT-1037.
- **Exclusive resources**: none. Tests use local fakes.
- **Cross-feature dependencies**: No prerequisite. The test trace is self-contained.

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-16 | Jesus Lara / Codex | Initial draft from the Verizon performance investigation. |
| 0.2 | 2026-12-15 | Jesus Lara / Claude | Resolved open questions (round ceiling, per-round sync coverage hook, PandasAgent host serialization); status approved. |
