---
type: feature
base_branch: dev
projects: [ai-parrot, ai-parrot-server, ai-parrot-client-google]
tags: [observability, latency, agent-talk, tools, streaming]
docs:
  policy: required
  pages: [wiki/architecture/10-observability.md]
  api_modules: [parrot.observability.turn, parrot.bots.abstract, parrot.handlers.agent]
---

# Feature Specification: Agent Turn Performance Metrics

**Feature ID**: FEAT-1037
**Date**: 2026-12-16
**Author**: Jesus Lara / Codex
**Status**: approved
**Target version**: next feature release

## 1. Motivation & Business Requirements

### Problem Statement

Investigating a Verizon chat 504 required instrumenting the client, tools and scoped setup separately. Ten main calls fell to three, while a parallel auxiliary call was visible on a repeat. Two subsequent sessions with warm datasets and encoder took 5.68 and 5.57 seconds through the calculation, including about 4.6 seconds resolving the view. Those sessions excluded LLM and HTTP time. A timeout alone cannot identify resource exhaustion.

### Goals

- G1. Expose one opt-in, privacy-preserving performance summary per logical turn across direct calls and AgentTalk, including cold setup, model rounds, tools, datasets and embedding reuse.
- G2. Distinguish overlapping work, retries, auxiliary calls, streaming, errors and cancellation. Preserve existing token accounting and support incomplete instrumentation explicitly.

### Non-Goals (explicitly out of scope)

No gateway modifications, prompt recording, new metrics backend or automatic diagnosis of production incidents.

## Governing Decisions

<!-- decision-audit: input_digest=sha256:1b394f0ea5fff49317e7e2aeac011a9e62db09c3b1622bd05d7591fbd7ccd5a9 evaluation_digest=sha256:7ba248efe97c6140af38eb13e65c0f3915ed8a083e844f895a4f1778533211a2 rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

Record one logical operation at the outermost participating entry. For AgentTalk start just before leasing the scoped agent, including queueing and cold construction. For direct calls start at entry to ask or consumption of ask_stream. End on terminal response, error, pause, cancellation or explicit close. A resumed HTTP request starts a new measurement. Label the measured boundary so application time cannot be mistaken for network or gateway time.

Use a ContextVar with one bounded recorder and a monotonic clock. A nested call borrows the active recorder. Its explicit role distinguishes primary, auxiliary, repair and retry work. Bind and reset around each step of an async iterator. Avoid holding context across a yield. Concurrent turns on one bot must remain independent. Finalize once in a finally path, freeze an immutable summary, detach state, then emit it. Ignore work that outlives the turn. Set coverage to partial if observations are lost. A sink failure is logged without changing the response or hiding cancellation.

Record direct counters at execution boundaries. Existing lifecycle events keep their order and token attribution. ClientRoundEvent describes tool rounds and can arrive after return. It cannot alone reconstruct all provider generations. Use actual Google send attempts for both regular chat and stream, including first request, tool continuation, final synthesis, repair and failures. Count a stream once per attempt regardless of chunks. Measure tool bodies at the existing execution observer boundary. Distinguish refusals, cached replies and attempted dispatch from actual work. Other providers contribute the timings they can prove. Report missing detail as unknown.

Separate caller-view resolution from snapshot lookup, fetch, waiting, preload and embedding acquisition. Cold startup outside a request belongs to a startup benchmark. Exclude it from the next turn. Within a turn, classify a shared load wait separately from a cache hit. Count an adoption attempt only for an eligible entry, including already-current seeds. A bypass carries no hit or miss. Do not infer a warm encoder from a short elapsed time.

### Component Diagram

```text
HTTP lease or direct ask -> turn context -> setup / catalog / client attempts / tool bodies
                                |                           |
                         terminal owner <------- monotonic counts and durations
                                |
                     immutable performance summary -> local sink
```

### Integration Points

| Existing component | Integration | Invariant |
| --- | --- | --- |
| AgentTalk | Wrap the scoped request and session binding | Include cold setup once, even before the bot exists. |
| BaseBot and PandasAgent | Join direct and streaming lifetimes | Each iterator step restores context. |
| AbstractClient | Observe client and tool boundaries | Do not sum parent and child timings as total latency. |
| GoogleGenAIClient | Record actual chat requests | One attempt per send, independent of chunks. |
| ToolManager | Count actual execution only | A denied operation must never record a body execution. |
| UserObjectsHandler | Time caller-view resolution | No user identifiers enter metrics. |
| SkillRegistry | Observe ownership and reuse | Unknown reuse stays null. |

### Data Models

`TurnPerformanceMetrics` is a frozen Pydantic v2 value with unknown fields forbidden. Required dimensions are `boundary` (direct or agent_talk), `streaming`, `status` (success, failed, paused, cancelled or closed) and `coverage` (complete or partial). `total_ms` is elapsed wall time. Nonnegative optional millisecond fields are `scoped_setup_ms`, `catalog_resolution_ms`, `dataset_fetch_ms`, `snapshot_wait_ms`, `embedding_acquisition_ms`, `llm_duration_ms`, `tool_duration_ms` and `first_chunk_ms`. Phase totals sum measured intervals and may overlap. The first chunk is the first nonempty user-visible output.

