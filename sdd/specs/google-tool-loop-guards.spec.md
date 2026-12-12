---
type: feature
base_branch: dev
projects:
  - ai-parrot
  - ai-parrot-client-google
tags:
  - clients
  - google
  - gemini
  - tool-loop
  - guards
docs:
  policy: required
  pages:
    - wiki/clients/tool-loop-guards.md
    - wiki/clients/abstract-client.md
  api_modules:
    - parrot.clients.tool_loop_guard
    - parrot.clients.base
    - parrot.clients.google.client
---

# Feature Specification: Client Tool-Loop Spiral Guards (core) & GoogleGenAIClient Streaming Parity

**Feature ID**: FEAT-1013
**Date**: 2026-12-11
**Author**: Jesus Lara
**Status**: approved
**Target version**: 0.26.0

---

## 1. Motivation & Business Requirements

### Problem Statement
Multi-step agent workflows (such as a 3-step `entity_card -> search_docs -> read_doc` retrieval chain) degrade severely whenever an intermediate tool call fails or returns empty results: the model keeps guessing arguments until something outside it stops the loop.

Revision 0.2 of this spec treated that as a `GoogleGenAIClient` defect, on the evidence of one Gemini-only run (`benchmarks/google_roundtrip_verify/results/latest.md`). A second, cross-provider run on 2026-12-11 (`benchmarks/tool_surface_xclient/results/latest.md`: 224 cells, 8 models over OpenAI, Anthropic, Google and Amazon Nova, 3 repetitions per trap cell) shows it is a property of the tool loop, not of one provider:

| Provider | Unrecoverable search (`hard_trap`, atomic tools) — tool calls per run | Tokens per run | Runs cancelled at the harness cap (15 calls) |
|---|---|---|---|
| Google | 14.0 | 26.9K | 2/6 |
| Anthropic | 11.5 | 26.3K | 1/6 |
| Amazon Nova | 8.2 | 19.6K | 0/6 |
| OpenAI | 5.7 | 6.5K | 0/6 |

Concrete defects:

1. **No duplicate-failure blocking or retry-spiral circuit breaker in any client.** A failing or empty tool result is forwarded to the model with no memory of earlier failures in the same request. All 24 `hard_trap` atomic runs failed; they spent 9.8 tool calls and 18.9K tokens on average doing so.
2. **Outside `GoogleGenAIClient`, text `ask()` has no round limit at all.** `AnthropicClient.ask()` and `BedrockConverseBase.ask()` loop on `while True`, `OpenAIBaseClient` loops on `while getattr(result, "tool_calls", None)`; only their `ask_stream()` paths carry a 25-round safety cap. The benchmark had to impose its own call cap to bound those runs.
3. **`GoogleGenAIClient.ask_stream()` lacks forced synthesis on `max_iterations`**: unlike `ask()` (`_handle_multiturn_function_calls`), `ask_stream()` (`_ask_stream_with_request_tools`) leaves its streaming `while` loop when `iteration >= max_iterations` without a tool-free synthesis turn and falls back to `_create_simple_summary()`, returning the opaque `LLM_NO_FINAL_ANSWER` sentinel on 4/4 Gemini models.
4. **`GoogleGenAIClient.ask_stream()` never relaxes `FunctionCallingConfigMode.ANY -> AUTO`**, while `ask()` does after the first tool round.
5. **Hardcoded pandas-specific `loop_note` and synthesis prompt in `GoogleGenAIClient`**: both instruct every agent about `data_variable` / DataFrames, are absent from `ask_stream()`, and do not scale urgency as remaining tool rounds shrink.

### What the cross-provider run says about a guard

The run included a tool-level prototype of this guard (duplicate-failure block + exhaustion after 3 consecutive failed or empty calls, refusal returned in-band; it could not disable tools):

| Scenario | Without guard | With prototype guard (threshold 3) |
|---|---|---|
| `hard_trap` (unrecoverable) | 0/24 pass · 9.8 calls · 18.9K tokens · 3 runs at the cap | 0/24 pass · 4.9 calls · 9.8K tokens · 0 runs at the cap |
| `trap` (recoverable) | 16/24 pass | 9/24 pass |

Two conclusions drive this revision:

- **A guard limits damage; it does not raise the pass rate.** It turned every spiral into a short, honest failure on all four providers, so it belongs in core. Raising the pass rate takes guided tool errors or a composite tool (56/56 each in the same run), which are separate features (see Non-Goals).
- **A threshold of 3 cuts real recoveries.** In the 64 runs that recovered from a failing search, the longest failure streak before the recovery was 1 (30 runs), 2 (24), 3 (8) or 4 (2). A threshold of 3 would have cut 10 of them, 4 would have cut 2, 5 none. At 5 the guard still removes about 45% of the wasted searches in `hard_trap` (4.8 executed instead of 8.8). The default therefore moves from 3 to 5 (see §8).

### Goals
- **G1 — Core guard.** Add a per-request `ToolLoopGuard` and Pydantic v2 `ToolLoopGuardConfig` in `parrot.clients.tool_loop_guard` that:
  - Short-circuits exact duplicate `(tool_name, canonical_args)` calls **only when an identical prior call in the same request failed or returned an empty result** (polling tools such as `plan_status` or `computer_screenshot`, whose prior call succeeded, are unaffected).
  - Tracks consecutive `error` / `empty` outcomes per tool (reset to `0` on any non-error, non-empty result) and marks the tool exhausted once `consecutive_failures >= max_consecutive_tool_failures` (default `5`); an exhausted tool is not executed again in that request and the model receives an in-band refusal telling it to answer with what it has.
  - Builds a concise, domain-neutral, budget-aware in-band `loop_note` and a shared forced-synthesis prompt.
- **G2 — One wiring point for every provider.** `AbstractClient` owns the guard: the config is a constructor keyword, a fresh guard is bound per `ask()` / `ask_stream()` call by an entry adapter installed in `AbstractClient.__init_subclass__` (next to the existing `budget_entry` adapter), and `AbstractClient._execute_tool()` applies the duplicate-failure and exhaustion gates. No provider package is edited to obtain G1's blocking behaviour.
- **G3 — `GoogleGenAIClient` spiral halt.** When every call of a round is blocked or exhausted (`force_synthesis_on_spiral=True`), `GoogleGenAIClient` disables tool calling (`FunctionCallingConfigMode.NONE` / `tools = None`) so the next turn is a grounded text answer, in both `ask()` and `ask_stream()`. Bypassed when `_computer_use_enabled(model)` is `True`.
- **G4 — `GoogleGenAIClient.ask_stream()` parity with `ask()`**: relax `ANY -> AUTO` after the first tool round, inject the in-band `loop_note`, and stream one tool-free forced synthesis turn when `max_iterations` is reached while the model is still requesting tools.
- **G5 — Domain-neutral notes.** The `data_variable` sentence is appended only when pandas tools are active or `extra_loop_hint` is supplied.
- **G6 — Backwards compatibility.** `tool_loop_guard: Optional[ToolLoopGuardConfig] = None` defaults to enabled with the thresholds above; `ToolLoopGuardConfig(enabled=False)` is the kill switch and restores today's behaviour exactly.
- **G7 — Live evidence.** `benchmarks/tool_surface_xclient` gains a switch for the core guard, and the feature is accepted only with a cross-provider run that reproduces the damage limit without the recovery loss (see §5).

