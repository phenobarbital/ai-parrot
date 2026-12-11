---
type: feature
base_branch: dev
projects:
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
    - wiki/clients/google-tool-loop-guards.md
  api_modules:
    - parrot.clients.google.tool_loop_guard
    - parrot.clients.google.client
---

# Feature Specification: GoogleGenAIClient Tool-Loop Spiral Guards & Streaming Parity

**Feature ID**: FEAT-1013
**Date**: 2026-12-11
**Author**: Jesus Lara
**Status**: approved
**Target version**: 0.26.0

---

## 1. Motivation & Business Requirements

### Problem Statement
Multi-step agent workflows on `GoogleGenAIClient` (such as a 3-step `entity_card -> search_docs -> read_doc` retrieval chain) degrade severely whenever an intermediate tool call fails or returns empty results. Live verification across 4 Gemini tiers (`gemini-3.1-pro-preview`, `gemini-3.8-flash`, `gemini-3.5-flash-lite`, `gemini-4-hydrogen`) on 2026-12-11 (`benchmarks/google_roundtrip_verify/results/latest.md`) confirmed four concrete defects in `packages/ai-parrot-client-google/src/parrot/clients/google/client.py`:

1. **No duplicate-failure blocking or retry-spiral circuit breaker**: when `search_docs` fails or returns `{"hits": [], "total": 0}`, `GoogleGenAIClient` forwards the raw error/empty payload back to the model with no tracking of repeated failures. Under strict filters (`hard_trap`), 0/4 models completed the task — every tier burned its entire `max_iterations=5` budget guessing filters (`policy -> Policy -> policies`; `gemini-4-hydrogen` emitted 9 tool calls / 8 failed `search_docs` calls).
2. **`ask_stream()` lacks forced synthesis on `max_iterations`**: unlike `ask()` (`_handle_multiturn_function_calls`, `client.py:2922-2960`), `ask_stream()` (`client.py:5013-5260`) exits the streaming `while` loop when `iteration >= max_iterations` without a tool-free synthesis turn and falls back to `_create_simple_summary()` (`client.py:5258-5260`), returning the opaque `LLM_NO_FINAL_ANSWER` sentinel on 4/4 models instead of explaining what was gathered and what blocked completion.
3. **`ask_stream()` never relaxes `FunctionCallingConfigMode.ANY -> AUTO`**: while `ask()` relaxes `ANY` to `AUTO` after the first tool round (`client.py:2655-2657`), `ask_stream()` leaves `ANY` pinned on `chat._config`, risking unnecessary follow-up tool calls when `tool_choice="required"` / `ANY` was set.
4. **Hardcoded pandas-specific `loop_note` and synthesis prompt**: the in-band `loop_note` (`client.py:2708-2719`) and forced synthesis prompt (`client.py:2939-2951`) instruct every agent about `data_variable` / DataFrames, are absent from `ask_stream()`, and do not scale urgency as remaining tool rounds shrink or when a tool enters a failure spiral.

### Goals
- Add a per-request `ToolLoopGuard` and Pydantic v2 `ToolLoopGuardConfig` in `parrot.clients.google.tool_loop_guard` that:
  - Short-circuits exact duplicate `(tool_name, canonical_args)` calls **only when an identical prior call in the same request failed or returned an empty result** (preserving legitimate polling tools like `plan_status` or `computer_screenshot` whose prior call succeeded).
  - Tracks consecutive `error` / `empty` outcomes per tool (resetting to `0` on any non-error, non-empty success) and flags the tool as exhausted once `consecutive_failures >= max_consecutive_tool_failures` (default `3`).
  - Halts further tool calling (setting `FunctionCallingConfigMode.NONE` / `tools = None`) when every call in a round is blocked or exhausted (`force_synthesis_on_spiral=True`), forcing a grounded final text answer on the next turn instead of burning remaining rounds.
  - Produces a concise, domain-neutral, budget-aware in-band `loop_note` (appending the `data_variable` sentence only when pandas tools are active or `extra_loop_hint` is supplied) and a shared forced-synthesis prompt.
- Wire `ToolLoopGuard` identically into both `_handle_multiturn_function_calls()` (`ask()`) and `_ask_stream_with_request_tools()` (`ask_stream()`) on `GoogleGenAIClient` (bypassed when `_computer_use_enabled(model)` is `True`).
- Bring `ask_stream()` to full loop parity with `ask()`: relax `FunctionCallingConfigMode.ANY -> AUTO` after the first tool round, inject in-band `loop_note`, apply spiral halt, and stream one tool-free forced synthesis turn when `max_iterations` is reached while the model is still requesting tools.
- Preserve 100% backwards compatibility: `tool_loop_guard: Optional[ToolLoopGuardConfig] = None` is optional on `GoogleGenAIClient.__init__` (defaults to enabled with conservative thresholds) and supports `ToolLoopGuardConfig(enabled=False)` as an explicit kill switch.