Optional integer counters are `llm_rounds` (logical primary generations, including the final response), `tool_rounds` (primary responses requesting tools), `provider_attempts`, `retries`, `auxiliary_calls`, `repair_calls`, `tool_dispatches`, `tool_calls` (actual body starts), `tool_failures`, `dataset_cache_hits` and `dataset_cache_misses`. A retry stays in the same logical generation. `embedding_model_reused` is true on a confirmed reused lease, false on construction and null when unavailable or inapplicable. Zero denotes an observed absence. Unknown provider totals stay null and coverage becomes partial. Never fabricate zeros for missing hooks. The recorder classifies the request path explicitly. Use a single application log event per completed turn. An example projection of the two-call fixture is `{"performance":{"llm_rounds":2,"tool_rounds":1,"tool_calls":1,"provider_attempts":2}}`.

### New Public Interfaces

Set `AbstractBot.collect_turn_performance=True` to emit, once per turn, a structured local log under `performance`, the overridable `on_turn_performance` hook and a `TurnPerformanceEvent` lifecycle event. Default is off. `TurnPerformanceEvent` carries `agent_name` and the frozen summary only, with no user, session, tenant or content fields. `MetricsSubscriber` subscribes to it and records a turn-duration histogram and phase histograms labelled only by `agent_name`, `boundary`, `streaming`, `status` and `coverage`. Direct callers may use `capture_turn_performance()` and read the completed summary from its handle.

When collection is on, AgentTalk adds a `Server-Timing` header to non-streaming responses, e.g. `Server-Timing: app;dur=5680.2, setup;dur=12.0, catalog;dur=4600.5, llm;dur=830.1, tool;dur=210.4`. It lists only measured, non-null durations and no identifiers. Streaming responses send headers before the turn ends and carry no header. A response the gateway replaces, such as a 504, never reaches the client, so the log and metric remain the source for timeouts. Otherwise preserve normal response bodies, SSE frames, error codes, billing and conversation history.

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
| --- | --- | --- | --- | --- | --- |
| M1 Turn recorder and summary | R7 | Lifecycle round schema verified: packages/ai-parrot/src/parrot/core/events/lifecycle/events/client.py:227, invoke events verified: packages/ai-parrot/src/parrot/core/events/lifecycle/events/invoke.py:34 and existing metrics verified: packages/ai-parrot/src/parrot/observability/subscribers/metrics.py:56. Does NOT Exist `TurnPerformanceMetrics` (query `rg -n TurnPerformanceMetrics packages/*/src -g "*.py"`) | G1–2, AC1–2 | Immutable schema, recorder, scope, lifecycle event and metric subscription | 170 |
| M2 Bot and HTTP lifecycle | R7 | HTTP lease verified: packages/ai-parrot-server/src/parrot/handlers/agent.py:2422, terminal emission verified: packages/ai-parrot/src/parrot/bots/base.py:180 and streamed operation verified: packages/ai-parrot/src/parrot/bots/data.py:1926. Does NOT Exist `collect_turn_performance` (query `rg -n collect_turn_performance packages/*/src -g "*.py"`) | G1, AC1–3 | Opt-in owner, streaming scope, log, hook, event emission and Server-Timing | 125 |
| M3 Model attempts and tool bodies | R7 | Round emission verified: packages/ai-parrot/src/parrot/clients/base.py:782 and tool observer verified: packages/ai-parrot/src/parrot/tools/manager.py:1993. Does NOT Exist `_record_provider_attempt` (query `rg -n _record_provider_attempt packages/*/src -g "*.py"`) | G2, AC2–4 | Phase attribution and measured provider sends | 125 |
| M4 Catalog and encoder attribution | R7 | Caller resolution verified: packages/ai-parrot-server/src/parrot/handlers/user_objects.py:698 and model initialization verified: packages/ai-parrot/src/parrot/skills/store.py:275. Does NOT Exist `_record_catalog_adoption` (query `rg -n _record_catalog_adoption packages/*/src -g "*.py"`) | G1–2, AC4–5 | Acquisition timing and reuse indicators | 55 |

Totals: 4 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 0 · new 4 · deferred 0 · est. new LOC 475

Existing subscribers observe individual asynchronous events. A timer or ContextVar handles one piece, while accounting for missing generations, overlapping streams, actual dispatch and reuse requires additional joins at the four boundaries. Extend the existing components and the existing metrics subscriber without a new exporter.

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
| --- | --- | --- | --- |
| M1 | yes | Monotonic nanoseconds, bounded phase labels and a single terminal snapshot | — |
| M2 | no | One outermost owner per turn. Borrow from HTTP or explicit capture. | Streaming and cancellation have distinct cleanup paths. |
| M3 | yes | Observe actual SDK boundaries within the client and preserve usage emission | — |
| M4 | yes | Aggregate after eligibility checks. Null on unsupported paths. | — |

### Module 1: Turn recorder and summary

- **Path**: `packages/ai-parrot/src/parrot/observability/turn.py`, `packages/ai-parrot/src/parrot/core/events/lifecycle/events/invoke.py`, `packages/ai-parrot/src/parrot/core/events/lifecycle/events/__init__.py`, `packages/ai-parrot/src/parrot/observability/subscribers/metrics.py`, `packages/ai-parrot/tests/unit/observability/test_metrics_subscriber.py`
- **Responsibility**: Expose a capture context, reject unsupported labels and discard late updates. Provide the narrow internal counter API used below. Define `TurnPerformanceEvent` and subscribe `MetricsSubscriber` to it with bounded labels only.
- **Depends on**: Existing components only
- **Interface Skeleton**