### Non-Goals (explicitly out of scope)
- **Tool disabling, forced final turn and a round limit in the OpenAI, Anthropic and Bedrock clients.** They get G1/G2 (blocking and in-band refusals) but not G3. A tools-disabled final attempt exists in `OpenAIBaseClient` and `BedrockConverseBase` only as part of the FEAT-550 token-budget path, and `AnthropicClient` has none; reusing or generalising that path needs its own research. It will be added as an extension of this spec once M1 and M2 have landed (§8); it is not designed here. FEAT-1015 owns the round limit and tools-disabled final turn for BedrockConverseBase and OpenAIBaseClient; this extension retains AnthropicClient halting and guard adoption.
- **Guided tool errors as an `AbstractTool` contract** (an error envelope carrying valid values and a hint) and **composite / plan-as-tool facades**. The cross-provider run shows they are what raises the pass rate; they are toolkit-authoring features, complementary to loop guards.
- Modifying `GeminiClient` (v4 Interactions API) loops; it inherits G1/G2 through `AbstractClient` and nothing else.
- Blocking or deduplicating successful identical tool calls.
- Deferred: `stop_tools` forwarding on `GoogleGenAIClient.ask_stream()` — no Goal or criterion requires it.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:05c4e94f33dd8d563d519e7c17c6d7e9cbdb3116efb16d4fc202ddb4d6965c13 evaluation_digest=sha256:6c4b81618f26d0f9cfe81e95fca40c089aa8bce84014704413591f7b5e644f78 rules_version=1 status=pass -->

## 2. Architectural Design

### Overview
A single pure-Python state-machine module in core (`parrot.clients.tool_loop_guard`) encapsulates outcome classification, duplicate-failure caching, consecutive-failure circuit breaking, in-band `loop_note` formatting and forced-synthesis prompt generation. It imports nothing provider-specific.

**Per-request binding (core).** `AbstractClient.__init_subclass__` already wraps each concrete `ask` / `ask_stream` / `resume` / `invoke` with `budget_entry`. This feature wraps `ask` and `ask_stream` with a second adapter, `tool_loop_guard_entry`, which creates one `ToolLoopGuard(self._tool_loop_guard_config)` per call and binds it in a client-owned `ContextVar`, following the request-tools overlay (`request_scoped_tools` / `bind_request_tools`): a coroutine is bound for its whole duration; an async generator is bound around each `__anext__()` step, never across a `yield`. When a guard is already bound (a nested call), the adapter reuses it. The guard is never stored on `self`.

**Gate (core).** `AbstractClient._execute_tool()` reads the bound guard:
1. *Before dispatch*: `guard.check_blocked(tool_name, parameters)` returns a refusal payload when the tool is exhausted or the identical call already failed or returned empty. The tool is not executed and the payload is returned as the tool result.
2. *After dispatch*: `guard.record_outcome(tool_name, parameters, result)`; when the tool raises, the exception is recorded as an error and re-raised unchanged.
3. Interrupt-type exceptions that client loops already propagate (`HumanInteractionInterrupt`, `HitlAuditUnavailable`) are re-raised without being recorded as failures.

With no guard bound, or with `enabled=False`, `_execute_tool()` behaves exactly as today. `GoogleGenAIClient._execute_tool()` translates tool names and delegates to `super()._execute_tool()`, so it is covered; provider loops that dispatch tool calls from child tasks (`asyncio.gather`) see the same guard, because a task copies its creator's context and the guard is shared by reference.

**Spiral halt and streaming parity (`GoogleGenAIClient`).** The Google loops add no gate of their own. After each tool round they call `guard.drain_round_decisions()` and:
1. **Spiral circuit breaker**: if `guard.should_halt_tools(round_decisions)` is `True`, tool calling is disabled on the active config (`FunctionCallingConfigMode.NONE` if a function-calling config exists, else `config.tools = None`) — the mechanism `ask()` already uses for `stop_tools`. The model receives the tool responses plus the circuit-breaker `loop_note` and must answer in text on the next round.
2. **Domain-neutral, budget-aware `loop_note`**: injected in-band inside dict `FunctionResponse` payloads in both `ask()` and `ask_stream()`, escalating when remaining tool rounds `<= 1` or when a tool is exhausted.
3. **`ask_stream()` parity**: after round 1 relax `ANY` to `AUTO` on `chat._config`; when the streaming `while` loop exits at `max_iterations` with the last round still requesting tools and no assistant text emitted, disable tools on `chat._config` and stream one final synthesis turn via `chat.send_message_stream(synthesis_prompt)` before falling back to `_create_simple_summary()`.
4. **Computer use**: when `_computer_use_enabled(model)` is `True` the loop calls `guard.suspend()`, which turns the bound guard into a no-op for that request.

### Component Diagram
```
AbstractClient.__init_subclass__
        └── ask / ask_stream  ──wrapped by──▶  tool_loop_guard_entry  (binds one ToolLoopGuard per call)

<any provider>.ask() / ask_stream()
        └── AbstractClient._execute_tool(name, params)
                ├── guard.check_blocked(name, params)
                │       ├── HIT  ──▶ in-band refusal payload (tool NOT executed)
                │       └── MISS ──▶ ToolManager.execute_tool(...)
                └── guard.record_outcome(name, params, result | exception)

GoogleGenAIClient loops only
        ├── guard.drain_round_decisions() ──▶ guard.should_halt_tools(...) ──▶ FunctionCallingConfigMode.NONE / tools = None
        ├── guard.build_loop_note(...)    ──▶ FunctionResponse.response["loop_note"]
        └── max_iterations reached        ──▶ disable tools + guard.build_forced_synthesis_prompt(...)
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `AbstractClient.__init__` | extends | Accepts `tool_loop_guard: Optional[ToolLoopGuardConfig] = None`; stores `self._tool_loop_guard_config`. Every provider receives it through `**kwargs`. |
| `AbstractClient.__init_subclass__` | extends | Wraps concrete `ask` / `ask_stream` with `tool_loop_guard_entry` before `budget_entry`. |
| `AbstractClient._execute_tool` | extends | Applies the pre-dispatch gate and records the outcome on the bound guard. |
| `parrot.clients.__init__` | exports | Re-exports `ToolLoopGuard` and `ToolLoopGuardConfig`. |
| `GoogleGenAIClient._handle_multiturn_function_calls` | extends | Reads round decisions, injects `loop_note`, disables tools on spiral halt, uses the shared forced-synthesis prompt. |
| `GoogleGenAIClient._ask_stream_with_request_tools` | extends | Same as above, plus `ANY -> AUTO` and the streamed forced synthesis turn. |
| `benchmarks/tool_surface_xclient` | extends | `--client-guard {on,off}` builds each client with the core guard enabled or disabled. |

### Data Models
```python
class ToolLoopGuardConfig(BaseModel):
    """Configuration for per-request tool-loop spiral guards."""

    model_config = ConfigDict(extra="forbid")

    enabled: bool = Field(default=True, description="Master toggle for tool-loop spiral guards.")
    dedup_identical_failures: bool = Field(
        default=True,
        description="Block re-execution of identical (tool_name, args) calls that already failed or returned empty.",
    )
    max_consecutive_tool_failures: int = Field(
        default=5,
        ge=1,
        le=20,
        description="Consecutive error/empty outcomes on one tool before it is exhausted for the request.",
    )
    force_synthesis_on_spiral: bool = Field(
        default=True,
        description="Disable further tool calls when every call in a round is blocked or exhausted (clients that support it).",
    )
    nudge_from_iteration: int = Field(
        default=2,
        ge=1,
        le=50,
        description="1-based tool round from which the in-band budget loop_note is attached.",
    )
    extra_loop_hint: Optional[str] = Field(
        default=None,
        description="Optional domain-specific suffix appended to loop_note and forced synthesis prompts.",
    )