### Non-Goals (explicitly out of scope)
- Modifying `AbstractClient` (`packages/ai-parrot/src/parrot/clients/base.py`) or other provider clients (`GeminiClient` v4 Interactions API, OpenAI, Anthropic, Bedrock).
- Adding composite facade tools or modifying `ExecutionPlanToolkit` — those remain toolkit-authoring patterns complementary to client-level loop guards.
- Blocking or deduplicating successful identical tool calls (polling tools such as `plan_status` must remain unaffected).
- Deferred: `stop_tools` parameter forwarding on `ask_stream()` — no Goal or criterion requires `stop_tools` in streaming mode; revisit when `DataAgent.ask_stream()` requires `stop_tools={"to_json"}`.
- Deferred: cross-client shared `ToolLoopGuard` base in `parrot/clients/base.py` — only `GoogleGenAIClient` is in scope for this spec; extract to core only when OpenAI/Anthropic/Gemini4 adopt identical loop-guard semantics.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:d9c948ad7f065e8d3d0e8c2e100d173d8e2b04a5562b8095bee0116366331f9c evaluation_digest=sha256:640baa29e1922be0aee042444cee43a221295c7b5cdba9f5479f714798898fc6 rules_version=1 status=pass -->

## 2. Architectural Design

### Overview
A single pure-Python state-machine module (`parrot.clients.google.tool_loop_guard`) encapsulates all loop-guard classification, duplicate-failure caching, consecutive-failure circuit breaking, in-band `loop_note` formatting, and forced-synthesis prompt generation.

Both `GoogleGenAIClient._handle_multiturn_function_calls()` (`ask()`) and `GoogleGenAIClient._ask_stream_with_request_tools()` (`ask_stream()`) instantiate a fresh `ToolLoopGuard(self._tool_loop_guard_config)` per request (never stored as shared mutable state on `self`, guaranteeing zero cross-request leakage under concurrent coroutines).

During each tool-calling round (when `guard.enabled` is `True` and `not self._computer_use_enabled(model)`):
1. **Pre-dispatch duplicate-failure gate**: for each `fc` in `function_calls`, `guard.check_duplicate_failure(fc.name, args)` checks whether `(fc.name, canonical_args)` already returned an `error` or `empty` result earlier in this request. If so, `_execute_tool()` is **not** called; the call receives a synthetic blocked dict payload immediately.
2. **Parallel dispatch of non-blocked calls**: remaining calls run via `asyncio.gather(..., return_exceptions=True)` unchanged.
3. **Post-dispatch outcome recording**: each call is recorded via `guard.record_outcome(fc.name, args, result, was_duplicate=...)`, returning a `ToolGuardDecision`. Any non-error, non-empty result resets that tool's consecutive failure counter to `0`.
4. **Spiral circuit breaker**: if `guard.should_halt_tools(round_decisions)` returns `True` (every call in the round was blocked as a duplicate failure or pushed its tool to `consecutive_failures >= max_consecutive_tool_failures`), tool calling is disabled on the active config (`FunctionCallingConfigMode.NONE` if `fcc` exists, else `config.tools = None`) — reusing the exact disable mechanism already used for `stop_tools` (`client.py:2673-2681`). The model receives the tool responses + circuit-breaker `loop_note` and must answer in text on the next round.
5. **Domain-neutral, budget-aware `loop_note`**: injected in-band inside dict `FunctionResponse` payloads in both `ask()` and `ask_stream()`, escalating urgency when remaining tool rounds `<= 1` or when a tool hits its failure limit, and appending the legacy `data_variable` hint only when pandas execution tools (`python_repl_pandas`) are registered/active or `extra_loop_hint` is configured.
6. **`ask_stream()` parity**:
   - After round 1 executes tools, relax `chat._config.tool_config.function_calling_config.mode` from `ANY` to `AUTO`.
   - Track `last_round_had_function_calls`. When the streaming `while` loop exits because `iteration >= max_iterations` with `last_round_had_function_calls=True` and no assistant text emitted yet, disable tools on `chat._config` and stream one final synthesis turn via `chat.send_message_stream(synthesis_prompt)` (accumulating usage and yielding chunks) before falling back to `_create_simple_summary()`.