```python
class TurnPerformanceMetrics(BaseModel):
    """Validate the fixed fields in §2. Reject negative, nonfinite and unlisted values."""
    boundary: Literal["direct", "agent_talk"]
    streaming: bool
    status: Literal["success", "failed", "paused", "cancelled", "closed"]
    coverage: Literal["complete", "partial"]
    total_ms: float
    scoped_setup_ms: float | None = None
    catalog_resolution_ms: float | None = None
    dataset_fetch_ms: float | None = None
    snapshot_wait_ms: float | None = None
    embedding_acquisition_ms: float | None = None
    llm_duration_ms: float | None = None
    tool_duration_ms: float | None = None
    first_chunk_ms: float | None = None
    llm_rounds: int | None = None
    tool_rounds: int | None = None
    provider_attempts: int | None = None
    retries: int | None = None
    auxiliary_calls: int | None = None
    repair_calls: int | None = None
    tool_dispatches: int | None = None
    tool_calls: int | None = None
    tool_failures: int | None = None
    dataset_cache_hits: int | None = None
    dataset_cache_misses: int | None = None
    embedding_model_reused: bool | None = None

class TurnPerformanceRecorder:
    """Aggregate only bounded labels and numeric values. Never store prompts, tool payloads or identity."""
    summary: TurnPerformanceMetrics | None
    def add(self, field: str, value: int | float) -> None:
        """Accept only known counters or milliseconds. Ignore late samples and flag invalid observations."""
    def record_encoder(self, reused: bool | None) -> None:
        """Record a known acquisition once. Prefer a cold load over a hit if both occur."""
    def finish(self, status: str) -> TurnPerformanceMetrics:
        """Freeze once and return the same immutable terminal result on repeated close."""

def capture_turn_performance(*, boundary: str = "direct", streaming: bool = False) -> ContextManager[TurnPerformanceRecorder]:
    """Own or borrow the current measurement. Restore context on every exit and preserve the original error."""

def server_timing_header(performance: TurnPerformanceMetrics) -> str:
    """Render measured, non-null durations as a Server-Timing value. Never include identifiers."""

# parrot/core/events/lifecycle/events/invoke.py — next to AfterInvokeEvent (verified :34)
@dataclass(frozen=True)
class TurnPerformanceEvent(LifecycleEvent):
    """Emitted once per completed turn when collection is enabled. No user, session, tenant or content fields."""
    agent_name: str = ""
    performance: TurnPerformanceMetrics | None = None

# MetricsSubscriber — verified: packages/ai-parrot/src/parrot/observability/subscribers/metrics.py:56
async def _on_turn_performance(self, event: TurnPerformanceEvent) -> None:
    """Record turn and phase durations. Labels: agent_name, boundary, streaming, status, coverage."""
```

### Module 2: Bot and HTTP lifecycle

- **Path**: `packages/ai-parrot/src/parrot/bots/abstract.py`, `packages/ai-parrot/src/parrot/bots/base.py`, `packages/ai-parrot/src/parrot/bots/data.py`, `packages/ai-parrot-server/src/parrot/handlers/agent.py`, `packages/ai-parrot-server/tests/manager/test_scoped_bot_lifecycle.py`
- **Responsibility**: Bind around direct and scoped calls. Emit the log, hook and `TurnPerformanceEvent` through the existing terminal emission path. Set `Server-Timing` on non-streaming AgentTalk responses when enabled. Preserve terminal semantics when lease construction fails, a consumer closes or a callback raises.
- **Depends on**: M1
- **Interface Skeleton**

```python
# AbstractBot — verified: packages/ai-parrot/src/parrot/bots/abstract.py:325
collect_turn_performance: bool = False
def on_turn_performance(self, performance: TurnPerformanceMetrics) -> None:
    """Receive one sanitized terminal value. Log locally by default. Contain callback failures without replay."""
```

### Module 3: Model attempts and tool bodies

- **Path**: `packages/ai-parrot/src/parrot/clients/base.py`, `packages/ai-parrot-client-google/src/parrot/clients/google/client.py`, `packages/ai-parrot/src/parrot/tools/manager.py`, `packages/ai-parrot-client-google/tests/unit/test_gemini_multiround_usage.py`, `packages/ai-parrot/tests/unit/clients/test_emit_round_event.py`
- **Responsibility**: Instrument primary chat and stream attempts, mark the role of auxiliary work explicitly and distinguish denied dispatch from executed work. Never issue an extra request for telemetry.
- **Depends on**: M1
- **Interface Skeleton**

```python
# AbstractClient — verified: packages/ai-parrot/src/parrot/clients/base.py:356
def _record_provider_attempt(self, *, role: str, elapsed_ms: float, retry: bool) -> None:
    """Accept bounded role labels. # shortcut: exact Google chat coverage, expand after provider trace tests."""

# ToolManager — verified: packages/ai-parrot/src/parrot/tools/manager.py:304
def _record_tool_execution(self, *, elapsed_ms: float, failed: bool) -> None:
    """Record completed body timing only. Preserve execution exceptions and never inspect payloads."""
```

### Module 4: Catalog and encoder attribution

- **Path**: `packages/ai-parrot-server/src/parrot/handlers/user_objects.py`, `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py`, `packages/ai-parrot/src/parrot/skills/store.py`, `packages/ai-parrot-server/tests/handlers/test_dataset_refresh_sessions.py`
- **Responsibility**: Time data lookup, wait, actual replay and skill setup. Read adoption and acquisition outcomes directly from their owners. Bind to FEAT-1034 and FEAT-1035 after merge. Preserve their opt-out behavior.
- **Depends on**: M1, plus FEAT-1034 and FEAT-1035 merged into `dev` (blocking)
- **Interface Skeleton**