@dataclass(frozen=True)
class ToolGuardDecision:
    """Per-call evaluation recorded by ToolLoopGuard."""

    tool_name: str
    is_error: bool
    is_empty: bool
    duplicate_blocked: bool
    consecutive_failures: int
    exhausted: bool
    reason: str
```

### New Public Interfaces
```python
# parrot.clients.tool_loop_guard (re-exported from parrot.clients)
class ToolLoopGuardConfig(BaseModel): ...
class ToolGuardDecision: ...
class ToolLoopGuard:
    def __init__(self, config: Optional[ToolLoopGuardConfig] = None) -> None: ...
    @property
    def enabled(self) -> bool: ...
    def suspend(self) -> None: ...
    def check_blocked(self, tool_name: str, args: Mapping[str, Any]) -> Optional[Dict[str, Any]]: ...
    def record_outcome(self, tool_name: str, args: Mapping[str, Any], result: Any, *, was_blocked: bool = False) -> ToolGuardDecision: ...
    def drain_round_decisions(self) -> List[ToolGuardDecision]: ...
    def should_halt_tools(self, round_decisions: Sequence[ToolGuardDecision]) -> bool: ...
    def build_loop_note(self, iteration: int, max_iterations: int, decision: Optional[ToolGuardDecision] = None, *, include_data_variable_hint: bool = False) -> Optional[str]: ...
    def build_forced_synthesis_prompt(self, *, reason: Literal["max_iterations", "spiral_guard"] = "max_iterations", include_data_variable_hint: bool = False) -> str: ...

def tool_loop_guard_entry(method: Callable) -> Callable: ...