### Component Diagram
```
GoogleGenAIClient.ask() / ask_stream()
        │
        ├── instantiates per-request ToolLoopGuard(config)
        │
        ├── Pre-dispatch:  guard.check_duplicate_failure(name, args)
        │       ├── HIT  ──→ synthetic blocked payload (skip _execute_tool)
        │       └── MISS ──→ asyncio.gather(_execute_tool(...))
        │
        ├── Post-dispatch: guard.record_outcome(name, args, result) ──→ ToolGuardDecision
        │
        ├── Spiral check:  guard.should_halt_tools(decisions)
        │       └── True ──→ set FunctionCallingConfigMode.NONE / tools = None
        │
        ├── Response prep: guard.build_loop_note(iteration, max_iterations, decision)
        │       └── attached in-band to FunctionResponse.response["loop_note"]
        │
        └── Cap reached (ask & ask_stream):
                └── disable tools + guard.build_forced_synthesis_prompt(...)
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `GoogleGenAIClient.__init__` | extends | Accepts optional `tool_loop_guard: Optional[ToolLoopGuardConfig] = None`; stores `self._tool_loop_guard_config`. |
| `GoogleGenAIClient._handle_multiturn_function_calls` | extends | Instantiates per-request `ToolLoopGuard`; gates duplicates pre-dispatch, records outcomes, injects `loop_note`, disables tools on spiral halt, and uses shared forced-synthesis prompt. |
| `GoogleGenAIClient._ask_stream_with_request_tools` | extends | Full parity with `_handle_multiturn_function_calls`: relaxes `ANY -> AUTO`, applies `ToolLoopGuard`, and runs streamed forced synthesis on `max_iterations`. |
| `parrot.clients.google.__init__` | exports | Re-exports `ToolLoopGuard` and `ToolLoopGuardConfig` in `__all__`. |

### Data Models
```python
class ToolLoopGuardConfig(BaseModel):
    """Configuration for per-request GoogleGenAIClient tool-loop spiral guards."""

    model_config = ConfigDict(extra="forbid")

    enabled: bool = Field(default=True, description="Master toggle for tool-loop spiral guards.")
    dedup_identical_failures: bool = Field(
        default=True,
        description="Block re-execution of identical (tool_name, args) calls that already failed or returned empty.",
    )
    max_consecutive_tool_failures: int = Field(
        default=3,
        ge=1,
        le=20,
        description="Consecutive error/empty outcomes on one tool before marking it exhausted.",
    )
    force_synthesis_on_spiral: bool = Field(
        default=True,
        description="Disable further tool calls when every call in a round is blocked or exhausted.",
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
    """Per-call evaluation returned by ToolLoopGuard.record_outcome()."""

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
# parrot.clients.google.tool_loop_guard (re-exported from parrot.clients.google)
class ToolLoopGuardConfig(BaseModel): ...
class ToolGuardDecision: ...
class ToolLoopGuard:
    def __init__(self, config: Optional[ToolLoopGuardConfig] = None) -> None: ...
    @property
    def enabled(self) -> bool: ...
    def check_duplicate_failure(self, tool_name: str, args: Mapping[str, Any]) -> Optional[Dict[str, Any]]: ...
    def record_outcome(
        self,
        tool_name: str,
        args: Mapping[str, Any],
        result: Any,
        *,
        was_duplicate: bool = False,
    ) -> ToolGuardDecision: ...
    def should_halt_tools(self, round_decisions: Sequence[ToolGuardDecision]) -> bool: ...
    def build_loop_note(
        self,
        iteration: int,
        max_iterations: int,
        decision: Optional[ToolGuardDecision] = None,
        *,
        include_data_variable_hint: bool = False,
    ) -> Optional[str]: ...
    def build_forced_synthesis_prompt(
        self,
        *,
        reason: Literal["max_iterations", "spiral_guard"] = "max_iterations",
        include_data_variable_hint: bool = False,
    ) -> str: ...
```

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: `ToolLoopGuard` & `ToolLoopGuardConfig` | R7 | `pydantic.BaseModel` — `packages/ai-parrot/pyproject.toml:54`; `ToolResult` — verified: `packages/ai-parrot/src/parrot/tools/abstract.py:392`; stdlib `dataclasses`, `json`. Nothing covers per-request tool-call failure dedup or spiral circuit breaking: Does NOT Exist `parrot.clients.google.tool_loop_guard.ToolLoopGuard` (query: `rg -n "ToolLoopGuard\|tool_loop_guard\|duplicate.*tool" packages/`) | Goals 1, 4; ACs 1–4 | 1 new module (`ToolLoopGuardConfig`, `ToolGuardDecision`, `ToolLoopGuard`) | ~170 |
| M2: `GoogleGenAIClient` loop-guard wiring & `ask_stream` parity | R6 | `GoogleGenAIClient._handle_multiturn_function_calls` — verified: `packages/ai-parrot-client-google/src/parrot/clients/google/client.py:2399`; `GoogleGenAIClient._ask_stream_with_request_tools` — verified: `packages/ai-parrot-client-google/src/parrot/clients/google/client.py:4782`; `types.FunctionCallingConfigMode` — verified: `packages/ai-parrot-client-google/src/parrot/clients/google/client.py:2656`; `M1: ToolLoopGuard` | Goals 2, 3, 4; ACs 5–9 | Modify `__init__`, `_handle_multiturn_function_calls`, `_ask_stream_with_request_tools`, helper `_disable_tool_calling_on_config`, `_has_pandas_repl_tool`, and `__init__.py` exports | ~110 |

Totals: 2 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 1 · new 1 · deferred 2 · est. new LOC ~280

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1: `ToolLoopGuard` & `ToolLoopGuardConfig` | yes | Exact Pydantic schema, `ToolGuardDecision` fields, canonical JSON signature normalization, empty/error classifier rules, and exact method signatures fixed below | — |
| M2: `GoogleGenAIClient` loop-guard wiring & `ask_stream` parity | yes | Exact anchor lines in `client.py` and `__init__.py`, computer-use bypass rule, `ANY -> AUTO` relaxation, spiral-halt disable path, and `ask_stream` forced synthesis flow fixed below | — |

### Module 1: `ToolLoopGuard` & `ToolLoopGuardConfig`
- **Path**: `packages/ai-parrot-client-google/src/parrot/clients/google/tool_loop_guard.py`
- **Responsibility**: Pure, synchronous, per-request tool-loop guard state machine: classifies `error`/`empty` tool outputs, caches failing/empty `(tool_name, canonical_args)` signatures to block duplicate retries, tracks consecutive failures per tool, decides when to halt tool calling on a spiral, and formats budget-aware `loop_note` and forced-synthesis prompts.
- **Depends on**: `pydantic` (`BaseModel`, `ConfigDict`, `Field`), `parrot.tools.abstract.ToolResult`, Python stdlib (`dataclasses`, `json`).
- **Interface Skeleton** *(signatures + docstrings only — bodies belong to task blueprints, FEAT-545)*:
  ```python
  # packages/ai-parrot-client-google/src/parrot/clients/google/tool_loop_guard.py  (new)
  from __future__ import annotations

  from dataclasses import dataclass
  from typing import Any, Dict, Literal, Mapping, Optional, Sequence, Tuple

  from pydantic import BaseModel, ConfigDict, Field

  from parrot.tools.abstract import ToolResult  # verified: packages/ai-parrot/src/parrot/tools/abstract.py:392


  class ToolLoopGuardConfig(BaseModel):
      """Validated configuration for per-request GoogleGenAIClient tool-loop guards.

      Rejects unknown fields (``extra="forbid"``) and enforces positive bounds on
      ``max_consecutive_tool_failures`` (1..20) and ``nudge_from_iteration`` (1..50).
      """

      model_config = ConfigDict(extra="forbid")

      enabled: bool = Field(default=True)
      dedup_identical_failures: bool = Field(default=True)
      max_consecutive_tool_failures: int = Field(default=3, ge=1, le=20)
      force_synthesis_on_spiral: bool = Field(default=True)
      nudge_from_iteration: int = Field(default=2, ge=1, le=50)
      extra_loop_hint: Optional[str] = Field(default=None)


  @dataclass(frozen=True)
  class ToolGuardDecision:
      """Immutable per-tool-call guard verdict produced after each tool execution."""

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
      """Per-request stateful tool-loop spiral guard for GoogleGenAIClient.

      Must be instantiated fresh per ``ask()`` / ``ask_stream()`` call so concurrent
      requests sharing one client never cross-contaminate state.
      """

      def __init__(self, config: Optional[ToolLoopGuardConfig] = None) -> None:
          """Initialize guard state from ``config`` (defaults to ``ToolLoopGuardConfig()``)."""

      @property
      def enabled(self) -> bool:
          """Return ``True`` when the guard is active."""

      @property
      def config(self) -> ToolLoopGuardConfig:
          """Return the active ``ToolLoopGuardConfig``."""

      def check_duplicate_failure(
          self,
          tool_name: str,
          args: Mapping[str, Any],
      ) -> Optional[Dict[str, Any]]:
          """Return a synthetic blocked response dict if an identical call already failed or returned empty.

          Returns ``None`` when the guard or ``dedup_identical_failures`` is disabled,
          or when no prior failing/empty call matches ``(tool_name, args)``. Never blocks
          repeats of previously successful non-empty calls (e.g. polling tools).
          """

      def record_outcome(
          self,
          tool_name: str,
          args: Mapping[str, Any],
          result: Any,
          *,
          was_duplicate: bool = False,
      ) -> ToolGuardDecision:
          """Update consecutive failure state and duplicate cache for one tool call.

          Resets ``tool_name``'s consecutive failure counter to ``0`` on any non-error,
          non-empty result. Increments the counter and records the signature on ``error``,
          ``empty``, or ``was_duplicate=True``. Marks ``exhausted=True`` when
          ``consecutive_failures >= config.max_consecutive_tool_failures``.
          """

      def should_halt_tools(self, round_decisions: Sequence[ToolGuardDecision]) -> bool:
          """Return ``True`` when further tool calling should be disabled for synthesis.

          Holds when ``config.enabled`` and ``config.force_synthesis_on_spiral`` are ``True``,
          ``round_decisions`` is non-empty, and every decision in the round is either
          ``duplicate_blocked`` or ``exhausted``.
          """

      def build_loop_note(
          self,
          iteration: int,
          max_iterations: int,
          decision: Optional[ToolGuardDecision] = None,
          *,
          include_data_variable_hint: bool = False,
      ) -> Optional[str]:
          """Build an in-band ``loop_note`` string for a dict ``FunctionResponse`` payload.

          Returns ``None`` when no nudge applies (e.g. ``iteration < nudge_from_iteration``
          and no failure/exhaustion decision). Escalates wording when ``decision.exhausted``
          or ``decision.duplicate_blocked`` or when ``max_iterations - iteration <= 1``.
          Appends the ``data_variable`` sentence only when ``include_data_variable_hint=True``,
          and appends ``config.extra_loop_hint`` when configured.
          """

      def build_forced_synthesis_prompt(
          self,
          *,
          reason: Literal["max_iterations", "spiral_guard"] = "max_iterations",
          include_data_variable_hint: bool = False,
      ) -> str:
          """Return a tool-free final synthesis prompt shared by ``ask()`` and ``ask_stream()``.

          Omits pandas ``data_variable`` instructions unless ``include_data_variable_hint=True``.
          """
  ```

### Module 2: `GoogleGenAIClient` Tool-Loop Guard Wiring & Streaming Parity
- **Path**: `packages/ai-parrot-client-google/src/parrot/clients/google/client.py` (and exports in `packages/ai-parrot-client-google/src/parrot/clients/google/__init__.py`)
- **Responsibility**: Wire `ToolLoopGuard` into `GoogleGenAIClient.__init__`, `_handle_multiturn_function_calls()` (`ask()`), and `_ask_stream_with_request_tools()` (`ask_stream()`); relax `ANY -> AUTO` after turn 1 in `ask_stream()`; and stream a tool-free forced synthesis turn in `ask_stream()` when `max_iterations` is exhausted while tool calls remain pending.
- **Depends on**: Module 1 (`parrot.clients.google.tool_loop_guard`).
- **Interface Skeleton** *(signatures + docstrings only — bodies belong to task blueprints, FEAT-545)*:
  ```python
  # packages/ai-parrot-client-google/src/parrot/clients/google/client.py
  # (modifies __init__:193, _handle_multiturn_function_calls:2399, _ask_stream_with_request_tools:4782)

  class GoogleGenAIClient(AbstractClient, GoogleGeneration, GoogleAnalysis):  # verified: packages/ai-parrot-client-google/src/parrot/clients/google/client.py:110
      def __init__(
          self,
          vertexai: bool = False,
          model_garden: bool = False,
          reformat_model: Optional[Union[str, GoogleModel]] = None,
          combined_call_prefixes: Optional[tuple[str, ...]] = None,
          prompt_schema_prefixes: Optional[tuple[str, ...]] = None,
          generation_budget: Optional[GenerationBudget] = None,
          thinking_level: Optional[Union[str, Any]] = None,
          tool_loop_guard: Optional[ToolLoopGuardConfig] = None,  # NEW
          **kwargs,
      ):
          """Initialize GoogleGenAIClient with optional ``tool_loop_guard`` configuration.

          Stores ``self._tool_loop_guard_config = tool_loop_guard or ToolLoopGuardConfig()``.
          Validates ``tool_loop_guard`` type (raises ``TypeError`` if neither ``None`` nor
          ``ToolLoopGuardConfig``).
          """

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

---

## 4. Test Specification

### Unit Tests
| Test | Module | Description |
|---|---|---|
| `test_config_validation_bounds_and_extra_forbid` | Module 1 | Validates `ToolLoopGuardConfig` defaults, `extra="forbid"`, and bounds on `max_consecutive_tool_failures` / `nudge_from_iteration`. |
| `test_canonical_signature_key_order_invariant` | Module 1 | Confirms `canonical_call_signature` normalizes nested key order and non-JSON primitives deterministically. |
| `test_classify_outcome_errors_empties_and_ok` | Module 1 | Covers `Exception`, `ToolResult(status="error")`, dict `{"error": True}`, `None`, `""`, `[]`, `{}`, `{"hits": [], "total": 0}`, and non-empty payloads. |
| `test_duplicate_failure_blocked_but_successful_poll_allowed` | Module 1 | Confirms repeated failing/empty `(tool, args)` is blocked while repeated successful polling calls (e.g. `plan_status`) return `None` (allowed). |
| `test_consecutive_failure_counter_resets_on_success` | Module 1 | Confirms 2 failures + 1 success resets consecutive failures to 0; 3 consecutive failures sets `exhausted=True`. |
| `test_should_halt_tools_all_exhausted_or_blocked` | Module 1 | Confirms `should_halt_tools` returns `True` only when every call in the round is `duplicate_blocked` or `exhausted` and `force_synthesis_on_spiral=True`. |
| `test_build_loop_note_escalation_and_pandas_hint_gating` | Module 1 | Confirms domain-neutral wording omits `data_variable` by default, includes it when `include_data_variable_hint=True`, escalates on last turn, and emits circuit-breaker text when exhausted. |
| `test_ask_blocks_duplicate_failing_tool_without_reexecuting` | Module 2 | Fake async chat invokes the same failing tool twice; asserts `_execute_tool` is called once and the second round receives the synthetic `duplicate_call` payload. |
| `test_ask_spiral_halt_disables_tools_before_max_iterations` | Module 2 | Fake async chat repeats failing `search_docs` 3 times with `max_iterations=8`; asserts `fcc.mode == NONE` (or `tools is None`) fires on round 3 and model synthesizes on round 4 without burning rounds 5–8. |
| `test_ask_kill_switch_disables_guard` | Module 2 | With `ToolLoopGuardConfig(enabled=False)`, duplicate failing calls are re-executed and spiral halt does not trigger. |
| `test_ask_computer_use_bypasses_guard` | Module 2 | When `_computer_use_enabled(model)` is `True`, guard does not block repeated computer-use calls. |
| `test_ask_stream_relaxes_any_to_auto_after_round_one` | Module 2 | Fake streaming chat starts with `ANY`; after round 1 tool execution, `chat._config.tool_config.function_calling_config.mode` becomes `AUTO`. |
| `test_ask_stream_forced_synthesis_on_max_iterations` | Module 2 | Fake streaming chat requests tools for `max_iterations=3` rounds; asserts tools are disabled and a 4th streamed synthesis turn runs, yielding real model text instead of `LLM_NO_FINAL_ANSWER` and accumulating usage. |
| `test_ask_stream_spiral_halt_and_inband_loop_note` | Module 2 | Fake streaming chat triggers 3 consecutive empty searches; asserts `loop_note` is injected in `FunctionResponse` and tool calling is disabled for the synthesis turn. |

### Integration Tests
| Test | Description |
|---|---|
| `test_multiturn_ask_and_stream_concurrent_guard_isolation` | Runs two concurrent `ask()` / `ask_stream()` tasks sharing one `GoogleGenAIClient` instance where task A triggers a spiral on `search_docs` and task B calls `search_docs` successfully — verifies zero cross-request state leakage. |

### Validation Contract

tests:
- packages/ai-parrot-client-google/tests/unit/test_google_tool_loop_guard.py
- packages/ai-parrot-client-google/tests/unit/test_google_stream_tool_activity_guard.py
- packages/ai-parrot-client-google/tests/unit/test_gemini_multiround_usage.py
markers: none

### Test Data / Fixtures
```python
# Reuse the _FakeAsyncChat pattern from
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

- [ ] All unit tests in the Validation Contract pass (`pytest packages/ai-parrot-client-google/tests/unit/test_google_tool_loop_guard.py packages/ai-parrot-client-google/tests/unit/test_google_stream_tool_activity_guard.py packages/ai-parrot-client-google/tests/unit/test_gemini_multiround_usage.py -v`).
- [ ] `ruff check packages/ai-parrot-client-google/src/parrot/clients/google/tool_loop_guard.py packages/ai-parrot-client-google/src/parrot/clients/google/client.py packages/ai-parrot-client-google/src/parrot/clients/google/__init__.py packages/ai-parrot-client-google/tests/unit/test_google_tool_loop_guard.py` exits `0`.
- [ ] Exact duplicate failing/empty `(tool_name, args)` calls are blocked before `_execute_tool()` in both `ask()` and `ask_stream()`, while repeated successful calls (e.g., polling tools) continue executing normally.
- [ ] After `max_consecutive_tool_failures` (default `3`) consecutive `error`/`empty` results on one tool, the guard flags the tool exhausted and disables further tool calls when all calls in the round are blocked/exhausted (`force_synthesis_on_spiral=True`).
- [ ] `ask_stream()` relaxes `FunctionCallingConfigMode.ANY -> AUTO` after the first tool round and runs a streamed tool-free forced synthesis turn when `max_iterations` is reached with pending tool calls (eliminating the 4/4 `LLM_NO_FINAL_ANSWER` failure observed in `benchmarks/google_roundtrip_verify/results/latest.md`).
- [ ] In-band `loop_note` and forced synthesis prompts omit pandas `data_variable` wording when `python_repl_pandas` is not active and preserve it when `python_repl_pandas` is active.
- [ ] `ToolLoopGuardConfig(enabled=False)` cleanly disables all spiral/dedup blocking; computer-use models bypass the guard.
- [ ] Concurrent `ask()` / `ask_stream()` calls on a shared `GoogleGenAIClient` never share guard state.
- [ ] Documentation page declared in §10 exists under `wiki/clients/google-tool-loop-guards.md`.
- [ ] No public symbol, file, or dependency beyond §3 Interface Skeletons, §6 Edit Sites, and §7 External Dependencies (the §3 Necessity Ladder holds).

---

## 6. Codebase Contract

> **CRITICAL — Anti-Hallucination Anchor**
> Every path, signature, and line number below was verified against `origin/dev` (`3eb5c28c5a`).

### Verified Imports
```python
from google.genai import types  # verified: packages/ai-parrot-client-google/src/parrot/clients/google/client.py:36
from google.genai.types import GenerateContentConfig, Part  # verified: packages/ai-parrot-client-google/src/parrot/clients/google/client.py:27-34
from pydantic import BaseModel, ConfigDict, Field  # verified: packages/ai-parrot/pyproject.toml:54
from parrot.tools.abstract import ToolResult  # verified: packages/ai-parrot/src/parrot/tools/abstract.py:392
from parrot.clients.google.client import GoogleGenAIClient  # verified: packages/ai-parrot-client-google/src/parrot/clients/google/__init__.py:1
from parrot.models.responses import AIMessage  # verified: packages/ai-parrot-client-google/tests/unit/test_google_stream_tool_activity_guard.py:11
```

### Existing Class Signatures
```python
# packages/ai-parrot-client-google/src/parrot/clients/google/client.py (origin/dev @ 3eb5c28c5a)
class GoogleGenAIClient(AbstractClient, GoogleGeneration, GoogleAnalysis):  # line 110
    def __init__(  # line 193
        self,
        vertexai: bool = False,
        model_garden: bool = False,
        reformat_model: Optional[Union[str, GoogleModel]] = None,
        combined_call_prefixes: Optional[tuple[str, ...]] = None,
        prompt_schema_prefixes: Optional[tuple[str, ...]] = None,
        generation_budget: Optional[GenerationBudget] = None,
        thinking_level: Optional[Union[str, Any]] = None,
        **kwargs,
    ): ...
    def _process_tool_result_for_api(self, result, tool_name: Optional[str] = None) -> dict: ...  # line 2048
    def _has_registered_tool(self, tool_name: str) -> bool: ...  # line 2234
    async def _execute_tool(  # line 2374
        self,
        tool_name: str,
        parameters: Dict[str, Any],
        tool_context: Optional[Dict[str, Any]] = None,
    ) -> Any: ...
    async def _handle_multiturn_function_calls(  # line 2399
        self,
        chat,
        initial_response,
        all_tool_calls: List[ToolCall],
        original_prompt: Optional[str] = None,
        model: str = None,
        max_iterations: int = 15,
        config: GenerateContentConfig = None,
        max_retries: int = 3,
        lazy_loading: bool = False,
        active_tool_names: Optional[set] = None,
        session_id: Optional[str] = None,
        messages: Optional[List[Dict[str, Any]]] = None,
        stop_tools: Optional[set] = None,
        round_tc: Optional[Any] = None,
        initial_round_usage: Optional[CompletionUsage] = None,
        initial_round_raw_usage: Optional[dict] = None,
        initial_round_duration_ms: float = 0.0,
        usage_state: Optional[Dict[str, Any]] = None,
        generation_budget: Optional[GenerationBudget] = None,
        history: Optional[Sequence[Any]] = None,
    ) -> Any: ...
    def _create_simple_summary(self, all_tool_calls: List[ToolCall]) -> str: ...  # line 4590
    async def ask_stream(self, prompt: str, ..., max_iterations: int = 15, **kwargs) -> AsyncIterator[Union[str, AIMessage]]: ...  # line 4698
    async def _ask_stream_with_request_tools(self, ..., max_iterations: int = 15, **kwargs) -> AsyncIterator[Union[str, AIMessage]]: ...  # line 4782
```

### Integration Points

| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| `ToolLoopGuardConfig` | `GoogleGenAIClient.__init__()` | optional kwarg stored on `self._tool_loop_guard_config` | `packages/ai-parrot-client-google/src/parrot/clients/google/client.py:193-256` |
| `ToolLoopGuard` | `GoogleGenAIClient._handle_multiturn_function_calls()` | per-request instance guarding tool dispatch, `loop_note`, spiral halt, and forced synthesis | `packages/ai-parrot-client-google/src/parrot/clients/google/client.py:2399-2960` |
| `ToolLoopGuard` | `GoogleGenAIClient._ask_stream_with_request_tools()` | per-request instance guarding streaming tool dispatch, `ANY->AUTO`, `loop_note`, spiral halt, and streamed forced synthesis | `packages/ai-parrot-client-google/src/parrot/clients/google/client.py:5013-5260` |
| `ToolLoopGuard` / `ToolLoopGuardConfig` | `parrot.clients.google.__init__` | re-export in `__all__` | `packages/ai-parrot-client-google/src/parrot/clients/google/__init__.py:1-29` |

### Does NOT Exist (Anti-Hallucination)
- ~~`parrot.clients.google.tool_loop_guard`~~ — does not exist yet (verified via `rg -n "tool_loop_guard|ToolLoopGuard" packages/`).
- ~~`parrot.clients.base.ToolLoopGuard`~~ — does not exist; `AbstractClient` has no tool-loop guard base class.
- ~~`GoogleGenAIClient._stream_forced_synthesis()`~~ — does not exist; `ask_stream()` currently falls through directly to `_create_simple_summary()`.
- ~~`GoogleGenAIClient.stop_tools` on `ask_stream()`~~ — `ask_stream()` does not accept `stop_tools` (only `ask()` does at line `3725`).

### Edit Sites (Blueprint Anchors)

Verified against: `3eb5c28c5a` (`origin/dev`)

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot-client-google/src/parrot/clients/google/tool_loop_guard.py` | CREATE | — | — | — |
| `packages/ai-parrot-client-google/src/parrot/clients/google/client.py` | MODIFY | `self._echo_threshold: float = 0.85` | `client.py:256` | 1 |
| `packages/ai-parrot-client-google/src/parrot/clients/google/client.py` | MODIFY | `async def _handle_multiturn_function_calls(` | `client.py:2399` | 1 |
| `packages/ai-parrot-client-google/src/parrot/clients/google/client.py` | MODIFY | `if iteration >= 2 and isinstance(response_content, dict):` | `client.py:2708` | 1 |
| `packages/ai-parrot-client-google/src/parrot/clients/google/client.py` | MODIFY | `if iteration >= max_iterations and self._get_function_calls_from_response(current_response):` | `client.py:2922` | 1 |
| `packages/ai-parrot-client-google/src/parrot/clients/google/client.py` | MODIFY | `while keep_looping and retry_count <= retry_config.max_retries and iteration < max_iterations:` | `client.py:5013` | 1 |
| `packages/ai-parrot-client-google/src/parrot/clients/google/client.py` | MODIFY | `all_tool_calls_history.extend(tool_call_objects)` | `client.py:5213` | 1 |
| `packages/ai-parrot-client-google/src/parrot/clients/google/client.py` | MODIFY | `if not final_text and all_tool_calls_history:` | `client.py:5258` | 1 |
| `packages/ai-parrot-client-google/src/parrot/clients/google/__init__.py` | MODIFY | `from .client import GoogleGenAIClient` | `__init__.py:1` | 1 |
| `packages/ai-parrot-client-google/src/parrot/clients/google/__init__.py` | MODIFY | `"GoogleGenAIClient",` | `__init__.py:12` | 1 |
| `packages/ai-parrot-client-google/tests/unit/test_google_tool_loop_guard.py` | CREATE | — | — | — |
| `wiki/clients/google-tool-loop-guards.md` | CREATE | — | — | — |

---

## 7. Implementation Notes & Constraints

### Patterns to Follow
- Follow the per-request isolation convention established by FEAT-181 (`client.py:671-675`) and FEAT-931 (`bind_request_tools`): `ToolLoopGuard` MUST be instantiated as a local variable inside `_handle_multiturn_function_calls()` and `_ask_stream_with_request_tools()`, never stored as mutable per-call state on `self`.
- Keep `loop_note` strictly in-band inside `FunctionResponse.response` (never as an extra text `Part`, which older Gemini Pro models echo verbatim — see `_create_tool_summary_part`, `client.py:2211-2232`).
- Preserve `HumanInteractionInterrupt`, `CredentialRequired`, and `HitlAuditUnavailable` propagation unchanged: blocked duplicate calls never suppress or alter those exception paths.
- Use `self.logger` (never `print`), Pydantic v2 (`ConfigDict(extra="forbid")`), strict type hints, Google-style docstrings, and `black` 120-column formatting.

### Known Risks / Gotchas
- **False-positive duplicate blocking on polling tools**: blocking all identical calls would break `ExecutionPlanToolkit.plan_status(run_id)` or status-polling tools. Mitigation: `check_duplicate_failure()` ONLY blocks signatures previously recorded with `is_error=True` or `is_empty=True`; successful non-empty results are never added to the failure cache and reset the tool's consecutive failure counter.
- **Batched parallel invalid calls in one round**: as observed on `gemini-4-hydrogen` (`benchmarks/google_roundtrip_verify/results/latest.md:253-263`), a model may emit 4 failing calls to the same tool in a single turn. Mitigation: `record_outcome()` iterates through every call in the round in order so 4 consecutive failures in one round immediately trip `max_consecutive_tool_failures=3` and `should_halt_tools()` halts further tool calls on the very next turn.
- **`ask_stream()` forced synthesis with `chat._config`**: in `google-genai`, `chat.send_message_stream(synthesis_prompt)` reads `chat._config` (which is mutated in place for `max_output_tokens` and `tools` at `client.py:5018, 5184`). Disable tools on `chat._config` using `_disable_tool_calling_on_config(chat._config)` before the forced synthesis call, and guard against `chat._config` being `None` or missing `tool_config`.
- **Conflict with in-flight `client.py` work**: `google-thinking-budget-policy.spec.md` (FEAT-1012) also edits `GoogleGenAIClient.__init__` in `client.py`; keep the `__init__` kwarg addition cleanly isolated at the end of the explicit parameter list.

### External Dependencies
| Package | Version | Reason |
|---|---|---|
| `pydantic` | `>=2.12.5,<3` | `ToolLoopGuardConfig` validation (`packages/ai-parrot/pyproject.toml:54`) |
| `google-genai` | `>=3.6.1` | `types.FunctionCallingConfigMode` & `GenerateContentConfig` (`packages/ai-parrot-client-google/pyproject.toml:39`) |

### Known Shortcuts
| Module | Shortcut | Limit | Upgrade when |
|---|---|---|---|
| M1 | Structural empty-dict detection checks a fixed set of common result keys (`hits`, `results`, `items`, `documents`, `rows`, `total`) | Covers standard search/list toolkits without inspecting tool schemas | A toolkit returns a bespoke empty envelope key that repeatedly evades empty detection |

---

## Worktree Strategy

- **Isolation**: ONE feature worktree per spec (`parrot sdd worktree ensure --slug google-tool-loop-guards --feature-id FEAT-1013`), branched from `origin/dev`; `sdd-coder` gives each task its own sub-worktree inside it.
- **Module dependency graph**: `M2 -> M1` because `client.py` and `__init__.py` import `ToolLoopGuard` and `ToolLoopGuardConfig` from `parrot.clients.google.tool_loop_guard`.
- **Shared files**: `packages/ai-parrot-client-google/src/parrot/clients/google/client.py` is modified only by M2 (no intra-spec file contention).
- **Exclusive resources**: none (pure Python package; no extension rebuild, migration, or lockfile changes).
- **Cross-feature dependencies**: none blocking; note `sdd/specs/google-thinking-budget-policy.spec.md` (FEAT-1012) also touches `GoogleGenAIClient.__init__` in `client.py` — merge/rebase cleanly if both are active concurrently.

---

## Consequences

<!-- decision-audit: input_digest=sha256:d9c948ad7f065e8d3d0e8c2e100d173d8e2b04a5562b8095bee0116366331f9c evaluation_digest=sha256:640baa29e1922be0aee042444cee43a221295c7b5cdba9f5479f714798898fc6 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- `SPEC_BLOCK_MISSING`; path: /home/jesuslara/proyectos/ai-parrot/sdd/specs/google-tool-loop-guards.spec.md; message: no fenced yaml block under '## Decisions'

Coverage:
- Subsystems: clients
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
      "clients"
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
  "evaluation_digest": "sha256:640baa29e1922be0aee042444cee43a221295c7b5cdba9f5479f714798898fc6",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:d9c948ad7f065e8d3d0e8c2e100d173d8e2b04a5562b8095bee0116366331f9c",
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

- [x] Confirm whether `max_consecutive_tool_failures` default should stay `3` (allows 2 retries after an initial mistake before halting) or tighten to `2` for strict search agents — *Resolved by Jesus Lara (2026-12-11)*: keep `3`; strict search agents tighten it to `2` per client via `ToolLoopGuardConfig(max_consecutive_tool_failures=2)`.

---

## 9. Design Research Cross-Check

> Independent design opinion from the `codex` seat over the accepted exploration doc.
> Status: skipped (no prior accepted brainstorm/proposal; spec directly derived from live 52-run verification harness `benchmarks/google_roundtrip_verify/results/latest.md`)

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

Summary: **0** confirmed · **0** rejected · **0** escalated.

---

## 10. Documentation

- **Policy**: `required`
- **Pages**:
  - `wiki/clients/google-tool-loop-guards.md` — create: architecture, configuration (`ToolLoopGuardConfig`), duplicate-failure blocking vs. polling preservation, spiral halt semantics, and `ask_stream()` parity behavior.
- **API modules**:
  - `parrot.clients.google.tool_loop_guard`
  - `parrot.clients.google.client`

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-11 | Jesus Lara | Initial draft grounded in 52-run live Gemini verification (`benchmarks/google_roundtrip_verify/results/latest.md`) |
| 0.2 | 2026-12-11 | Jesus Lara | Assigned FEAT-1013; resolved the open question (`max_consecutive_tool_failures` default stays `3`); status → approved |