```python
# DatasetManager — verified: packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:794
def _record_catalog_adoption(self, *, hits: int, misses: int, wait_ms: float) -> None:
    """Count eligible entries only. Never record names, filters or policy outcomes."""

# SkillRegistry — verified: packages/ai-parrot/src/parrot/skills/store.py:198
def _record_encoder_acquisition(self, *, reused: bool | None, elapsed_ms: float) -> None:
    """Report a known lease outcome or unknown. Never emit model keys or user text."""
```

## 4. Test Specification

### Unit Tests

| Test | Module | Description |
| --- | --- | --- |
| `test_summary_clock` | M1 | Fake clock, overlapping intervals, nonfinite values, unknown labels, one-shot finish, null versus zero and late activity. |
| `test_turn_performance_metrics` | M1 | `TurnPerformanceEvent` updates the turn and phase histograms with only the five bounded labels; null phases record nothing; the event has no identity or content fields. Server-Timing rendering omits null durations. |
| `test_turn_scope` | M2 | Two users on one bot, cross-task stream close, forgotten callback, thrown sink, early lease failure and nested ask. Exactly one lifecycle event per turn; none when disabled. Non-streaming AgentTalk carries `Server-Timing` when enabled and never when disabled or streaming. |
| `test_provider_roles` | M3 | One generation with no tools, retries, two parallel tools, blocked attempt, repair, auxiliary work and missing provider coverage. Preserve token totals. |
| `test_data_phase_counts` | M4 | Verify cold, hit, wait and bypass, unknown encoder, fresh and reused encoder, and no caller information in serialized output. |

### Integration Tests

| Test | Description |
| --- | --- |
| `test_verizon_replay` | A scripted trace of primary calculation, formatting and final text plus one auxiliary call yields three primary generations, two tool rounds and two executions. Removing the formatting round yields two generations and one execution. |
| `test_agenttalk_stream_summary` | Stream many chunks, close early and simulate a 503 before dispatch. Each case produces one correctly scoped result and unchanged wire events. |
| `test_two_sessions_cold_then_warm` | Simulate two initial dataset fetches outside the turn. Two warm entries give two hits, zero misses and no extra fetches inside each session. Verify identical behavior with collection off. |

### Validation Contract

tests:
- packages/ai-parrot/tests/unit/observability/test_metrics_subscriber.py
- packages/ai-parrot/tests/unit/clients/test_emit_round_event.py
- packages/ai-parrot-client-google/tests/unit/test_gemini_multiround_usage.py
- packages/ai-parrot-server/tests/manager/test_scoped_bot_lifecycle.py
- packages/ai-parrot-server/tests/handlers/test_dataset_refresh_sessions.py
markers: none

### Test Data / Fixtures

Use deterministic time, recorded synthetic event ordering, a stub provider and local fake catalog. Represent parallel intervals with a barrier. Use sentinel secrets and identifiers to assert absence from summaries and logs. The expected warm operation has 2 hits, 0 misses and a confirmed reused encoder. Compare the 4.6-second catalog trace separately from model time.

## 5. Acceptance Criteria

- [ ] AC1. Disabled collection adds no per-turn recorder, log, lifecycle event, metric or header. Enabled direct, AgentTalk and stream paths emit the log, hook and `TurnPerformanceEvent` exactly once on success, error or cancellation, and non-streaming AgentTalk responses carry a `Server-Timing` header.
- [ ] AC2. Repeated close and detached tasks do not mutate a finished turn. Parallel intervals obey elapsed clock time. No session, tenant, prompt, parameters, dataset names, raw exceptions or tokens appear in labels, the lifecycle event or the `Server-Timing` header. Metric labels are limited to `agent_name`, `boundary`, `streaming`, `status` and `coverage`.
- [ ] AC3. A no-tool chat counts one primary generation. The three-call and two-call fixtures count correctly even with auxiliary work, tool batches and hundreds of streamed chunks.
- [ ] AC4. Retries, schema repairs, tool refusals and actual execution are distinct. Provider usage and downstream responses remain unchanged. Missing instrumentation produces null with partial coverage.
- [ ] AC5. Cache, setup, catalog and encoder fields reproduce the synthetic cold and warm traces. A callback failure preserves the original application outcome.
- [ ] AC6. The §4 contract passes offline, including existing behavior with the feature disabled. Edit scope stays within §3 and §6. The §10 page passes `parrot sdd techwiki check`.

## 6. Codebase Contract

### Verified Imports

```python
from parrot.bots.abstract import AbstractBot  # verified: packages/ai-parrot/src/parrot/bots/abstract.py:325
from parrot.bots.base import BaseBot  # verified: packages/ai-parrot/src/parrot/bots/base.py:249
from parrot.clients.base import AbstractClient  # verified: packages/ai-parrot/src/parrot/clients/base.py:356
from parrot.core.events.lifecycle.events.client import ClientRoundEvent  # verified: packages/ai-parrot/src/parrot/core/events/lifecycle/events/client.py:227
from parrot.tools.manager import ToolManager  # verified: packages/ai-parrot/src/parrot/tools/manager.py:304
from parrot.handlers.agent import AgentTalk  # verified: packages/ai-parrot-server/src/parrot/handlers/agent.py:384
```

### Existing Class Signatures