# parrot.clients.base.AbstractClient
def bind_tool_loop_guard(self, guard: Optional[ToolLoopGuard]) -> Token: ...
def reset_tool_loop_guard(self, token: Token) -> None: ...
def _current_tool_loop_guard(self) -> Optional[ToolLoopGuard]: ...
```

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: `ToolLoopGuard`, `ToolLoopGuardConfig`, `tool_loop_guard_entry` | R7 | `pydantic.BaseModel` — `packages/ai-parrot/pyproject.toml:54`; `ToolResult` — verified: `packages/ai-parrot/src/parrot/tools/abstract.py:392`; adapter shape copied from `request_scoped_tools` — verified: `packages/ai-parrot/src/parrot/clients/base.py:306`; stdlib `dataclasses`, `json`, `functools`, `inspect`. Nothing covers per-request tool-call failure dedup or spiral circuit breaking: Does NOT Exist `ToolLoopGuard` (query: `grep -rn "ToolLoopGuard\|tool_loop_guard" packages/*/src`) | G1; ACs 1, 3, 4 | 1 new module | ~210 |
| M2: `AbstractClient` guard wiring | R6 | `AbstractClient.__init_subclass__` + `budget_entry` — verified: `packages/ai-parrot/src/parrot/clients/base.py:391-398`; `AbstractClient._execute_tool` — verified: `base.py:1834`; per-client `ContextVar` pattern `_request_tools_contextvar` — verified: `base.py:1897`; `M1` | G2, G6; ACs 3, 4, 7, 8 | Modify `__init__`, `__init_subclass__`, `_execute_tool`; add 3 small methods; exports in `parrot/clients/__init__.py` | ~70 |
| M3: `GoogleGenAIClient` spiral halt & `ask_stream` parity | R6 | `GoogleGenAIClient._handle_multiturn_function_calls` — verified: `packages/ai-parrot-client-google/src/parrot/clients/google/client.py:2546`; `GoogleGenAIClient._ask_stream_with_request_tools` — verified: `client.py:4923`; `GoogleGenAIClient._computer_use_enabled` — verified: `client.py:510`; `M1`, `M2` | G3, G4, G5; ACs 5, 6, 7 | Modify the two loops; helpers `_relax_any_tool_mode`, `_disable_tool_calling_on_config`, `_has_pandas_repl_tool` | ~100 |
| M4: live validation switch in `benchmarks/tool_surface_xclient` | R6 | `run_cell` / `LLMFactory.create(spec)` — verified: `benchmarks/tool_surface_xclient/runner.py`; `M2` | G7; AC 9 | `--client-guard {on,off}` flag threaded to client construction | ~20 |

Totals: 4 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 3 · new 1 · deferred 5 · est. new LOC ~400

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1 | yes | Exact Pydantic schema, `ToolGuardDecision` fields, canonical JSON signature, empty/error classifier rules, adapter binding rules and method signatures fixed below | — |
| M2 | no | — | Edits `parrot/clients/base.py`, the foundation every provider inherits; the `__init_subclass__` wrapping order and the exception paths of `_execute_tool` need a reviewer-grade implementer |
| M3 | yes | Exact anchor lines in `client.py`, computer-use bypass, `ANY -> AUTO` relaxation, spiral-halt disable path and `ask_stream` forced synthesis flow fixed below | — |
| M4 | yes | One CLI flag, one constructor keyword | — |

### Module 1: `ToolLoopGuard`, `ToolLoopGuardConfig`, `tool_loop_guard_entry`
- **Path**: `packages/ai-parrot/src/parrot/clients/tool_loop_guard.py`
- **Responsibility**: Pure, synchronous, per-request guard state machine plus the entry adapter that binds one guard per call. Classifies `error` / `empty` tool outputs, caches failing `(tool_name, canonical_args)` signatures, tracks consecutive failures per tool, refuses blocked calls, records the decisions of the current round, decides when a client should halt tool calling, and formats `loop_note` and forced-synthesis prompts.
- **Depends on**: `pydantic` (`BaseModel`, `ConfigDict`, `Field`), `parrot.tools.abstract.ToolResult`, Python stdlib (`dataclasses`, `json`, `functools`, `inspect`). It must not import `parrot.clients.base` at module level (`base.py` imports this module).
- **Interface Skeleton** *(signatures + docstrings only — bodies belong to task blueprints, FEAT-545)*:
  ```python
  # packages/ai-parrot/src/parrot/clients/tool_loop_guard.py  (new)
  from __future__ import annotations

  from dataclasses import dataclass
  from typing import Any, Callable, Dict, List, Literal, Mapping, Optional, Sequence, Tuple

  from pydantic import BaseModel, ConfigDict, Field

  from parrot.tools.abstract import ToolResult  # verified: packages/ai-parrot/src/parrot/tools/abstract.py:392


  class ToolLoopGuardConfig(BaseModel):
      """Validated configuration for per-request tool-loop guards.

      Rejects unknown fields (``extra="forbid"``) and enforces positive bounds on
      ``max_consecutive_tool_failures`` (1..20) and ``nudge_from_iteration`` (1..50).
      """

      model_config = ConfigDict(extra="forbid")

      enabled: bool = Field(default=True)
      dedup_identical_failures: bool = Field(default=True)
      max_consecutive_tool_failures: int = Field(default=5, ge=1, le=20)
      force_synthesis_on_spiral: bool = Field(default=True)
      nudge_from_iteration: int = Field(default=2, ge=1, le=50)
      extra_loop_hint: Optional[str] = Field(default=None)


  @dataclass(frozen=True)
  class ToolGuardDecision:
      """Immutable per-tool-call guard verdict."""

      tool_name: str
      is_error: bool
      is_empty: bool
      duplicate_blocked: bool
      consecutive_failures: int
      exhausted: bool
      reason: str


  def canonical_call_signature(tool_name: str, args: Mapping[str, Any]) -> str:
      """Return a deterministic canonical string key for ``(tool_name, args)``.

      Normalizes nested dict key order via ``json.dumps(..., sort_keys=True, default=str)``
      so semantically identical argument dicts produce identical signatures.
      """


  def classify_tool_outcome(result: Any) -> Tuple[bool, bool, str]:
      """Classify a raw tool result as ``(is_error, is_empty, reason)``.

      Rules:
      - ``Exception`` or ``ToolResult(status="error")`` or dict with truthy ``error`` -> ``(True, False, reason)``.
      - ``None``, whitespace-only ``str``, empty ``list``/``dict``/``tuple``, or dict whose
        collection key (``hits``, ``results``, ``items``, ``documents``, ``rows``) is empty
        or ``total == 0`` (when no non-empty payload keys exist) -> ``(False, True, reason)``.
      - Unwraps ``ToolResult.result`` when ``status != "error"`` before checking emptiness.
      - All other values -> ``(False, False, "ok")``.
      """


  class ToolLoopGuard:
      """Per-request stateful tool-loop spiral guard.

      One instance per ``ask()`` / ``ask_stream()`` call, bound by ``tool_loop_guard_entry``;
      concurrent requests sharing one client never share an instance.
      """

      def __init__(self, config: Optional[ToolLoopGuardConfig] = None) -> None:
          """Initialize guard state from ``config`` (defaults to ``ToolLoopGuardConfig()``)."""

      @property
      def enabled(self) -> bool:
          """Return ``True`` when the guard is active (config enabled and not suspended)."""

      @property
      def config(self) -> ToolLoopGuardConfig:
          """Return the active ``ToolLoopGuardConfig``."""

      def suspend(self) -> None:
          """Turn this instance into a no-op for the rest of the request (computer-use loops)."""

      def check_blocked(self, tool_name: str, args: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
          """Return an in-band refusal dict when the call must not execute, else ``None``.

          Refuses when ``tool_name`` is exhausted, or when ``dedup_identical_failures`` is on
          and an identical ``(tool_name, args)`` call already failed or returned empty in this
          request. The dict carries ``status`` (``"tool_exhausted"`` | ``"duplicate_blocked"``)
          and a ``message`` telling the model to change arguments or answer with what it has.
          A refusal is itself recorded as a decision (``duplicate_blocked=True``). Returns
          ``None`` when the guard is disabled. Never refuses a repeat of a successful call.
          """

      def record_outcome(
          self,
          tool_name: str,
          args: Mapping[str, Any],
          result: Any,
          *,
          was_blocked: bool = False,
      ) -> ToolGuardDecision:
          """Update consecutive-failure state and the failure cache for one executed call.

          Resets ``tool_name``'s counter to ``0`` on any non-error, non-empty result.
          Increments it and records the signature on ``error`` or ``empty``. Marks
          ``exhausted=True`` when ``consecutive_failures >= config.max_consecutive_tool_failures``.
          Appends the decision to the current round.
          """

      def drain_round_decisions(self) -> List[ToolGuardDecision]:
          """Return the decisions recorded since the last drain and start a new round."""

      def should_halt_tools(self, round_decisions: Sequence[ToolGuardDecision]) -> bool:
          """Return ``True`` when further tool calling should be disabled for synthesis.

          Holds when the guard is enabled, ``config.force_synthesis_on_spiral`` is ``True``,
          ``round_decisions`` is non-empty, and every decision is ``duplicate_blocked`` or ``exhausted``.
          """

      def build_loop_note(
          self,
          iteration: int,
          max_iterations: int,
          decision: Optional[ToolGuardDecision] = None,
          *,
          include_data_variable_hint: bool = False,
      ) -> Optional[str]:
          """Build an in-band ``loop_note`` string for a dict tool-response payload.

          Returns ``None`` when no nudge applies (``iteration < nudge_from_iteration`` and no
          failure/exhaustion decision). Escalates when ``decision.exhausted`` or
          ``decision.duplicate_blocked`` or when ``max_iterations - iteration <= 1``. Appends the
          ``data_variable`` sentence only when ``include_data_variable_hint=True``, and
          ``config.extra_loop_hint`` when configured.
          """

      def build_forced_synthesis_prompt(
          self,
          *,
          reason: Literal["max_iterations", "spiral_guard"] = "max_iterations",
          include_data_variable_hint: bool = False,
      ) -> str:
          """Return a tool-free final synthesis prompt shared by ``ask()`` and ``ask_stream()``."""


  def tool_loop_guard_entry(method: Callable) -> Callable:
      """Bind one fresh ``ToolLoopGuard`` for the duration of a client ``ask()`` / ``ask_stream()`` call.

      Mirrors ``request_scoped_tools``: a coroutine is bound for its whole duration; an async
      generator is bound around each ``__anext__()`` step and around ``aclose()``, never across
      a ``yield``. Builds the guard from ``self._tool_loop_guard_config``. When a guard is
      already bound in the current context (a nested call) it is reused and not reset. Marks
      the wrapper with ``__tool_loop_guarded__ = True`` so it is never applied twice.
      """
  ```

### Module 2: `AbstractClient` guard wiring
- **Path**: `packages/ai-parrot/src/parrot/clients/base.py` (and exports in `packages/ai-parrot/src/parrot/clients/__init__.py`)
- **Responsibility**: Own the guard configuration and its per-request binding for every provider, and apply the gates in the single tool-dispatch method.
- **Depends on**: Module 1.
- **Interface Skeleton** *(signatures + docstrings only — bodies belong to task blueprints, FEAT-545)*:
  ```python
  # packages/ai-parrot/src/parrot/clients/base.py
  # (modifies __init__:523, __init_subclass__:391, _execute_tool:1834)

  _GUARDED_METHODS: tuple[str, ...] = ("ask", "ask_stream")

  class AbstractClient(EventEmitterMixin, ABC):  # verified: packages/ai-parrot/src/parrot/clients/base.py:352
      def __init_subclass__(cls, **kwargs: Any) -> None:
          """Install the entry adapters on each concrete public text method.

          For a name in ``_GUARDED_METHODS`` the method is wrapped with ``tool_loop_guard_entry``
          first and ``budget_entry`` second, so the budget adapter stays outermost.
          """

      def __init__(
          self,
          preset: Optional[str] = None,
          tools: Optional[List[Union[str, AbstractTool]]] = None,
          use_tools: bool = False,
          debug: bool = True,
          tool_manager: Optional[ToolManager] = None,
          tool_loop_guard: Optional[ToolLoopGuardConfig] = None,  # NEW
          **kwargs,
      ):
          """Store ``self._tool_loop_guard_config = tool_loop_guard or ToolLoopGuardConfig()``.

          Raises ``TypeError`` when ``tool_loop_guard`` is neither ``None`` nor a ``ToolLoopGuardConfig``.
          """

      def bind_tool_loop_guard(self, guard: Optional[ToolLoopGuard]) -> "Token":
          """Bind ``guard`` in this client's ContextVar for the current context and return the token."""

      def reset_tool_loop_guard(self, token: "Token") -> None:
          """Restore the guard that was bound before ``bind_tool_loop_guard``."""

      def _current_tool_loop_guard(self) -> Optional[ToolLoopGuard]:
          """Return the guard bound for the current call, or ``None`` outside a guarded call."""

      async def _execute_tool(
          self,
          tool_name: str,
          parameters: Dict[str, Any],
          tool_context: Optional[Dict[str, Any]] = None,
      ) -> Any:
          """Execute a registered tool, applying the bound tool-loop guard.

          Returns the guard's refusal payload without executing when ``check_blocked`` refuses.
          Records the result, or the raised exception, on the guard. ``HumanInteractionInterrupt``
          and ``HitlAuditUnavailable`` are re-raised without being recorded.
          """
  ```

### Module 3: `GoogleGenAIClient` spiral halt & streaming parity
- **Path**: `packages/ai-parrot-client-google/src/parrot/clients/google/client.py`
- **Responsibility**: Use the guard bound by core inside `_handle_multiturn_function_calls()` (`ask()`) and `_ask_stream_with_request_tools()` (`ask_stream()`): halt tool calling on a spiral, inject the neutral `loop_note`, relax `ANY -> AUTO` after turn 1 in `ask_stream()`, and stream a tool-free forced synthesis turn in `ask_stream()` when `max_iterations` is exhausted while tool calls remain pending. `GoogleGenAIClient.__init__` is not modified: `tool_loop_guard` reaches `AbstractClient.__init__` through `**kwargs`.
- **Depends on**: Module 1, Module 2.
- **Interface Skeleton** *(signatures + docstrings only — bodies belong to task blueprints, FEAT-545)*:
  ```python
  # packages/ai-parrot-client-google/src/parrot/clients/google/client.py
  # (modifies _handle_multiturn_function_calls:2546, _ask_stream_with_request_tools:4923)

  class GoogleGenAIClient(AbstractClient, GoogleGeneration, GoogleAnalysis):  # verified: client.py:110
      @staticmethod
      def _relax_any_tool_mode(config: Any) -> None:
          """Relax ``FunctionCallingConfigMode.ANY`` to ``AUTO`` on ``config`` after turn 1.

          No-op when ``config`` has no ``tool_config.function_calling_config`` or mode is not ``ANY``.
          """

      @staticmethod
      def _disable_tool_calling_on_config(config: Any) -> None:
          """Disable further tool calling on ``config`` (sets ``mode = NONE`` or ``tools = None``)."""

      def _has_pandas_repl_tool(self) -> bool:
          """Return ``True`` if ``python_repl_pandas`` is registered in active request or manager tools."""
  ```

### Module 4: live validation switch
- **Path**: `benchmarks/tool_surface_xclient/__main__.py`, `benchmarks/tool_surface_xclient/runner.py`
- **Responsibility**: `--client-guard {on,off}` (default `on`) passes `tool_loop_guard=ToolLoopGuardConfig(enabled=...)` to `LLMFactory.create(...)` for every cell, so the `atomic` variant measures the core guard on each provider. The existing `atomic_guarded` variant (tool-level prototype) stays as the reference the 0.3 numbers came from.
- **Depends on**: Module 2.

---

## 4. Test Specification

### Unit Tests
| Test | Module | Description |
|---|---|---|
| `test_config_validation_bounds_and_extra_forbid` | Module 1 | Validates `ToolLoopGuardConfig` defaults (`max_consecutive_tool_failures == 5`), `extra="forbid"`, and bounds. |
| `test_canonical_signature_key_order_invariant` | Module 1 | Confirms `canonical_call_signature` normalizes nested key order and non-JSON primitives deterministically. |
| `test_classify_outcome_errors_empties_and_ok` | Module 1 | Covers `Exception`, `ToolResult(status="error")`, dict `{"error": True}`, `None`, `""`, `[]`, `{}`, `{"hits": [], "total": 0}`, and non-empty payloads. |
| `test_duplicate_failure_blocked_but_successful_poll_allowed` | Module 1 | A repeated failing/empty `(tool, args)` is refused; a repeated successful call is not. |
| `test_consecutive_failure_counter_resets_on_success` | Module 1 | Failures followed by a success reset the counter; `max_consecutive_tool_failures` consecutive failures set `exhausted=True` and later calls to that tool are refused with `tool_exhausted`. |
| `test_should_halt_tools_all_exhausted_or_blocked` | Module 1 | `should_halt_tools` is `True` only when every decision of the round is `duplicate_blocked` or `exhausted` and `force_synthesis_on_spiral=True`. |
| `test_drain_round_decisions_starts_new_round` | Module 1 | Decisions are returned once and the next drain starts empty. |
| `test_suspend_makes_guard_noop` | Module 1 | After `suspend()`, `check_blocked` returns `None` and nothing is refused. |
| `test_build_loop_note_escalation_and_pandas_hint_gating` | Module 1 | Neutral wording omits `data_variable` by default, includes it on request, escalates on the last round and on exhaustion. |
| `test_entry_binds_fresh_guard_per_call` | Module 2 | Two sequential `ask()` calls on a fake `AbstractClient` subclass see different guard instances; outside a call `_current_tool_loop_guard()` is `None`. |
| `test_entry_stream_binds_per_step` | Module 2 | An async-generator `ask_stream()` on a fake subclass sees its guard inside each step and none between consumer steps of another interleaved stream. |
| `test_execute_tool_refuses_duplicate_failure_without_dispatch` | Module 2 | The same failing call twice: `ToolManager.execute_tool` runs once, the second call returns the `duplicate_blocked` payload. |
| `test_execute_tool_exhausts_tool` | Module 2 | After the configured number of distinct failing calls, the next call returns `tool_exhausted` without dispatch. |
| `test_execute_tool_reraises_and_records_errors` | Module 2 | A raising tool still raises the same exception; the guard counts it. `HumanInteractionInterrupt` is re-raised and not counted. |
| `test_kill_switch_restores_legacy_behaviour` | Module 2 | With `ToolLoopGuardConfig(enabled=False)` duplicate failing calls are dispatched every time. |
| `test_concurrent_calls_do_not_share_guard` | Module 2 | Two concurrent `ask()` tasks on one client: a spiral in task A does not refuse the same tool in task B. |
| `test_subclass_methods_wrapped_once_budget_outermost` | Module 2 | A concrete subclass's `ask` carries both adapter markers and re-subclassing does not double-wrap. |
| `test_ask_spiral_halt_disables_tools_before_max_iterations` | Module 3 | Fake async chat keeps failing `search_docs` with `max_iterations=10`; `fcc.mode == NONE` (or `tools is None`) is set once the round is fully blocked/exhausted and the model synthesizes on the next round. |
| `test_ask_computer_use_bypasses_guard` | Module 3 | When `_computer_use_enabled(model)` is `True`, repeated computer-use calls are never refused. |
| `test_ask_stream_relaxes_any_to_auto_after_round_one` | Module 3 | Fake streaming chat starts with `ANY`; after round 1 the mode is `AUTO`. |
| `test_ask_stream_forced_synthesis_on_max_iterations` | Module 3 | Fake streaming chat requests tools for `max_iterations=3` rounds; tools are disabled and a 4th streamed synthesis turn yields real model text instead of `LLM_NO_FINAL_ANSWER`, with usage accumulated. |
| `test_ask_stream_spiral_halt_and_inband_loop_note` | Module 3 | Fake streaming chat triggers a spiral; `loop_note` is present in the `FunctionResponse` and tool calling is disabled for the synthesis turn. |

### Integration Tests
| Test | Description |
|---|---|
| `test_multiturn_ask_and_stream_concurrent_guard_isolation` | Two concurrent `ask()` / `ask_stream()` tasks sharing one `GoogleGenAIClient`: task A spirals on `search_docs`, task B calls it successfully — no cross-request state. |

### Validation Contract

tests:
- packages/ai-parrot/tests/clients/test_tool_loop_guard.py
- packages/ai-parrot/tests/clients/test_tool_loop_guard_wiring.py
- packages/ai-parrot/tests/clients/test_tool_loop_capability.py
- packages/ai-parrot-client-google/tests/unit/test_google_tool_loop_guard.py
- packages/ai-parrot-client-google/tests/unit/test_google_stream_tool_activity_guard.py
- packages/ai-parrot-client-google/tests/unit/test_gemini_multiround_usage.py
markers: none

### Test Data / Fixtures
```python
# Google tests reuse the _FakeAsyncChat pattern from
# packages/ai-parrot-client-google/tests/unit/test_google_stream_tool_activity_guard.py:26
@pytest.fixture
def strict_guard_config() -> ToolLoopGuardConfig:
    return ToolLoopGuardConfig(
        enabled=True,
        dedup_identical_failures=True,
        max_consecutive_tool_failures=3,
        force_synthesis_on_spiral=True,
        nudge_from_iteration=2,
    )
```

---

## 5. Acceptance Criteria

- [ ] 1. All tests in the Validation Contract pass.
- [ ] 2. `ruff check` exits `0` on every file listed in §6 Edit Sites.
- [ ] 3. On any provider, an exact duplicate of a failed or empty `(tool_name, args)` call is refused inside `AbstractClient._execute_tool()` without dispatch, while a repeated successful call executes normally.
- [ ] 4. After `max_consecutive_tool_failures` (default `5`) consecutive `error` / `empty` results on one tool, further calls to that tool in the same request are refused with `tool_exhausted`.
- [ ] 5. `GoogleGenAIClient` disables further tool calls when every call of a round is blocked or exhausted (`force_synthesis_on_spiral=True`), in `ask()` and `ask_stream()`; computer-use models bypass the guard.
- [ ] 6. `GoogleGenAIClient.ask_stream()` relaxes `ANY -> AUTO` after the first tool round and runs a streamed tool-free forced synthesis turn when `max_iterations` is reached with pending tool calls (eliminating the 4/4 `LLM_NO_FINAL_ANSWER` failure in `benchmarks/google_roundtrip_verify/results/latest.md`).
- [ ] 7. In-band `loop_note` and forced synthesis prompts omit pandas `data_variable` wording when `python_repl_pandas` is not active and keep it when it is.
- [ ] 8. `ToolLoopGuardConfig(enabled=False)` restores today's behaviour on every provider; concurrent calls on a shared client never share guard state.
- [ ] 9. **Live cross-provider evidence**, attached to the feature under `artifacts/logs/`: `python -m benchmarks.tool_surface_xclient --variants atomic --scenarios trap hard_trap --reps 3` run with `--client-guard off` and with `--client-guard on`. With the guard on, compared with off: (a) in `hard_trap`, mean tool calls per run fall on each of the four providers and no run reaches the harness call cap; (b) in `trap`, the pass count over all models is not lower by more than 2 of 24.
- [ ] 10. Documentation pages declared in §10 exist.
- [ ] 11. No public symbol, file, or dependency beyond §3 Interface Skeletons, §6 Edit Sites, and §7 External Dependencies (the §3 Necessity Ladder holds).

---

## 6. Codebase Contract

> **CRITICAL — Anti-Hallucination Anchor**
> Every path, signature, and line number below was verified against `origin/dev` (`8beeacba9d`).

### Verified Imports
```python
from google.genai import types  # verified: packages/ai-parrot-client-google/src/parrot/clients/google/client.py
from pydantic import BaseModel, ConfigDict, Field  # verified: packages/ai-parrot/pyproject.toml:54
from parrot.tools.abstract import ToolResult  # verified: packages/ai-parrot/src/parrot/tools/abstract.py:392
from parrot.clients.base import AbstractClient  # verified: packages/ai-parrot/src/parrot/clients/__init__.py
from parrot.clients.factory import LLMFactory  # verified: benchmarks/tool_surface_xclient/runner.py
from parrot.clients.google.client import GoogleGenAIClient  # verified: packages/ai-parrot-client-google/src/parrot/clients/google/__init__.py:1
from parrot.core.exceptions import HumanInteractionInterrupt  # verified: packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py (tool loop of ask())
from parrot.human.journal import HitlAuditUnavailable  # verified: packages/ai-parrot/src/parrot/clients/base.py:2009
```

### Existing Class Signatures
```python
# packages/ai-parrot/src/parrot/clients/base.py (origin/dev @ 8beeacba9d)
_BUDGETED_METHODS: tuple[str, ...] = ("ask", "ask_stream", "resume", "invoke")  # line 101
def request_scoped_tools(method: Callable) -> Callable: ...  # line 306
class AbstractClient(EventEmitterMixin, ABC):  # line 352
    supports_tool_loop: bool = True  # line 383
    def __init_subclass__(cls, **kwargs: Any) -> None: ...  # line 391 — setattr(cls, _name, budget_entry(_fn, method_name=_name)) at line 398
    def __init__(  # line 523
        self,
        preset: Optional[str] = None,
        tools: Optional[List[Union[str, AbstractTool]]] = None,
        use_tools: bool = False,
        debug: bool = True,
        tool_manager: Optional[ToolManager] = None,
        **kwargs,
    ): ...
    async def _execute_tool(  # line 1834
        self,
        tool_name: str,
        parameters: Dict[str, Any],
        tool_context: Optional[Dict[str, Any]] = None,
    ) -> Any: ...
    def _request_tools_contextvar(self) -> "ContextVar[Optional[Dict[str, Any]]]": ...  # line 1897
    def bind_request_tools(self, tools: Optional[Iterable[Any]]) -> "Token": ...  # line 1905
    def reset_request_tools(self, token: "Token") -> None: ...  # line 1910

# packages/ai-parrot/src/parrot/clients/budget_scope.py
def budget_entry(fn: Callable, *, method_name: str) -> Callable: ...  # line 474

# packages/ai-parrot-client-google/src/parrot/clients/google/client.py (origin/dev @ 8beeacba9d)
class GoogleGenAIClient(AbstractClient, GoogleGeneration, GoogleAnalysis):  # line 110
    def _computer_use_enabled(self, model: str) -> bool: ...  # line 510
    def _process_tool_result_for_api(self, result, tool_name: Optional[str] = None) -> dict: ...  # line 2195
    def _has_registered_tool(self, tool_name: str) -> bool: ...  # line 2381
    async def _execute_tool(self, tool_name, parameters, tool_context=None) -> Any: ...  # line 2521 — translates names, then `return await super()._execute_tool(...)` (line 2544)
    async def _handle_multiturn_function_calls(self, chat, initial_response, all_tool_calls, ..., max_iterations: int = 15, ...) -> Any: ...  # line 2546
    def _create_simple_summary(self, all_tool_calls: List[ToolCall]) -> str: ...  # line 4729
    async def ask_stream(self, prompt: str, ..., max_iterations: int = 15, **kwargs): ...  # line 4837
    async def _ask_stream_with_request_tools(self, ..., max_iterations: int = 15, **kwargs): ...  # line 4923
```

### Integration Points

| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| `ToolLoopGuardConfig` | `AbstractClient.__init__()` | keyword stored on `self._tool_loop_guard_config` | `packages/ai-parrot/src/parrot/clients/base.py:523-531` |
| `tool_loop_guard_entry` | `AbstractClient.__init_subclass__()` | wraps concrete `ask` / `ask_stream` before `budget_entry` | `base.py:391-398` |
| `ToolLoopGuard` | `AbstractClient._execute_tool()` | pre-dispatch gate + outcome recording | `base.py:1834-1895` |
| `ToolLoopGuard` | `GoogleGenAIClient._handle_multiturn_function_calls()` | round decisions, `loop_note`, spiral halt, forced synthesis | `packages/ai-parrot-client-google/src/parrot/clients/google/client.py:2546-3069` |
| `ToolLoopGuard` | `GoogleGenAIClient._ask_stream_with_request_tools()` | round decisions, `ANY->AUTO`, `loop_note`, spiral halt, streamed forced synthesis | `client.py:5157-5402` |
| `ToolLoopGuard` / `ToolLoopGuardConfig` | `parrot.clients.__init__` | re-export in `__all__` | `packages/ai-parrot/src/parrot/clients/__init__.py` |

### Does NOT Exist (Anti-Hallucination)
- ~~`parrot.clients.tool_loop_guard`~~, ~~`parrot.clients.google.tool_loop_guard`~~ — neither exists (verified: `grep -rn "ToolLoopGuard\|tool_loop_guard" packages/*/src` returns nothing).
- ~~`AbstractClient.tool_loop_guard_scope()`~~ — there is no context-manager form; binding is done by `tool_loop_guard_entry` through `bind_tool_loop_guard` / `reset_tool_loop_guard`.
- ~~`max_iterations` on `OpenAIBaseClient.ask()` / `AnthropicClient.ask()` / `BedrockConverseBase.ask()`~~ — only `GoogleGenAIClient` (and the Gemini v4 modules) take it; this spec adds none.
- ~~A tools-disabled final turn in `AnthropicClient`~~ — `BudgetExhausted` handling exists in `openai_base.py` and `amazon/bedrock.py` only.
- ~~`GoogleGenAIClient._stream_forced_synthesis()`~~ — does not exist; `ask_stream()` currently falls through to `_create_simple_summary()`.
- ~~`stop_tools` on `GoogleGenAIClient.ask_stream()`~~ — only `ask()` accepts it.

### Edit Sites (Blueprint Anchors)

Verified against: `8beeacba9d` (`origin/dev`)

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/clients/tool_loop_guard.py` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/clients/base.py` | MODIFY | `_BUDGETED_METHODS: tuple[str, ...] = ("ask", "ask_stream", "resume", "invoke")` | `base.py:101` | 1 |
| `packages/ai-parrot/src/parrot/clients/base.py` | MODIFY | `setattr(cls, _name, budget_entry(_fn, method_name=_name))` | `base.py:398` | 1 |
| `packages/ai-parrot/src/parrot/clients/base.py` | MODIFY | `tool_manager: Optional[ToolManager] = None,` | `base.py:529` | 1 |
| `packages/ai-parrot/src/parrot/clients/base.py` | MODIFY | `async def _execute_tool(` | `base.py:1834` | 1 |
| `packages/ai-parrot/src/parrot/clients/base.py` | MODIFY | `def _request_tools_contextvar(self) -> "ContextVar[Optional[Dict[str, Any]]]":` | `base.py:1897` | 1 |
| `packages/ai-parrot/src/parrot/clients/__init__.py` | MODIFY | `from .base import LLM_PRESETS, AbstractClient, StreamingRetryConfig  # noqa: E402` | `__init__.py:14` | 1 |
| `packages/ai-parrot-client-google/src/parrot/clients/google/client.py` | MODIFY | `async def _handle_multiturn_function_calls(` | `client.py:2546` | 1 |
| `packages/ai-parrot-client-google/src/parrot/clients/google/client.py` | MODIFY | `if iteration >= 2 and isinstance(response_content, dict):` | `client.py:2855` | 1 |
| `packages/ai-parrot-client-google/src/parrot/clients/google/client.py` | MODIFY | `if iteration >= max_iterations and self._get_function_calls_from_response(current_response):` | `client.py:3069` | 1 |
| `packages/ai-parrot-client-google/src/parrot/clients/google/client.py` | MODIFY | `while keep_looping and retry_count <= retry_config.max_retries and iteration < max_iterations:` | `client.py:5157` | 1 |
| `packages/ai-parrot-client-google/src/parrot/clients/google/client.py` | MODIFY | `all_tool_calls_history.extend(tool_call_objects)` | `client.py:5357` | 1 |
| `packages/ai-parrot-client-google/src/parrot/clients/google/client.py` | MODIFY | `if not final_text and all_tool_calls_history:` | `client.py:5402` | 1 |
| `benchmarks/tool_surface_xclient/__main__.py` | MODIFY | `parser.add_argument("--out", type=Path, default=RESULTS_DIR)` | `__main__.py:27` | 1 |
| `benchmarks/tool_surface_xclient/runner.py` | MODIFY | `client = LLMFactory.create(spec)` | `runner.py` | 1 |
| `packages/ai-parrot/tests/clients/test_tool_loop_guard.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/clients/test_tool_loop_guard_wiring.py` | CREATE | — | — | — |
| `packages/ai-parrot-client-google/tests/unit/test_google_tool_loop_guard.py` | CREATE | — | — | — |
| `wiki/clients/tool-loop-guards.md` | CREATE | — | — | — |
| `wiki/clients/abstract-client.md` | MODIFY | — | — | — |

---

## 7. Implementation Notes & Constraints

### Patterns to Follow
- **Per-request isolation**: the guard lives in a client-owned `ContextVar`, bound by the entry adapter exactly as `request_scoped_tools` binds the tools overlay; never store it on `self`. For async generators bind around each step, not across a `yield` — a `ContextVar` set inside a generator belongs to whichever task pulls the chunk.
- **Wrapping order** in `__init_subclass__`: `budget_entry(tool_loop_guard_entry(fn))`. The budget adapter may refuse a call before the implementation runs; the guard must not exist for a call that never starts.
- **`base.py` is the foundation** (`.agent/CONTEXT.md`: "Never modify `parrot/clients/base.py` without discussing first"). This spec is that discussion; M2 is the only module allowed to edit it, and only at the anchors in §6.
- Keep `loop_note` strictly in-band inside `FunctionResponse.response` (never as an extra text `Part`, which older Gemini Pro models echo verbatim).
- A refusal returned by `_execute_tool()` is a normal tool result: provider loops forward it to the model with no code change, which is what makes G2 provider-independent.
- Use `self.logger` (never `print`), Pydantic v2 (`ConfigDict(extra="forbid")`), strict type hints, Google-style docstrings, and `black` 120-column formatting.

### Known Risks / Gotchas
- **A low threshold cuts recoveries** (§1): the default is `5` on evidence; agents with strict search tools can lower it per client.
- **Empty is not always failure.** A search that legitimately returns nothing still counts toward the streak. `classify_tool_outcome` only treats the listed envelope shapes as empty, and a single non-empty result resets the counter; a toolkit whose normal answer is an empty list should return a non-empty envelope or raise the threshold.
- **False-positive duplicate blocking on polling tools**: only signatures previously recorded as `error` or `empty` are refused; successful results are never cached.
- **Batched parallel invalid calls in one round**: a model may emit several failing calls to one tool in a single turn (observed on `gemini-4-hydrogen`). Outcomes are recorded as each call completes, so the streak can reach the threshold inside one round; calls of that round already dispatched still run, later rounds are refused.
- **Refusals reach providers that cannot halt.** On OpenAI, Anthropic and Bedrock clients a model can keep calling an exhausted tool and keep receiving refusals (cheap: no dispatch, but still a round each). Their loops have no round limit today (§1, defect 2); that is the extension named in Non-Goals.
- **`ask_stream()` forced synthesis with `chat._config`**: `chat.send_message_stream(synthesis_prompt)` reads `chat._config`, which the loop mutates in place. Disable tools on it with `_disable_tool_calling_on_config(chat._config)` before the forced synthesis call, and guard against `chat._config` being `None` or missing `tool_config`.
- **Line numbers move fast in `client.py`**: the 0.2 anchors (verified at `3eb5c28c5a`) were already ~150 lines off at `8beeacba9d`. Match on the verbatim anchor lines, not the numbers.

### External Dependencies
| Package | Version | Reason |
|---|---|---|
| `pydantic` | `>=2.12.5,<3` | `ToolLoopGuardConfig` validation (`packages/ai-parrot/pyproject.toml:54`) |
| `google-genai` | `>=3.6.1` | `types.FunctionCallingConfigMode` & `GenerateContentConfig` (`packages/ai-parrot-client-google/pyproject.toml:39`) |

### Known Shortcuts
| Module | Shortcut | Limit | Upgrade when |
|---|---|---|---|
| M1 | Structural empty-dict detection checks a fixed set of common result keys (`hits`, `results`, `items`, `documents`, `rows`, `total`) | Covers standard search/list toolkits without inspecting tool schemas | A toolkit returns a bespoke empty envelope key that repeatedly evades empty detection |
| M2 | Only `ask` and `ask_stream` are guarded; `resume` and `invoke` are not | `invoke` runs no tool loop; a resumed HITL call starts a fresh streak | A resumed call is shown to re-enter a spiral |

---

## Worktree Strategy

- **Isolation**: ONE feature worktree per spec (`parrot sdd worktree ensure --slug google-tool-loop-guards --feature-id FEAT-1013`), branched from `origin/dev`; `sdd-coder` gives each task its own sub-worktree inside it. The slug keeps its 0.1 name although the scope now starts in core.
- **Module dependency graph**: `M2 -> M1`, `M3 -> M2`, `M4 -> M2`.
- **Shared files**: `packages/ai-parrot/src/parrot/clients/base.py` is modified only by M2; `google/client.py` only by M3 (no intra-spec file contention).
- **Exclusive resources**: none (pure Python; no extension rebuild, migration, or lockfile changes). AC 9 needs live provider keys and runs on the host, not in a worker sandbox.
- **Cross-feature dependencies**: `sdd/specs/google-thinking-budget-policy.spec.md` (FEAT-1012) also edits `google/client.py`; this revision no longer touches `GoogleGenAIClient.__init__`, which removes the overlap 0.2 had there.

---

## Consequences

<!-- decision-audit: input_digest=sha256:05c4e94f33dd8d563d519e7c17c6d7e9cbdb3116efb16d4fc202ddb4d6965c13 evaluation_digest=sha256:6c4b81618f26d0f9cfe81e95fca40c089aa8bce84014704413591f7b5e644f78 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- `SPEC_BLOCK_MISSING`; path: /home/jesuslara/proyectos/ai-parrot/sdd/specs/google-tool-loop-guards.spec.md; message: no fenced yaml block under '## Decisions'

Coverage:
- Subsystems: bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, skills, tools
- Unmapped tags: gemini, google, guards, tool-loop
- Targets resolved: 0/0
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
    "targets_resolved": 0,
    "targets_total": 0,
    "unmapped_tags": [
      "gemini",
      "google",
      "guards",
      "tool-loop"
    ]
  },
  "diagnostics": [
    {
      "code": "SPEC_BLOCK_MISSING",
      "decision_id": null,
      "message": "no fenced yaml block under '## Decisions'",
      "path": "/home/jesuslara/proyectos/ai-parrot/sdd/specs/google-tool-loop-guards.spec.md"
    }
  ],
  "evaluation_digest": "sha256:6c4b81618f26d0f9cfe81e95fca40c089aa8bce84014704413591f7b5e644f78",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:05c4e94f33dd8d563d519e7c17c6d7e9cbdb3116efb16d4fc202ddb4d6965c13",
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
    "structural_revision": "sha256:b11fe8e33d80455017c18de7c66615b790b28eae29c88d3cc6defc398db393fb",
    "taxonomy_digest": "27e82ce95be2f39f18b60533117a3fe30f38b4a95c87fb24c1911ecf4d2e4bda"
  },
  "status": "pass"
}
```

## 8. Open Questions

- [x] **Default of `max_consecutive_tool_failures`: `5` or `3`?** — *Resolved by Jesus Lara (2026-12-11)*: `5`. This supersedes the "keep `3`" resolution of revision 0.2, which predates the cross-provider run: `3` would have cut 10 of 64 real recoveries, `4` would have cut 2 and `5` none, while `5` still removes about 45% of the wasted searches in the unrecoverable case (§1). Strict search agents can still lower it per client via `ToolLoopGuardConfig(max_consecutive_tool_failures=...)`.
- [x] **Follow-up for the non-Google clients** (round limit + tools-disabled final turn in `OpenAIBaseClient`, `AnthropicClient`, `BedrockConverseBase`) — *Resolved by Jesus Lara (2026-12-11)*: an extension of this spec, written once M1 and M2 have landed; not a separate spec. FEAT-1015 now owns the BedrockConverseBase and OpenAIBaseClient round limits and final turns, leaving AnthropicClient halting and guard adoption to this extension.

---

## 9. Design Research Cross-Check

> Independent design opinion from the `codex` seat over the accepted exploration doc.
> Status: skipped (no prior accepted brainstorm/proposal; spec derived from two live verification harnesses: `benchmarks/google_roundtrip_verify/results/latest.md` and `benchmarks/tool_surface_xclient/results/latest.md`)

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

Summary: **0** confirmed · **0** rejected · **0** escalated.

---

## 10. Documentation

- **Policy**: `required`
- **Pages**:
  - `wiki/clients/tool-loop-guards.md` — create: architecture (core guard, per-request binding, the `_execute_tool` gate), configuration (`ToolLoopGuardConfig`), duplicate-failure blocking vs. polling preservation, what each provider gets (blocking everywhere; spiral halt and `ask_stream()` parity on `GoogleGenAIClient` only), and the benchmark evidence behind the default threshold.
  - `wiki/clients/abstract-client.md` — update: the `tool_loop_guard` constructor keyword and the second entry adapter.
- **API modules**:
  - `parrot.clients.tool_loop_guard`
  - `parrot.clients.base`
  - `parrot.clients.google.client`

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-11 | Jesus Lara | Initial draft grounded in 52-run live Gemini verification (`benchmarks/google_roundtrip_verify/results/latest.md`) |
| 0.2 | 2026-12-11 | Jesus Lara | Assigned FEAT-1013; resolved the open question (`max_consecutive_tool_failures` default stays `3`); status → approved |
| 0.3 | 2026-12-11 | Jesus Lara | Re-scoped after the 224-cell cross-provider run (`benchmarks/tool_surface_xclient/results/latest.md`): guard and its wiring move to core (`parrot.clients.tool_loop_guard`, `AbstractClient`), Google keeps spiral halt and `ask_stream()` parity, non-Google halting deferred; default threshold `3` → `5` and the question reopened; anchors re-verified at `8beeacba9d`; live validation criterion added; status → draft pending re-approval |
| 0.4 | 2026-12-11 | Jesus Lara | Resolved both open questions: default `max_consecutive_tool_failures` is `5`; the non-Google halting work will extend this spec after M1/M2 land; status → approved |
| 0.5 | 2026-12-11 | Codex | Cross-reference FEAT-1015 ownership of Converse/OpenAI round limits and final turns; retain Anthropic halting and guard adoption in the extension. |