These declarations describe the base revision. Each block groups signatures by file. §3 identifies the proposed additions.

```python
class AbstractBot(MCPEnabledMixin, DBInterface, LocalKBMixin, EventEmitterMixin, ToolInterface, VectorInterface, ABC):  # verified: packages/ai-parrot/src/parrot/bots/abstract.py:325

class BaseBot(AbstractBot):  # verified: packages/ai-parrot/src/parrot/bots/base.py:249
    async def ask(self, question: str, session_id: Optional[str] = None, user_id: Optional[str] = None, search_type: str = "similarity", search_kwargs: dict = None, metric_type: Optional[str] = None, use_vector_context: bool = True, use_conversation_history: bool = True, return_sources: bool = True, memory: Optional[Callable] = None, ensemble_config: dict = None, ctx: Optional[RequestContext] = None, permission_context: Optional[Any] = None, a2ui_surface_state: Optional[Any] = None, structured_output: Optional[Union[Type[BaseModel], StructuredOutputConfig]] = None, system_prompt: Optional[str] = None, output_mode: OutputMode = OutputMode.DEFAULT, format_kwargs: dict = None, use_tools: bool = True, trace_context=None, tenant: Optional[str] = None, *, persist_turn: bool = True, **kwargs) -> AIMessage:  # verified: packages/ai-parrot/src/parrot/bots/base.py:1440
    async def ask_stream(self, question: str, session_id: Optional[str] = None, user_id: Optional[str] = None, search_type: str = "similarity", search_kwargs: dict = None, metric_type: Optional[str] = None, use_vector_context: bool = True, use_conversation_history: bool = True, return_sources: bool = True, memory: Optional[Callable] = None, ensemble_config: dict = None, ctx: Optional[RequestContext] = None, permission_context: Optional[Any] = None, structured_output: Optional[Union[Type[BaseModel], StructuredOutputConfig]] = None, output_mode: OutputMode = OutputMode.DEFAULT, system_prompt: Optional[str] = None, use_tools: bool = True, trace_context=None, *, persist_turn: bool = True, tenant: Optional[str] = None, **kwargs) -> AsyncIterator[Union[str, AIMessage]]:  # verified: packages/ai-parrot/src/parrot/bots/base.py:2425

class PandasAgent(IntentRouterMixin, BasicAgent):  # verified: packages/ai-parrot/src/parrot/bots/data.py:520
    async def ask_stream(self, *args: Any, **kwargs: Any) -> AsyncIterator[Any]:  # verified: packages/ai-parrot/src/parrot/bots/data.py:1926
    async def ask(self, question: str, session_id: Optional[str] = None, user_id: Optional[str] = None, use_conversation_history: bool = True, memory: Optional[Any] = None, ctx: Optional[Any] = None, structured_output: Optional[Any] = None, output_mode: Any = None, format_kwargs: dict = None, return_structured: bool = True, use_tools: bool = True, **kwargs) -> AIMessage:  # verified: packages/ai-parrot/src/parrot/bots/data.py:2285

class AbstractClient(EventEmitterMixin, ABC):  # verified: packages/ai-parrot/src/parrot/clients/base.py:356
    def _emit_round_event(self, tc: "TraceContext", *, client_name: str, model: str, round_number: int, usage: "Optional[CompletionUsage]", raw_usage: "Optional[dict]", tool_calls: "Sequence[str]", duration_ms: float) -> None:  # verified: packages/ai-parrot/src/parrot/clients/base.py:782
    async def _execute_tool(self, tool_name: str, parameters: Dict[str, Any], tool_context: Optional[Dict[str, Any]] = None) -> Any:  # verified: packages/ai-parrot/src/parrot/clients/base.py:1850

class GoogleGenAIClient(AbstractClient, GoogleGeneration, GoogleAnalysis):  # verified: packages/ai-parrot-client-google/src/parrot/clients/google/client.py:111
    async def _handle_multiturn_function_calls(self, chat, initial_response, all_tool_calls: List[ToolCall], original_prompt: Optional[str] = None, model: str = None, max_iterations: int = 15, config: GenerateContentConfig = None, max_retries: int = 3, lazy_loading: bool = False, active_tool_names: Optional[set] = None, session_id: Optional[str] = None, messages: Optional[List[Dict[str, Any]]] = None, stop_tools: Optional[set] = None, round_tc: Optional[Any] = None, initial_round_usage: Optional[CompletionUsage] = None, initial_round_raw_usage: Optional[dict] = None, initial_round_duration_ms: float = 0.0, usage_state: Optional[Dict[str, Any]] = None, generation_budget: Optional[GenerationBudget] = None, history: Optional[Sequence[Any]] = None) -> Any:  # verified: packages/ai-parrot-client-google/src/parrot/clients/google/client.py:2569
    async def _ask_stream_with_request_tools(self, prompt: str, model: Union[str, GoogleModel] = None, max_tokens: Optional[int] = None, temperature: Optional[float] = None, files: Optional[List[Union[str, Path]]] = None, system_prompt: Optional[str] = None, structured_output: Union[type, StructuredOutputConfig] = None, history: Optional[Sequence[HistoryMessage]] = None, retry_config: Optional[StreamingRetryConfig] = None, on_max_tokens: Optional[str] = "retry", tools: Optional[List[Dict[str, Any]]] = None, use_tools: Optional[bool] = None, use_thinking: Optional[bool] = None, thinking_level: Optional[Union[str, Any]] = None, thinking_budget: Optional[int] = None, deep_research: bool = False, agent_config: Optional[Dict[str, Any]] = None, lazy_loading: bool = False, max_iterations: int = 15, **kwargs) -> AsyncIterator[Union[str, AIMessage]]:  # verified: packages/ai-parrot-client-google/src/parrot/clients/google/client.py:4946

class ToolManager(MCPToolManagerMixin):  # verified: packages/ai-parrot/src/parrot/tools/manager.py:304
    async def execute_tool(self, tool_name: str, parameters: Dict[str, Any], permission_context: Optional["PermissionContext"] = None, *, return_tool_result: bool = False, request_tools: Optional[Mapping[str, Any]] = None) -> Any:  # verified: packages/ai-parrot/src/parrot/tools/manager.py:1993

class ClientRoundEvent(LifecycleEvent):  # verified: packages/ai-parrot/src/parrot/core/events/lifecycle/events/client.py:227

class MetricsSubscriber:  # verified: packages/ai-parrot/src/parrot/observability/subscribers/metrics.py:56
    def register(self, registry: "EventRegistry") -> None:  # verified: packages/ai-parrot/src/parrot/observability/subscribers/metrics.py:181
    async def _on_client_round(self, event: ClientRoundEvent) -> None:  # verified: packages/ai-parrot/src/parrot/observability/subscribers/metrics.py:260

class AgentTalk(SafeUploadMixin, BaseView):  # verified: packages/ai-parrot-server/src/parrot/handlers/agent.py:384
    async def _bind_session_datasets(self, agent: AbstractBot, request_session: Any, dataset_context: Optional[str], turn_scope: contextlib.ExitStack, *, evict_tables: bool = True) -> None:  # verified: packages/ai-parrot-server/src/parrot/handlers/agent.py:1582
    async def _run_agent_request(self, agent: AbstractBot, *, runner: Optional[Callable[[AbstractBot], Awaitable[web.Response]]] = None, **kwargs: Any) -> web.Response:  # verified: packages/ai-parrot-server/src/parrot/handlers/agent.py:2422

class UserObjectsHandler:  # verified: packages/ai-parrot-server/src/parrot/handlers/user_objects.py:45
    async def _configure_catalog_dataset_manager(self, request_session: Any, agent: "PandasAgent", agent_name: Optional[str], context: Optional[str], catalog: DataCatalog, *, request: Optional[Any] = None, scope: Optional[RequestScope] = None, permission_context: Optional[Any] = None) -> DatasetManager:  # verified: packages/ai-parrot-server/src/parrot/handlers/user_objects.py:698

class DatasetManager(AbstractToolkit):  # verified: packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:794
    async def replay_datasources(self, datasources: Sequence[Any]) -> list[str]:  # verified: packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:2909

class SkillRegistry:  # verified: packages/ai-parrot/src/parrot/skills/store.py:198
    async def configure(self, extraction_llm: Any | None = None, embedding_model: Any | None = None) -> None:  # verified: packages/ai-parrot/src/parrot/skills/store.py:275
```

`packages/ai-parrot/src/parrot/clients/base.py:854` sends round events asynchronously. The current nonstream first send, continuation, fallback and reformat sites are `packages/ai-parrot-client-google/src/parrot/clients/google/client.py:4307`, `packages/ai-parrot-client-google/src/parrot/clients/google/client.py:2959`, `packages/ai-parrot-client-google/src/parrot/clients/google/client.py:3130` and `packages/ai-parrot-client-google/src/parrot/clients/google/client.py:4570`. Stream send, synthesis and reformat are at `packages/ai-parrot-client-google/src/parrot/clients/google/client.py:5207`, `packages/ai-parrot-client-google/src/parrot/clients/google/client.py:5473` and `packages/ai-parrot-client-google/src/parrot/clients/google/client.py:5590`. `packages/ai-parrot-server/src/parrot/handlers/user_objects.py:732` resolves the caller. `packages/ai-parrot/src/parrot/tools/manager.py:2009` explains why a refused dispatch has no execution start.

### Integration Points

| New component | Connects to | Via | Verified at |
| --- | --- | --- | --- |
| M2 | AgentTalk | Wrap the scoped request and session binding | `packages/ai-parrot-server/src/parrot/handlers/agent.py:2422` |
| M2 | BaseBot and PandasAgent | Join direct and streaming lifetimes | `packages/ai-parrot/src/parrot/bots/base.py:1440` |
| M3 | AbstractClient | Observe client and tool boundaries | `packages/ai-parrot/src/parrot/clients/base.py:782` |
| M3 | GoogleGenAIClient | Record actual chat requests | `packages/ai-parrot-client-google/src/parrot/clients/google/client.py:4946` |
| M3 | ToolManager | Count actual execution only | `packages/ai-parrot/src/parrot/tools/manager.py:1993` |
| M4 | UserObjectsHandler | Time caller-view resolution | `packages/ai-parrot-server/src/parrot/handlers/user_objects.py:698` |
| M4 | SkillRegistry | Observe ownership and reuse | `packages/ai-parrot/src/parrot/skills/store.py:275` |

### Does NOT Exist (Anti-Hallucination)

- `TurnPerformanceMetrics` — There is no typed summary spanning setup, data and provider work. Search `rg -n TurnPerformanceMetrics packages/*/src -g "*.py"` returned no matches.
- `collect_turn_performance` — No AbstractBot option controls turn-wide performance reporting. Search `rg -n collect_turn_performance packages/*/src -g "*.py"` returned no matches.
- `_record_provider_attempt` — Existing round events do not count every SDK attempt. Search `rg -n _record_provider_attempt packages/*/src -g "*.py"` returned no matches.
- `TurnPerformanceEvent` — No lifecycle event carries a per-turn performance summary. Search `rg -n TurnPerformanceEvent packages/*/src -g "*.py"` returned no matches.
- `Server-Timing` — No handler sets this header. Search `rg -n Server-Timing packages/*/src` returned no matches.
- `_record_catalog_adoption` — The current counters do not distinguish authorized adoption, bypass or a load wait. Search `rg -n _record_catalog_adoption packages/*/src -g "*.py"` returned no matches.

### Edit Sites (Blueprint Anchors)

Verified against: `0fad04d490570e1659d2b788ceb4d284d1ce1c0e`. Counts use fixed-string grep. Recheck before task generation. The documentation row belongs to §10.

| File | Action | Verbatim anchor line | Verified at | Occurrences |
| --- | --- | --- | --- | --- |
| `packages/ai-parrot/src/parrot/observability/turn.py` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/core/events/lifecycle/events/invoke.py` | MODIFY | `class AfterInvokeEvent(LifecycleEvent):` | `packages/ai-parrot/src/parrot/core/events/lifecycle/events/invoke.py:34` | 1 |
| `packages/ai-parrot/src/parrot/core/events/lifecycle/events/__init__.py` | MODIFY | `from parrot.core.events.lifecycle.events.invoke import (` | `packages/ai-parrot/src/parrot/core/events/lifecycle/events/__init__.py:19` | 1 |
| `packages/ai-parrot/src/parrot/observability/subscribers/metrics.py` | MODIFY | `    def register(self, registry: "EventRegistry") -> None:` | `packages/ai-parrot/src/parrot/observability/subscribers/metrics.py:181` | 1 |
| `packages/ai-parrot/tests/unit/observability/test_metrics_subscriber.py` | MODIFY | `async def test_full_cycle_records_request_and_tokens(metrics_setup) -> None:` | `packages/ai-parrot/tests/unit/observability/test_metrics_subscriber.py:46` | 1 |
| `packages/ai-parrot/src/parrot/bots/abstract.py` | MODIFY | `class AbstractBot(MCPEnabledMixin, DBInterface, LocalKBMixin, EventEmitterMixin, ToolInterface, VectorInterface, ABC):` | `packages/ai-parrot/src/parrot/bots/abstract.py:325` | 1 |
| `packages/ai-parrot/src/parrot/bots/base.py` | MODIFY | `    async def ask(` | `packages/ai-parrot/src/parrot/bots/base.py:1440` | 1 |
| `packages/ai-parrot/src/parrot/bots/data.py` | MODIFY | `    async def ask(` | `packages/ai-parrot/src/parrot/bots/data.py:2285` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | `    async def _run_agent_request(` | `packages/ai-parrot-server/src/parrot/handlers/agent.py:2422` | 1 |
| `packages/ai-parrot-server/tests/manager/test_scoped_bot_lifecycle.py` | MODIFY | `async def test_build_order_clone_override_first(stub_bot_factory):` | `packages/ai-parrot-server/tests/manager/test_scoped_bot_lifecycle.py:90` | 1 |
| `packages/ai-parrot/src/parrot/clients/base.py` | MODIFY | `    def _emit_round_event(` | `packages/ai-parrot/src/parrot/clients/base.py:782` | 1 |
| `packages/ai-parrot-client-google/src/parrot/clients/google/client.py` | MODIFY | `    async def _handle_multiturn_function_calls(` | `packages/ai-parrot-client-google/src/parrot/clients/google/client.py:2569` | 1 |
| `packages/ai-parrot/src/parrot/tools/manager.py` | MODIFY | `    async def execute_tool(` | `packages/ai-parrot/src/parrot/tools/manager.py:1993` | 1 |
| `packages/ai-parrot-client-google/tests/unit/test_gemini_multiround_usage.py` | MODIFY | `class TestGeminiMultiroundUsage:` | `packages/ai-parrot-client-google/tests/unit/test_gemini_multiround_usage.py:95` | 1 |
| `packages/ai-parrot/tests/unit/clients/test_emit_round_event.py` | MODIFY | `class TestEmitRoundEvent:` | `packages/ai-parrot/tests/unit/clients/test_emit_round_event.py:63` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/user_objects.py` | MODIFY | `    async def _configure_catalog_dataset_manager(` | `packages/ai-parrot-server/src/parrot/handlers/user_objects.py:698` | 1 |
| `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` | MODIFY | `    async def replay_datasources(self, datasources: Sequence[Any]) -> list[str]:` | `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:2909` | 1 |
| `packages/ai-parrot/src/parrot/skills/store.py` | MODIFY | `    async def configure(` | `packages/ai-parrot/src/parrot/skills/store.py:275` | 1 |
| `packages/ai-parrot-server/tests/handlers/test_dataset_refresh_sessions.py` | MODIFY | `class TestRefreshSessionCatalogs:` | `packages/ai-parrot-server/tests/handlers/test_dataset_refresh_sessions.py:123` | 1 |
| `wiki/architecture/10-observability.md` | MODIFY | `# 10. Observability — OpenLIT + OpenTelemetry` | `wiki/architecture/10-observability.md:1` | 1 |

## 7. Implementation Notes & Constraints

### Patterns to Follow

Compute total from elapsed monotonic time and convert to milliseconds once. Record body starts before dispatching actual work and outcomes in finally. Use trusted host-only controls. Preserve event registry subscribers. No mutable last-turn field on shared bots.

### Known Risks / Gotchas

A timeout may terminate the caller before an application log is flushed. Label closed and cancelled operations accurately. Provider-internal retries hidden from the client remain unobservable. Time spent waiting for a slow stream consumer contributes to wall time.

### External Dependencies

No new runtime dependency. Use standard library timing and context management plus Pydantic at `packages/ai-parrot/pyproject.toml:54`. Collection works without an optional exporter.

### Known Shortcuts

| Module | Shortcut | Limit | Upgrade when |
| --- | --- | --- | --- |
| M3 | Detailed generation accounting for Google chat | Unknown for opaque providers | Provider-specific fixtures prove complete send coverage |

## Decisions

```yaml
schema_version: 1
document_id: agent-turn-performance-metrics
entries:
  - id: bounded-turn-attribution
    statement: Per-turn summaries report measured phases and coverage without retaining user data.
    relation: constrains
    about: [clients, bots, server]
    targets: ["file:packages/ai-parrot/src/parrot/clients/base.py"]
    contradicts: []
    supersedes: []
    rationale: Provider events can arrive asynchronously and omit the first or terminal generation.
    rejected_alternatives: ["Infer model work from tool counts or stream chunks"]
```

## Consequences

<!-- decision-audit: input_digest=sha256:1b394f0ea5fff49317e7e2aeac011a9e62db09c3b1622bd05d7591fbd7ccd5a9 evaluation_digest=sha256:7ba248efe97c6140af38eb13e65c0f3915ed8a083e844f895a4f1778533211a2 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- none

Coverage:
- Subsystems: auth, bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, server, skills, tools
- Unmapped tags: agent-talk, latency, observability, streaming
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
      "auth",
      "bots",
      "clients",
      "config",
      "flows",
      "knowledge-graphindex",
      "knowledge-pageindex",
      "knowledge-wiki",
      "memory",
      "outputs",
      "server",
      "skills",
      "tools"
    ],
    "targets_resolved": 1,
    "targets_total": 1,
    "unmapped_tags": [
      "agent-talk",
      "latency",
      "observability",
      "streaming"
    ]
  },
  "diagnostics": [],
  "evaluation_digest": "sha256:7ba248efe97c6140af38eb13e65c0f3915ed8a083e844f895a4f1778533211a2",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:1b394f0ea5fff49317e7e2aeac011a9e62db09c3b1622bd05d7591fbd7ccd5a9",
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
    "structural_revision": "sha256:8010f7c1108d957ddc0b217ad072ecd51b67d2af4d13845ba96df2cf8593f4df",
    "taxonomy_digest": "27e82ce95be2f39f18b60533117a3fe30f38b4a95c87fb24c1911ecf4d2e4bda"
  },
  "status": "pass"
}
```

## 8. Open Questions

- [x] How should auxiliary work affect the round count? Report it separately and retain its cost in measured work.
- [x] Default for `collect_turn_performance`? Off (`False`); agents opt in. Disabled adds no recorder, log, event, metric or header.
- [x] Where is the summary sent besides the log and hook? Also as a `TurnPerformanceEvent` lifecycle event, which the existing `MetricsSubscriber` exports as histograms with bounded labels. No new exporter.
- [x] Is the summary exposed to the AgentTalk HTTP client? Yes, as a `Server-Timing` header on non-streaming responses when enabled; durations only, no identifiers. Streaming responses do not carry it, and a gateway-replaced response (504) never does.
- [x] How is M4 handled while FEAT-1034 and FEAT-1035 are unmerged? M4 tasks depend on both merging into `dev`; M1–M3 proceed now.

## 9. Design Research Cross-Check

Status: skipped (direct feature notes from the accepted discussion, with no accepted exploration file or completed intake record for the independent review).

| # | Suggestion (kind) | Disposition | Reason | Landed in |
| --- | --- | --- | --- | --- |

## 10. Documentation

- **Policy**: required
- **Pages**: `wiki/architecture/10-observability.md` — update. Define units, exact boundaries, null semantics, privacy, sample sanitized summaries, the `TurnPerformanceEvent` metrics and their labels, the `Server-Timing` header and its limits, and how to correlate app time with gateway observations.
- **API modules**: `parrot.observability.turn`, `parrot.bots.abstract`, `parrot.handlers.agent`

## Worktree Strategy

- **Isolation**: per-spec. One feature worktree with a sub-worktree per task.
- **Module graph**: M2 → M1 for the scope. M3 → M1 and M4 → M1 for recording. Independent modules can run concurrently.
- **Shared files**: None between modules. Recheck anchors in files also touched by FEAT-1034 through FEAT-1036.
- **Exclusive resources**: none. Tests use local fakes.
- **Cross-feature dependencies**: M4 is blocked until FEAT-1034 and FEAT-1035 are merged into `dev`, so actual adoption and lease outcomes exist; its tasks must record that dependency and must not ship a null-only placeholder. M1–M3 do not wait. FEAT-1036 is optional. Rebase shared edits to the client and bot entry points.

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-16 | Jesus Lara / Codex | Initial draft from the Verizon performance investigation. |
| 0.2 | 2026-12-15 | Jesus Lara / Claude | Resolved open questions (default off, lifecycle event + metrics subscriber, Server-Timing on non-streaming AgentTalk, M4 blocked on FEAT-1034/1035); status approved. |
