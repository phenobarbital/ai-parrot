---
type: feature
base_branch: dev
projects:
  - ai-parrot-client-google
  - ai-parrot
tags:
  - clients
  - google
  - gemini
  - thinking-budget
  - latency
docs:
  policy: required
  pages:
    - wiki/clients/google-thinking-policy.md
  api_modules:
    - parrot.clients.google.client
---

# Feature Specification: GoogleGenAIClient Bounded Thinking Budget Policy

**Feature ID**: FEAT-1012
**Date**: 2026-12-11
**Author**: Jesus Lara
**Status**: draft
**Target version**: 0.25.0

---

## 1. Motivation & Business Requirements

### Problem Statement
An external review warned that Gemini 3.5 Flash can spend multiple seconds reasoning on every turn without a bounded thinking budget. Code inspection of `GoogleGenAIClient` (`packages/ai-parrot-client-google/src/parrot/clients/google/client.py`) and live TTFT benchmarking on 2026-12-11 (`google-genai==3.6.1`, Developer API) confirmed that while default `ask()` / `ask_stream()` on `gemini-3.5-flash` (auto-routed to `gemini-3.6-flash`) already sends `thinking_budget=0`, five real code paths leave Gemini 2.5/3.x Flash turns with unbounded reasoning:

1. **`use_thinking=True` and `computer_use=True` are unbounded**: `_build_thinking_config()` (`client.py:334-359`) returns `ThinkingConfig(include_thoughts=True)` with no `thinking_budget` cap when `thinking_level` is unset (~4.14s TTFT, 412–745 thought tokens per round on `gemini-3.6-flash`).
2. **No `thinking_budget` parameter exists**: `GoogleGenAIClient` exposes `use_thinking` and `thinking_level`, but neither `__init__` nor `ask` / `ask_stream` / `invoke` accepts an explicit `thinking_budget: Optional[int]` for Gemini 2.5/3.x models.
3. **`gemini-3.5-flash-lite` falls back to `None` (unbounded) everywhere**: because it rejects `thinking_budget=0` with HTTP `400 INVALID_ARGUMENT`, `_thinking_off()` (`client.py:499-500`) and `_invoke_thinking_config()` (`client.py:537-538`) return `None`. Live probing on 2026-12-11 verified that `ThinkingConfig(thinking_level=ThinkingLevel.MINIMAL)` returns `200 OK` with `0.40s` TTFT and `0` thought tokens.
4. **`invoke(structured=False)` on Flash models is unbounded**: `_invoke_thinking_config()` (`client.py:539-542`) only disables thinking when `structured=True` or `"flash-lite"` is in the model id, leaving unstructured `invoke()` and phase-1 two-call tool loops on `gemini-3.5-flash` / `gemini-3.6-flash` on the unbounded provider default (~4.51s TTFT, 470–674 thought tokens per turn vs ~1.02s with `thinking_budget=0`).
5. **`resume()` and `question()` omit `thinking_config` completely**: both construct `GenerateContentConfig` (`client.py:6360`, `client.py:6510`) without calling `_build_thinking_config()`, so resumed HITL multi-turn loops and stateless `question()` calls run unbounded and ignore client defaults. In addition, the three reformat call sites (`client.py:1621`, `4369`, `5327`) inline `_rejects_zero_thinking_budget` checks instead of calling `_thinking_off()`.

### Goals
- **G1**: Expose `thinking_budget: Optional[int] = None` on `GoogleGenAIClient` (`__init__`, `ask`, `ask_stream`, `invoke`, `question`, `_build_thinking_config`, `_invoke_thinking_config`) with fail-fast validation (reject non-int/bool/negative values, reject `thinking_budget` on Gemini 4.x models, reject `0` on `_rejects_zero_thinking_budget` models, and reject simultaneous `thinking_level` + `thinking_budget` in the same call or constructor).
- **G2**: Cap `use_thinking=True` and `computer_use=True` in `_build_thinking_config()` for Gemini 2.5/3.x models using the effective `thinking_budget` or class constant `_default_thinking_budget: int = 8192` when no `thinking_level` is set.
- **G3**: Return `ThinkingConfig(thinking_level=ThinkingLevel.MINIMAL, **kwargs)` from `_thinking_off()` for models in `_rejects_zero_thinking_budget` that are not thinking-only (`gemini-3.5-flash-lite`), `ThinkingConfig(thinking_level=ThinkingLevel.LOW, **kwargs)` for Gemini 4.x, `None` for `_requires_thinking` Pro/computer-use models, and `ThinkingConfig(thinking_budget=0, **kwargs)` otherwise.
- **G4**: Apply Flash thinking-off policy to both `structured=True` and `structured=False` in `_invoke_thinking_config()` unless an explicit `thinking_budget` or `thinking_level` is configured.
- **G5**: Route `resume()`, `question()`, `ask_to_image()`, and the three reformat call sites through `_build_thinking_config()` / `_thinking_off()` / `_default_thinking_budget` so every `GoogleGenAIClient` path obeys one unified thinking policy.

### Non-Goals (explicitly out of scope)
- Modifying Gemini 4.x `thinking_level` behavior in `GeminiClient` (`packages/ai-parrot-client-google/src/parrot/clients/google/gemini4.py`) — Gemini 4.x already validates `thinking_level` and rejects `thinking_budget`.
- Working around `gemini-3.8-flash` server-side thinking floor (live probe 2026-12-11 showed `gemini-3.8-flash` returns HTTP `400` on `MINIMAL` and still produces ~400 thought tokens on `budget=0`; changing default model selection is out of scope).
- Changing `AbstractClient` (`packages/ai-parrot/src/parrot/clients/base.py`) or other provider clients.
- Deferred: Default `reasoning_effort` in `GeminiOpenAICompatClient` (`packages/ai-parrot-client-google/src/parrot/clients/google/openai_compat.py`) — `GoogleCompatCodeDispatcher` already sets `reasoning_effort="none"` by default; revisit only if direct `google-compat` callers outside the dev-loop report unbounded reasoning latency.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:f2dd5162f5a29c50d78e2de2ee60db952c1be6e6591d0c5c7b211c685fe4e091 evaluation_digest=sha256:e61909807a5e96ba25c9418d76bbcd2d574be65ce7578ef8073e7b100d4aee73 rules_version=1 status=pass -->

## 2. Architectural Design

### Overview
All reasoning-budget resolution in `GoogleGenAIClient` is centralized into three cooperating methods on the existing client class (`packages/ai-parrot-client-google/src/parrot/clients/google/client.py`):

1. **Normalization & precedence** (`_normalize_thinking_budget`, `_resolve_thinking_overrides`):
   - `GoogleGenAIClient` adds `_default_thinking_budget: int = 8192` and constructor parameter `thinking_budget: Optional[int] = None` (`self.thinking_budget`).
   - Passing both `thinking_level` and `thinking_budget` to `__init__` or to the same per-call method raises `ValueError` immediately (Google's `ThinkingConfig` forbids setting both simultaneously).
   - Per-call precedence: an explicit per-call `thinking_level` overrides both `self.thinking_level` and `self.thinking_budget`; an explicit per-call `thinking_budget` overrides both `self.thinking_budget` and `self.thinking_level`.
   - `_normalize_thinking_budget(model, budget)` validates `isinstance(budget, int) and not isinstance(budget, bool) and budget >= 0`, raises `ValueError` if `_is_gemini4_model(model)` (Gemini 4.x must never receive `thinking_budget`), and raises `ValueError` if `budget == 0` and `_rejects_zero_thinking_budget(model)`.

2. **Thinking-off matrix** (`_thinking_off(model, **kwargs)`):
   - Gemini 4.x (`_is_gemini4_model(model)`): `ThinkingConfig(thinking_level=cls._normalize_thinking_level(model, "LOW"), **kwargs)`.
   - Thinking-only Pro / computer-use (`_requires_thinking(model)`): `None` (cannot be switched off).
   - Zero-rejecting Flash (`_rejects_zero_thinking_budget(model)`, currently `gemini-3.5-flash-lite`): `ThinkingConfig(thinking_level=cls._normalize_thinking_level(model, "MINIMAL"), **kwargs)`.
   - All other Gemini 2.5/3.x models (including `gemini-3.5-flash`, `gemini-3.6-flash`, `gemini-3.8-flash`, `gemini-2.5-flash-lite`, `gemini-3.1-flash-lite`): `ThinkingConfig(thinking_budget=0, **kwargs)`.

3. **Unified call-site routing**:
   - `_build_thinking_config()` bounds `use_thinking=True` and `computer_use=True` on Gemini 2.5/3.x with `effective_budget` or `self._default_thinking_budget` (`8192`) whenever `effective_level is None`.
   - `_invoke_thinking_config()` honors explicit `effective_level` / `effective_budget`; on Gemini 2.5/3.x without explicit override, routes `structured=True` **or** `"flash" in normalised` through `self._thinking_off(model)` and returns `None` for non-Flash unstructured models (Pro).
   - `ask()`, `ask_stream()`, `invoke()`, and `question()` accept and forward `thinking_budget: Optional[int] = None`.
   - `resume()` calls `self._build_thinking_config(model_str, use_tools=True)` and attaches `thinking_config` when non-None so resumed HITL multi-turn loops stay bounded.
   - All three structured-output reformat sites (`client.py:1621`, `4369`, `5327`) delegate to `self._thinking_off(reformat_model)` instead of duplicating `_rejects_zero_thinking_budget` checks.

### Component Diagram
```
__init__(thinking_level, thinking_budget)
       │
       ├──→ ask() / ask_stream() / resume() / question()
       │          │
       │          ▼
       │    _build_thinking_config(model, use_thinking, use_tools, thinking_level, thinking_budget)
       │          ├──→ _resolve_thinking_overrides()  ──→ ValueError on dual override
       │          ├──→ _normalize_thinking_level()    ──→ ThinkingConfig(thinking_level=...)
       │          ├──→ _normalize_thinking_budget()   ──→ ThinkingConfig(thinking_budget=...)
       │          └──→ _thinking_off(model, ...)      ──→ MINIMAL (3.5-flash-lite) | LOW (4.x) | 0 (flash) | None (pro)
       │
       ├──→ invoke()
       │          │
       │          ▼
       │    _invoke_thinking_config(model, structured, thinking_level, thinking_budget)
       │          └──→ _resolve_thinking_overrides() + _normalize_* + _thinking_off(model)
       │
       └──→ reformat sites (3x) & ask_to_image()
                  │
                  ▼
            _thinking_off(model) / _default_thinking_budget
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `GoogleGenAIClient` (`packages/ai-parrot-client-google/src/parrot/clients/google/client.py`) | modifies | Adds `thinking_budget`, `_default_thinking_budget`, `_normalize_thinking_budget`, `_resolve_thinking_overrides`; updates `_thinking_off`, `_build_thinking_config`, `_invoke_thinking_config`, `ask`, `ask_stream`, `invoke`, `question`, `resume`, `ask_to_image`, and 3 reformat sites |
| `google.genai.types.ThinkingConfig` / `ThinkingLevel` (`google-genai>=3.6.1`) | uses | Already imported in `client.py:33-36`; supports `thinking_budget`, `thinking_level`, `include_thoughts` |
| `TestThinkingLevelAndConfig` (`packages/ai-parrot-client-google/tests/unit/test_gemini4_capabilities.py`) | extends | Adds unit coverage for `thinking_budget`, bounded `use_thinking=True` / `computer_use`, `resume()`, `question()`, and validation errors |
| `TestZeroThinkingBudgetRejection` (`packages/ai-parrot/tests/clients/test_google_computer_use.py`) | updates | Updates `gemini-3.5-flash-lite` expectations from `None` to `ThinkingLevel.MINIMAL` while preserving `None` for Pro |
| `TestGoogleInvokeThinkingBudget` (`tests/clients/test_invoke_max_tokens.py`) | updates | Updates `("gemini-3.5-flash", False)` expectation to `thinking_budget == 0` and adds explicit `thinking_budget` override coverage |

### Policy Matrix (Resolved `ThinkingConfig` by Model & Path)

| Model | `ask()` default | `ask(use_thinking=True)` | `ask(thinking_budget=1024)` | `invoke(structured=False)` | `invoke(structured=True)` | `resume()` / `question()` |
|---|---|---|---|---|---|---|
| `gemini-3.5-flash` / `gemini-3.6-flash` | `budget=0, thoughts=False` | `budget=8192, thoughts=True` | `budget=1024, thoughts=False` | `budget=0` | `budget=0` | `budget=0, thoughts=False` |
| `gemini-3.5-flash-lite` | `level=MINIMAL, thoughts=False` | `budget=8192, thoughts=True` | `budget=1024, thoughts=False` (`0` -> `ValueError`) | `level=MINIMAL` | `level=MINIMAL` | `level=MINIMAL, thoughts=False` |
| `gemini-3.8-flash` | `budget=0, thoughts=False` | `budget=8192, thoughts=True` | `budget=1024, thoughts=False` | `budget=0` | `budget=0` | `budget=0, thoughts=False` |
| `gemini-3.1-pro-preview` | `budget=8192, thoughts=False` | `budget=8192, thoughts=True` | `budget=1024, thoughts=False` (`0` -> `ValueError`) | `None` | `None` | `budget=8192, thoughts=False` |
| `gemini-4-neon` / `gemini-4-hydrogen` / `gemini-4-carbon` | `None` (or `self.thinking_level`) | `thoughts=True` (no budget) | `ValueError` | `None` (or `self.thinking_level`) | `level=LOW` (or `self.thinking_level`) | `None` (or `self.thinking_level`) |

### New Public Interfaces
```python
# packages/ai-parrot-client-google/src/parrot/clients/google/client.py
class GoogleGenAIClient(AbstractClient, GoogleGeneration, GoogleAnalysis):
    _default_thinking_budget: int = 8192

    def __init__(
        self,
        vertexai: bool = False,
        model_garden: bool = False,
        reformat_model: Optional[Union[str, GoogleModel]] = None,
        combined_call_prefixes: Optional[tuple[str, ...]] = None,
        prompt_schema_prefixes: Optional[tuple[str, ...]] = None,
        generation_budget: Optional[GenerationBudget] = None,
        thinking_level: Optional[Union[str, Any]] = None,
        thinking_budget: Optional[int] = None,
        **kwargs,
    ): ...

    # Per-call thinking_budget: Optional[int] = None added to:
    # - ask(...)
    # - ask_stream(...)
    # - invoke(...)
    # - question(..., use_thinking=None, thinking_level=None, thinking_budget=None)
```

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: Thinking Budget Validation & Core Policy Helpers | R7 | `GoogleGenAIClient._normalize_thinking_level` (`packages/ai-parrot-client-google/src/parrot/clients/google/client.py:289`), `_rejects_zero_thinking_budget` (`client.py:451`), `_requires_thinking` (`client.py:439`), `types.ThinkingConfig` (`client.py:33`, `packages/ai-parrot-client-google/pyproject.toml:39`). Nothing covers `thinking_budget` validation/precedence: Does NOT Exist `GoogleGenAIClient._normalize_thinking_budget`, `_default_thinking_budget`, `self.thinking_budget` (query: `rg -n "_normalize_thinking_budget\|_default_thinking_budget\|self\.thinking_budget" packages/ai-parrot-client-google/src/`) | G1, G2, G3, G4, AC1–AC6 | 2 helper methods, 1 class constant, `__init__` validation, updates to 3 policy methods | ~85 |
| M2: Entry-Point Wiring & Reformat Delegation | R6 | M1's `_build_thinking_config`, `_invoke_thinking_config`, `_thinking_off`, `_default_thinking_budget` (`client.py:316,484,503`) | G1, G5, AC7–AC10 | parameter pass-through and config wiring at existing MODIFY sites in `client.py` | ~45 |

Totals: 2 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 1 · new 1 · deferred 1 · est. new LOC 130

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1: Thinking Budget Validation & Core Policy Helpers | yes | Exact signatures, precedence matrix, `ValueError` conditions, `_default_thinking_budget = 8192`, `MINIMAL` for `gemini-3.5-flash-lite`, Flash off in `_invoke_thinking_config` are fixed in §2 & §3 | — |
| M2: Entry-Point Wiring & Reformat Delegation | yes | Mechanical kwarg forwarding on `ask`/`ask_stream`/`invoke`/`question`, `_build_thinking_config` call in `resume()`/`question()`, `_thinking_off` delegation at 3 reformat sites, `_default_thinking_budget` in `ask_to_image()` | — |

### Module 1: Thinking Budget Validation & Core Policy Helpers
- **Path**: `packages/ai-parrot-client-google/src/parrot/clients/google/client.py`
- **Responsibility**: Define `_default_thinking_budget = 8192`, accept and validate `thinking_budget` in `__init__`, enforce mutual exclusion and per-call precedence between `thinking_level` and `thinking_budget`, validate `thinking_budget` per model family, return `ThinkingLevel.MINIMAL` for `gemini-3.5-flash-lite` in `_thinking_off()`, bound `use_thinking=True` / `computer_use=True` in `_build_thinking_config()`, and disable/minimize thinking for Flash models in `_invoke_thinking_config()` regardless of `structured`.
- **Depends on**: Existing `GoogleGenAIClient` helpers in `packages/ai-parrot-client-google/src/parrot/clients/google/client.py`.
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot-client-google/src/parrot/clients/google/client.py  (modifies client.py:187,193,245,316,484,503)
  class GoogleGenAIClient(AbstractClient, GoogleGeneration, GoogleAnalysis):  # verified: client.py:114
      _default_thinking_budget: int = 8192  # replaces hardcoded 8192 literals

      def __init__(  # verified: client.py:193
          self,
          vertexai: bool = False,
          model_garden: bool = False,
          reformat_model: Optional[Union[str, GoogleModel]] = None,
          combined_call_prefixes: Optional[tuple[str, ...]] = None,
          prompt_schema_prefixes: Optional[tuple[str, ...]] = None,
          generation_budget: Optional[GenerationBudget] = None,
          thinking_level: Optional[Union[str, Any]] = None,
          thinking_budget: Optional[int] = None,
          **kwargs,
      ):
          """Initialize GoogleGenAIClient.

          Raises:
              ValueError: If both ``thinking_level`` and ``thinking_budget`` are
                  supplied, or if ``thinking_budget`` is a bool, non-int, or < 0.
          """

      @classmethod
      def _normalize_thinking_budget(cls, model: Any, budget: Any) -> int:
          """Validate ``thinking_budget`` for ``model`` and return it as ``int``.

          Args:
              model: Resolved model identifier.
              budget: Candidate token budget (non-negative ``int``, never ``bool``).

          Returns:
              Validated non-negative integer token budget.

          Raises:
              ValueError: If ``budget`` is a bool, not an int, or < 0; if ``model``
                  belongs to Gemini 4.x (which uses ``thinking_level`` only); or if
                  ``budget == 0`` for a model in :meth:`_rejects_zero_thinking_budget`.
          """

      def _resolve_thinking_overrides(
          self,
          *,
          thinking_level: Optional[Union[str, Any]] = None,
          thinking_budget: Optional[int] = None,
      ) -> tuple[Optional[Union[str, Any]], Optional[int]]:
          """Resolve effective ``(thinking_level, thinking_budget)`` with per-call precedence.

          Raises:
              ValueError: If both ``thinking_level`` and ``thinking_budget`` are
                  non-None on the same call (or both set on the instance).
          """

      @classmethod
      def _thinking_off(cls, model: str, **kwargs) -> "Optional[ThinkingConfig]":  # verified: client.py:484
          """Return a minimal/disabled ThinkingConfig for ``model``, or ``None`` if thinking-only.

          Returns ``ThinkingConfig(thinking_level=LOW, **kwargs)`` for Gemini 4.x,
          ``None`` for ``_requires_thinking`` Pro/computer-use models,
          ``ThinkingConfig(thinking_level=MINIMAL, **kwargs)`` for zero-rejecting
          Flash models (``gemini-3.5-flash-lite``), and
          ``ThinkingConfig(thinking_budget=0, **kwargs)`` otherwise.
          """

      def _build_thinking_config(  # verified: client.py:316
          self,
          model: Any,
          *,
          use_thinking: Optional[bool] = None,
          use_tools: bool = False,
          thinking_level: Optional[Union[str, Any]] = None,
          thinking_budget: Optional[int] = None,
      ) -> "Optional[ThinkingConfig]":
          """Build a bounded ``ThinkingConfig`` for ``ask()``, ``ask_stream()``, ``resume()``, and ``question()``.

          Enforces mutual exclusion and model validation via ``_resolve_thinking_overrides``,
          ``_normalize_thinking_level``, and ``_normalize_thinking_budget``. Caps
          ``use_thinking=True`` and ``computer_use=True`` on Gemini 2.5/3.x to
          ``effective_budget`` or ``self._default_thinking_budget`` (8192).
          """

      def _invoke_thinking_config(  # verified: client.py:503
          self,
          model: str,
          *,
          structured: bool,
          thinking_level: Optional[Union[str, Any]] = None,
          thinking_budget: Optional[int] = None,
      ) -> "Optional[ThinkingConfig]":
          """Return a ``ThinkingConfig`` for ``invoke()`` or ``None`` for non-Flash unstructured models.

          Honours explicit ``thinking_level`` / ``thinking_budget`` (rejecting
          ``thinking_budget`` on Gemini 4.x). On Gemini 2.5/3.x without explicit
          overrides, routes both ``structured=True`` and Flash models (including
          unstructured ``gemini-3.5-flash`` / ``gemini-3.6-flash`` /
          ``gemini-3.5-flash-lite``) through ``_thinking_off(model)``.
          """
  ```

### Module 2: Entry-Point Wiring & Reformat Delegation
- **Path**: `packages/ai-parrot-client-google/src/parrot/clients/google/client.py`
- **Responsibility**: Thread `thinking_budget` through `ask()`, `_ask_with_request_tools()`, `ask_stream()`, `_ask_stream_with_request_tools()`, `invoke()`, `_invoke_with_request_tools()`, and `question()`; wire `_build_thinking_config()` into `resume()` and `question()`; replace the three inline reformat `_rejects_zero_thinking_budget` checks with `_thinking_off(reformat_model)`; and replace the hardcoded `8192` in `ask_to_image()` with `self._default_thinking_budget`.
- **Depends on**: Module 1 (`_build_thinking_config`, `_invoke_thinking_config`, `_thinking_off`, `_default_thinking_budget`).
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot-client-google/src/parrot/clients/google/client.py  (modifies client.py:1621,3707,3754,4007,4369,4698,4782,4911,5327,6041,6274,6360,6427,6510,6628,6660,6742,6784)
  class GoogleGenAIClient(AbstractClient, GoogleGeneration, GoogleAnalysis):  # verified: client.py:114
      async def ask(  # verified: client.py:3707
          self,
          prompt: str,
          model: Union[str, GoogleModel] = None,
          ...,
          use_thinking: Optional[bool] = None,
          thinking_level: Optional[Union[str, Any]] = None,
          thinking_budget: Optional[int] = None,
          ...,
          **kwargs,
      ) -> AIMessage:
          """Forward ``thinking_budget`` through ``_ask_with_request_tools`` to ``_build_thinking_config``."""

      async def ask_stream(  # verified: client.py:4698
          self,
          prompt: str,
          model: Union[str, GoogleModel] = None,
          ...,
          use_thinking: Optional[bool] = None,
          thinking_level: Optional[Union[str, Any]] = None,
          thinking_budget: Optional[int] = None,
          ...,
          **kwargs,
      ) -> AsyncIterator[Union[str, AIMessage]]:
          """Forward ``thinking_budget`` through ``_ask_stream_with_request_tools`` to ``_build_thinking_config``."""

      async def question(  # verified: client.py:6274
          self,
          prompt: str,
          model: Union[str, GoogleModel] = GoogleModel.GEMINI_3_8_FLASH,
          ...,
          use_internal_tools: bool = False,
          use_thinking: Optional[bool] = None,
          thinking_level: Optional[Union[str, Any]] = None,
          thinking_budget: Optional[int] = None,
      ) -> AIMessage:
          """Attach ``_build_thinking_config(...)`` to ``GenerateContentConfig`` when non-None."""

      async def resume(  # verified: client.py:6427
          self,
          session_id: str,
          user_input: str,
          state: Dict[str, Any],
      ) -> AIMessage:
          """Attach ``_build_thinking_config(model_str, use_tools=True)`` to ``final_config`` before sending tool response."""

      async def invoke(  # verified: client.py:6628
          self,
          prompt: str,
          *,
          ...,
          thinking_level: Optional[Union[str, Any]] = None,
          thinking_budget: Optional[int] = None,
      ) -> InvokeResult:
          """Forward ``thinking_budget`` through ``_invoke_with_request_tools`` to both ``_invoke_thinking_config`` sites."""
  ```

---

## 4. Test Specification

### Unit Tests

| Test | Module | Description |
|---|---|---|
| `test_init_validates_thinking_budget_and_conflict` | Module 1 | Rejects negative ints, booleans (`True`/`False`), non-ints, and simultaneous `thinking_level` + `thinking_budget` in `__init__` |
| `test_normalize_thinking_budget_model_guards` | Module 1 | Accepts `>= 0` on `gemini-3.5-flash` / `gemini-3.6-flash`; rejects `thinking_budget` on Gemini 4.x (`gemini-4-neon`/`hydrogen`/`carbon`/`argon`); rejects `0` on `gemini-3.5-flash-lite` and `gemini-3.1-pro-preview` |
| `test_resolve_thinking_overrides_precedence_and_conflict` | Module 1 | Per-call `thinking_budget` overrides instance `thinking_level` (and vice versa); passing both per-call raises `ValueError` |
| `test_build_thinking_config_caps_use_thinking_and_computer_use` | Module 1 | `use_thinking=True` and `computer_use=True` on `gemini-3.5-flash` / `gemini-3.6-flash` emit `thinking_budget=8192` by default and honor explicit `thinking_budget=1024`; Gemini 4.x never emits `thinking_budget` |
| `test_thinking_off_flash_lite_uses_minimal_and_pro_returns_none` | Module 1 | `_thinking_off("gemini-3.5-flash-lite")` returns `ThinkingConfig(thinking_level=ThinkingLevel.MINIMAL)` (`thinking_budget is None`); `_thinking_off("gemini-3.1-pro-preview")` returns `None`; `_thinking_off("gemini-4-neon")` returns `ThinkingLevel.LOW`; `_thinking_off("gemini-3.5-flash")` returns `thinking_budget=0` |
| `test_invoke_thinking_config_flash_unstructured_and_explicit_budget` | Module 1 | `_invoke_thinking_config("gemini-3.5-flash", structured=False)` returns `thinking_budget=0`; `_invoke_thinking_config("gemini-3.5-flash-lite", structured=False/True)` returns `ThinkingLevel.MINIMAL`; explicit `thinking_budget=2048` overrides default; Pro unstructured stays `None` |
| `test_ask_and_ask_stream_forward_thinking_budget` | Module 2 | Mocked SDK verifies `ask(..., thinking_budget=1024)` and `ask_stream(..., thinking_budget=1024)` pass `ThinkingConfig(thinking_budget=1024, include_thoughts=False)` to `GenerateContentConfig` |
| `test_invoke_forwards_thinking_budget_single_and_two_call` | Module 2 | Mocked SDK verifies `invoke(..., thinking_budget=512)` reaches both single-call and two-call (`needs_two_call`) `GenerateContentConfig` |
| `test_resume_applies_thinking_config_to_multiturn_loop` | Module 2 | Mocked SDK verifies `resume()` with `gemini-3.5-flash` sets `thinking_budget=0` and with `gemini-3.5-flash-lite` sets `ThinkingLevel.MINIMAL` on `final_config` passed to `chat.send_message` and `_handle_multiturn_function_calls` |
| `test_question_applies_thinking_config_and_budget` | Module 2 | Mocked SDK verifies `question()` defaults to bounded/off thinking on Flash models and honors explicit `thinking_budget` |
| `test_reformat_delegates_to_thinking_off` | Module 2 | Mocked SDK verifies reformat with `reformat_model="gemini-3.5-flash-lite"` sends `ThinkingLevel.MINIMAL` instead of omitting `thinking_config` |

### Integration Tests

| Test | Description |
|---|---|
| `packages/ai-parrot-client-google/tests/unit/test_gemini4_capabilities.py` | End-to-end mocked `GoogleGenAIClient` `ask`/`ask_stream`/`invoke`/`resume`/`question` config verification across Gemini 3.x and 4.x |
| `packages/ai-parrot/tests/clients/test_google_computer_use.py` | Computer-use & zero-budget rejection matrix including `gemini-3.5-flash-lite` (`MINIMAL`) and Pro (`None`) |
| `tests/clients/test_invoke_max_tokens.py` | Invoke thinking budget matrix across Flash, Flash-Lite, and Pro models |

### Validation Contract

tests:
- packages/ai-parrot-client-google/tests/unit/test_gemini4_capabilities.py
- packages/ai-parrot/tests/clients/test_google_computer_use.py
- tests/clients/test_invoke_max_tokens.py
- packages/ai-parrot/tests/test_google_client.py
markers: none

### Test Data / Fixtures
Reuse existing mocked SDK helpers in `packages/ai-parrot-client-google/tests/unit/test_gemini4_capabilities.py` and `tests/clients/test_invoke_max_tokens.py` (`bind_sdk_client`, `_google_client`, `_google_response`) — no live network calls required in CI.

---

## 5. Acceptance Criteria

- [ ] **AC1**: `GoogleGenAIClient` exposes `_default_thinking_budget: int = 8192` and `thinking_budget: Optional[int] = None` on `__init__`, `ask`, `ask_stream`, `invoke`, `question`, `_build_thinking_config`, and `_invoke_thinking_config`.
- [ ] **AC2**: Invalid `thinking_budget` values (booleans, non-integers, `< 0`), any `thinking_budget` on Gemini 4.x models, `thinking_budget=0` on `_rejects_zero_thinking_budget` models, and simultaneous `thinking_level` + `thinking_budget` raise `ValueError` before any SDK call.
- [ ] **AC3**: `use_thinking=True` and `computer_use=True` on Gemini 2.5/3.x without `thinking_level` always emit an explicit `thinking_budget` (`effective_budget` or `8192`) — never an unbounded `ThinkingConfig(include_thoughts=True)`.
- [ ] **AC4**: `_thinking_off("gemini-3.5-flash-lite")` and `_invoke_thinking_config("gemini-3.5-flash-lite", ...)` return `ThinkingConfig(thinking_level=ThinkingLevel.MINIMAL, ...)` with `thinking_budget is None`; `_requires_thinking` Pro models still return `None`.
- [ ] **AC5**: `_invoke_thinking_config("gemini-3.5-flash", structured=False)` and `_invoke_thinking_config("gemini-3.6-flash", structured=False)` return `ThinkingConfig(thinking_budget=0)` unless overridden by `thinking_budget` or `thinking_level`.
- [ ] **AC6**: `resume()`, `question()`, and all three reformat call sites (`client.py:1621, 4369, 5327`) attach `thinking_config` via `_build_thinking_config()` / `_thinking_off()` so no text/tool path runs unbounded by omission.
- [ ] **AC7**: All tests in the Validation Contract pass (`pytest` with `PYTHONPATH=packages/ai-parrot-client-google/src:packages/ai-parrot/src`) and `ruff check` passes cleanly.
- [ ] **AC8**: Documentation page `wiki/clients/google-thinking-policy.md` declared in §10 exists under `wiki/` (`parrot sdd techwiki check`).
- [ ] **AC9**: No breaking changes to existing public APIs (`thinking_budget` is optional with default `None`); no public symbol, file, or dependency beyond §3 Interface Skeletons, §6 Edit Sites, and §7 External Dependencies.

---

## 6. Codebase Contract

### Verified Imports
```python
from google.genai import types  # verified: packages/ai-parrot-client-google/src/parrot/clients/google/client.py:36
from google.genai.types import GenerateContentConfig, ThinkingConfig  # verified: packages/ai-parrot-client-google/src/parrot/clients/google/client.py:27-34
from parrot.clients.google import GoogleGenAIClient, GoogleModel  # verified: packages/ai-parrot-client-google/src/parrot/clients/google/__init__.py:1-6
```

### Existing Class Signatures
```python
# packages/ai-parrot-client-google/src/parrot/clients/google/client.py
class GoogleGenAIClient(AbstractClient, GoogleGeneration, GoogleAnalysis):  # line 114
    _default_reformat_model: str = GoogleModel.GEMINI_3_6_FLASH.value  # line 187
    def __init__(
        self,
        vertexai: bool = False,
        model_garden: bool = False,
        reformat_model: Optional[Union[str, GoogleModel]] = None,
        combined_call_prefixes: Optional[tuple[str, ...]] = None,
        prompt_schema_prefixes: Optional[tuple[str, ...]] = None,
        generation_budget: Optional[GenerationBudget] = None,
        thinking_level: Optional[Union[str, Any]] = None,
        **kwargs,
    ):  # lines 193-203
    self.thinking_level: Optional[Union[str, Any]] = thinking_level  # line 245
    @staticmethod
    def _is_gemini4_model(model: Any) -> bool:  # line 259
    @staticmethod
    def _allowed_thinking_levels(model: Any) -> tuple[str, ...]:  # line 273
    @classmethod
    def _normalize_thinking_level(cls, model: Any, level: Union[str, Any]) -> Any:  # line 289
    def _build_thinking_config(
        self,
        model: Any,
        *,
        use_thinking: Optional[bool] = None,
        use_tools: bool = False,
        thinking_level: Optional[Union[str, Any]] = None,
    ) -> "Optional[ThinkingConfig]":  # lines 316-323
    @staticmethod
    def _requires_thinking(model: str) -> bool:  # line 439
    @staticmethod
    def _rejects_zero_thinking_budget(model: str) -> bool:  # line 451
    @classmethod
    def _thinking_off(cls, model: str, **kwargs) -> "Optional[ThinkingConfig]":  # line 484
    def _invoke_thinking_config(
        self,
        model: str,
        *,
        structured: bool,
        thinking_level: Optional[Union[str, Any]] = None,
    ) -> "Optional[ThinkingConfig]":  # lines 503-509
    async def ask(self, prompt: str, ..., use_thinking: Optional[bool] = None, thinking_level: Optional[Union[str, Any]] = None, ...) -> AIMessage:  # lines 3707-3727
    async def _ask_with_request_tools(self, prompt: str, ..., use_thinking: Optional[bool] = None, thinking_level: Optional[Union[str, Any]] = None, ...) -> AIMessage:  # lines 3754-3774
    async def ask_stream(self, prompt: str, ..., use_thinking: Optional[bool] = None, thinking_level: Optional[Union[str, Any]] = None, ...) -> AsyncIterator[Union[str, AIMessage]]:  # lines 4698-4719
    async def _ask_stream_with_request_tools(self, prompt: str, ..., use_thinking: Optional[bool] = None, thinking_level: Optional[Union[str, Any]] = None, ...) -> AsyncIterator[Union[str, AIMessage]]:  # lines 4782-4803
    async def question(self, prompt: str, model: Union[str, GoogleModel] = GoogleModel.GEMINI_3_8_FLASH, ..., use_internal_tools: bool = False) -> AIMessage:  # lines 6274-6286
    async def resume(self, session_id: str, user_input: str, state: Dict[str, Any]) -> AIMessage:  # line 6427
    async def invoke(self, prompt: str, *, ..., thinking_level: Optional[Union[str, Any]] = None) -> InvokeResult:  # lines 6628-6641
    async def _invoke_with_request_tools(self, prompt: str, *, ..., thinking_level: Optional[Union[str, Any]] = None) -> InvokeResult:  # lines 6660-6673
```

### Integration Points

| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| `GoogleGenAIClient._normalize_thinking_budget` | `_is_gemini4_model`, `_rejects_zero_thinking_budget` | classmethod calls | `packages/ai-parrot-client-google/src/parrot/clients/google/client.py:259,451` |
| `GoogleGenAIClient._thinking_off` | `_is_gemini4_model`, `_requires_thinking`, `_rejects_zero_thinking_budget`, `_normalize_thinking_level` | classmethod calls | `packages/ai-parrot-client-google/src/parrot/clients/google/client.py:259,289,439,451` |
| `GoogleGenAIClient.resume` | `_build_thinking_config` | method call before `GenerateContentConfig` | `packages/ai-parrot-client-google/src/parrot/clients/google/client.py:6510` |
| `GoogleGenAIClient.question` | `_build_thinking_config` | method call before `GenerateContentConfig` | `packages/ai-parrot-client-google/src/parrot/clients/google/client.py:6360` |
| Reformat call sites (3x) | `_thinking_off` | method call replacing inline `_rejects_zero_thinking_budget` check | `packages/ai-parrot-client-google/src/parrot/clients/google/client.py:1621,4369,5327` |

### Does NOT Exist (Anti-Hallucination)
- ~~`GoogleGenAIClient._default_thinking_budget`~~ — does not exist (`rg -n "_default_thinking_budget" packages/ai-parrot-client-google/src/` returned 0 matches).
- ~~`GoogleGenAIClient._normalize_thinking_budget`~~ — does not exist (`rg -n "_normalize_thinking_budget" packages/ai-parrot-client-google/src/` returned 0 matches).
- ~~`GoogleGenAIClient.thinking_budget`~~ — does not exist (`rg -n "self\.thinking_budget" packages/ai-parrot-client-google/src/` returned 0 matches).
- ~~`AbstractClient.thinking_budget`~~ — does not exist (`packages/ai-parrot/src/parrot/clients/base.py` has no thinking_budget parameter).
- ~~`wiki/clients/google-thinking-policy.md`~~ — does not exist yet (created by §10 Documentation).

### Edit Sites (Blueprint Anchors)
Verified against: `167ac0ff9f`

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot-client-google/src/parrot/clients/google/client.py` | MODIFY | `_default_reformat_model: str = GoogleModel.GEMINI_3_6_FLASH.value` | `client.py:187` | 1 |
| `packages/ai-parrot-client-google/src/parrot/clients/google/client.py` | MODIFY | `generation_budget: Optional[GenerationBudget] = None,`<br>`thinking_level: Optional[Union[str, Any]] = None,` | `client.py:200-201` | 1 |
| `packages/ai-parrot-client-google/src/parrot/clients/google/client.py` | MODIFY | `self.thinking_level: Optional[Union[str, Any]] = thinking_level` | `client.py:245` | 1 |
| `packages/ai-parrot-client-google/src/parrot/clients/google/client.py` | MODIFY | `def _build_thinking_config(` | `client.py:316` | 1 |
| `packages/ai-parrot-client-google/src/parrot/clients/google/client.py` | MODIFY | `def _thinking_off(cls, model: str, **kwargs) -> "Optional[ThinkingConfig]":` | `client.py:484` | 1 |
| `packages/ai-parrot-client-google/src/parrot/clients/google/client.py` | MODIFY | `def _invoke_thinking_config(` | `client.py:503` | 1 |
| `packages/ai-parrot-client-google/src/parrot/clients/google/client.py` | MODIFY | `reformat_model = self._reformat_model`<br>`if not self._rejects_zero_thinking_budget(reformat_model):`<br>`    structured_config["thinking_config"] = ThinkingConfig(thinking_budget=0)` | `client.py:1620-1622` | 1 |
| `packages/ai-parrot-client-google/src/parrot/clients/google/client.py` | MODIFY | `async def ask(` | `client.py:3707` | 1 |
| `packages/ai-parrot-client-google/src/parrot/clients/google/client.py` | MODIFY | `async def _ask_with_request_tools(` | `client.py:3754` | 1 |
| `packages/ai-parrot-client-google/src/parrot/clients/google/client.py` | MODIFY | `# Configure thinking config for Gemini (uses thinking_level for Gemini 4.x`<br>`# and thinking_budget for Gemini 2.5/3.x).`<br>`thinking_config = self._build_thinking_config(` | `client.py:4005-4007` | 1 |
| `packages/ai-parrot-client-google/src/parrot/clients/google/client.py` | MODIFY | `if not self._rejects_zero_thinking_budget(reformat_model):`<br>`    structured_config["thinking_config"] = ThinkingConfig(thinking_budget=0)`<br>`# Create a new client call without tools for structured output` | `client.py:4369-4371` | 1 |
| `packages/ai-parrot-client-google/src/parrot/clients/google/client.py` | MODIFY | `async def ask_stream(` | `client.py:4698` | 1 |
| `packages/ai-parrot-client-google/src/parrot/clients/google/client.py` | MODIFY | `async def _ask_stream_with_request_tools(` | `client.py:4782` | 1 |
| `packages/ai-parrot-client-google/src/parrot/clients/google/client.py` | MODIFY | `# Configure thinking config (thinking_level on Gemini 4.x, thinking_budget on 2.5/3.x)`<br>`thinking_config = self._build_thinking_config(` | `client.py:4910-4911` | 1 |
| `packages/ai-parrot-client-google/src/parrot/clients/google/client.py` | MODIFY | `struct_cfg["thinking_config"] = ThinkingConfig(thinking_budget=0)` | `client.py:5328` | 1 |
| `packages/ai-parrot-client-google/src/parrot/clients/google/client.py` | MODIFY | `ThinkingConfig(thinking_budget=8192) if self._requires_thinking(model) else self._thinking_off(model)` | `client.py:6041` | 1 |
| `packages/ai-parrot-client-google/src/parrot/clients/google/client.py` | MODIFY | `async def question(` | `client.py:6274` | 1 |
| `packages/ai-parrot-client-google/src/parrot/clients/google/client.py` | MODIFY | `final_config = GenerateContentConfig(system_instruction=system_prompt, tools=tools, **generation_config)` | `client.py:6360` | 1 |
| `packages/ai-parrot-client-google/src/parrot/clients/google/client.py` | MODIFY | `async def resume(self, session_id: str, user_input: str, state: Dict[str, Any]) -> AIMessage:` | `client.py:6427` | 1 |
| `packages/ai-parrot-client-google/src/parrot/clients/google/client.py` | MODIFY | `final_config = GenerateContentConfig(**generation_config)` | `client.py:6510` | 1 |
| `packages/ai-parrot-client-google/src/parrot/clients/google/client.py` | MODIFY | `async def invoke(` | `client.py:6628` | 1 |
| `packages/ai-parrot-client-google/src/parrot/clients/google/client.py` | MODIFY | `async def _invoke_with_request_tools(` | `client.py:6660` | 1 |
| `packages/ai-parrot-client-google/src/parrot/clients/google/client.py` | MODIFY | `first_thinking = self._invoke_thinking_config(` | `client.py:6742` | 1 |
| `packages/ai-parrot-client-google/src/parrot/clients/google/client.py` | MODIFY | `thinking = self._invoke_thinking_config(`<br>`    resolved_model, structured=config is not None, thinking_level=thinking_level` | `client.py:6784-6785` | 1 |
| `packages/ai-parrot-client-google/tests/unit/test_gemini4_capabilities.py` | MODIFY | `def test_use_thinking_true_is_valid_in_sdk_v3(self) -> None:` | `test_gemini4_capabilities.py:147` | 1 |
| `packages/ai-parrot/tests/clients/test_google_computer_use.py` | MODIFY | `def test_thinking_off_omits_config_for_rejecting_model(self):` | `test_google_computer_use.py:247` | 1 |
| `packages/ai-parrot/tests/clients/test_google_computer_use.py` | MODIFY | `def test_invoke_thinking_config_skips_rejecting_model(self):` | `test_google_computer_use.py:260` | 1 |
| `tests/clients/test_invoke_max_tokens.py` | MODIFY | `("gemini-3.5-flash", False, False),` | `test_invoke_max_tokens.py:650` | 1 |

---

## 7. Implementation Notes & Constraints

### Patterns to Follow
- Follow `black` (120-column lines) and `ruff check` conventions in `packages/ai-parrot-client-google`.
- Preserve lazy SDK guard (`types is not None` / `ThinkingConfig`) so importing `client.py` without `google-genai` never raises at import time.
- In `GoogleGenAIClient.__new__`-based unit tests (such as `test_google_computer_use.py:263`), `self.thinking_budget` and `self.thinking_level` may not be set on bare instances — always read instance defaults with `getattr(self, "thinking_budget", None)` and `getattr(self, "thinking_level", None)`.
- Keep `self.logger` (never `print`) for any diagnostic messages.

### Known Risks / Gotchas
- **`bool` is a subclass of `int` in Python**: `_normalize_thinking_budget` MUST explicitly reject `isinstance(budget, bool)` so `thinking_budget=True` cannot silently become `1` token.
- **Gemini 4.x Developer/Vertex API rejects `thinking_budget`**: Gemini 4.x models must never receive `thinking_budget` on any path (including `_thinking_off`, `computer_use`, `resume`, `question`, and `invoke`).
- **`gemini-3.8-flash` server-side thinking floor**: live probe on 2026-12-11 showed `gemini-3.8-flash` rejects `ThinkingLevel.MINIMAL` with HTTP 400 and still produces ~375–497 thought tokens even when `thinking_budget=0` is accepted (`200 OK`). Do NOT route `gemini-3.8-flash` to `MINIMAL`; keep it on `thinking_budget=0` unless the caller sets `thinking_level="LOW"`.
- **`GoogleGenAIClient.resume()` model resolution**: `state.get("agent_name", ...)` at `client.py:6445` may hold an agent name instead of a model id in some callers; `self._as_model_str(model_str)` handles unknown strings safely without raising, and `_build_thinking_config` defaults to `use_tools=True` so Flash/tool-enabled resumes remain bounded.
- **Existing tests expecting `None`**: `test_google_computer_use.py:250,264` (expecting `None` for `gemini-3.5-flash-lite`) and `test_invoke_max_tokens.py:650` (expecting `None` for unstructured `gemini-3.5-flash` `invoke()`) must be updated in the same feature branch.

### External Dependencies

| Package | Version | Reason |
|---|---|---|
| `google-genai` | `>=3.6.1` | Already declared in `packages/ai-parrot-client-google/pyproject.toml:39`; provides `types.ThinkingConfig(thinking_budget, thinking_level, include_thoughts)` and `types.ThinkingLevel` |

---

## Worktree Strategy
- **Isolation**: ONE feature worktree per spec (`parrot sdd worktree ensure --slug google-thinking-budget-policy --feature-id FEAT-1012`).
- **Module dependency graph**: `M2 -> M1` because M2's entry points (`ask`, `ask_stream`, `invoke`, `resume`, `question`, reformat sites) pass `thinking_budget` into M1's `_build_thinking_config`, `_invoke_thinking_config`, `_thinking_off`, and `_default_thinking_budget`.
- **Shared files**: `packages/ai-parrot-client-google/src/parrot/clients/google/client.py` is modified by both M1 and M2 (their tasks serialize cleanly).
- **Exclusive resources**: None.
- **Cross-feature dependencies**: None.

---

## Decisions

```yaml
schema_version: 1
document_id: google-thinking-budget-policy
entries:
  - id: flash-lite-thinking-off-uses-minimal
    statement: GoogleGenAIClient._thinking_off() and _invoke_thinking_config() emit ThinkingConfig(thinking_level=ThinkingLevel.MINIMAL) instead of None for gemini-3.5-flash-lite when disabling thinking.
    relation: requires
    about: [clients]
    targets:
      - sym:packages/ai-parrot-client-google/src/parrot/clients/google/client.py#GoogleGenAIClient._thinking_off
      - sym:packages/ai-parrot-client-google/src/parrot/clients/google/client.py#GoogleGenAIClient._invoke_thinking_config
    contradicts: []
    supersedes: []
    rationale: Live benchmark on 2026-12-11 verified gemini-3.5-flash-lite rejects thinking_budget=0 with HTTP 400 but accepts ThinkingLevel.MINIMAL with 0.40s TTFT and 0 thought tokens, eliminating unbounded provider defaults.
    rejected_alternatives:
      - Returning None (omitting thinking_config) — leaves latency exposed to provider default thinking drift.
      - Sending thinking_budget=512 — still permits up to 512 thought tokens when zero reasoning is intended.
  - id: bounded-default-thinking-budget-8192
    statement: GoogleGenAIClient._build_thinking_config() caps use_thinking=True and computer_use=True on Gemini 2.5/3.x models to effective thinking_budget or _default_thinking_budget (8192) when thinking_level is unset, and forbids passing thinking_budget to Gemini 4.x models.
    relation: constrains
    about: [clients]
    targets:
      - sym:packages/ai-parrot-client-google/src/parrot/clients/google/client.py#GoogleGenAIClient._build_thinking_config
    contradicts: []
    supersedes: []
    rationale: Prevents unbounded multi-second reasoning per tool round while preserving Gemini 4.x thinking_level exclusivity and matching the existing 8192 Pro budget constant.
    rejected_alternatives:
      - Leaving use_thinking=True unbounded — causes 4s+ TTFT per round on Gemini 3.x Flash tool loops.
      - Allowing thinking_budget on Gemini 4.x — ignored on Developer API and rejected with HTTP 400 on Vertex/Enterprise.
  - id: flash-unstructured-invoke-disables-thinking
    statement: GoogleGenAIClient._invoke_thinking_config() disables or minimizes thinking via _thinking_off() for Gemini 2.5/3.x Flash models on both structured=True and structured=False calls unless thinking_budget or thinking_level is explicitly configured.
    relation: requires
    about: [clients]
    targets:
      - sym:packages/ai-parrot-client-google/src/parrot/clients/google/client.py#GoogleGenAIClient._invoke_thinking_config
    contradicts: []
    supersedes: []
    rationale: Live benchmark on 2026-12-11 showed unstructured Flash calls without thinking_config spend ~4.51s TTFT and 470-674 thought tokens versus ~1.02s with thinking_budget=0.
    rejected_alternatives:
      - Keeping None for unstructured Flash invoke() — leaves phase-1 two-call invoke tool loops and lightweight Flash invocations spending seconds reasoning per turn.
```

## Consequences

<!-- decision-audit: input_digest=sha256:f2dd5162f5a29c50d78e2de2ee60db952c1be6e6591d0c5c7b211c685fe4e091 evaluation_digest=sha256:e61909807a5e96ba25c9418d76bbcd2d574be65ce7578ef8073e7b100d4aee73 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- `blast-radius` [advisory]; waived_by: not recorded; participants: adr:spec:google-thinking-budget-policy#bounded-default-thinking-budget-8192@1; scope: sym:packages/ai-parrot-client-google/src/parrot/clients/google/client.py#GoogleGenAIClient._build_thinking_config; message: sym:packages/ai-parrot-client-google/src/parrot/clients/google/client.py#GoogleGenAIClient._build_thinking_config impacts 3 dependent(s): sym:packages/ai-parrot-client-google/src/parrot/clients/google/client.py#GoogleGenAIClient._ask_stream_with_request_tools, sym:packages/ai-parrot-client-google/src/parrot/clients/google/client.py#GoogleGenAIClient._ask_with_request_tools, sym:packages/ai-parrot-client-google/src/parrot/clients/google/client.py#GoogleGenAIClient.ask
- `blast-radius` [advisory]; waived_by: not recorded; participants: adr:spec:google-thinking-budget-policy#flash-unstructured-invoke-disables-thinking@1; scope: sym:packages/ai-parrot-client-google/src/parrot/clients/google/client.py#GoogleGenAIClient._invoke_thinking_config; message: sym:packages/ai-parrot-client-google/src/parrot/clients/google/client.py#GoogleGenAIClient._invoke_thinking_config impacts 4 dependent(s): sym:packages/ai-parrot-client-google/src/parrot/clients/google/client.py#GoogleGenAIClient._invoke_with_request_tools, sym:packages/ai-parrot-client-google/src/parrot/clients/google/client.py#GoogleGenAIClient.invoke, sym:packages/ai-parrot/tests/clients/test_google_computer_use.py#TestZeroThinkingBudgetRejection.test_invoke_thinking_config_skips_rejecting_model, sym:tests/clients/test_invoke_max_tokens.py#TestGoogleInvokeThinkingBudget.test_thinking_config_selection
- `blast-radius` [advisory]; waived_by: not recorded; participants: adr:spec:google-thinking-budget-policy#flash-lite-thinking-off-uses-minimal@1; scope: sym:packages/ai-parrot-client-google/src/parrot/clients/google/client.py#GoogleGenAIClient._thinking_off; message: sym:packages/ai-parrot-client-google/src/parrot/clients/google/client.py#GoogleGenAIClient._thinking_off impacts 6 dependent(s): sym:packages/ai-parrot-client-google/src/parrot/clients/google/client.py#GoogleGenAIClient._ask_stream_with_request_tools, sym:packages/ai-parrot-client-google/src/parrot/clients/google/client.py#GoogleGenAIClient._ask_with_request_tools, sym:packages/ai-parrot-client-google/src/parrot/clients/google/client.py#GoogleGenAIClient._build_thinking_config, sym:packages/ai-parrot-client-google/src/parrot/clients/google/client.py#GoogleGenAIClient.ask_to_image, sym:packages/ai-parrot/tests/clients/test_google_computer_use.py#TestZeroThinkingBudgetRejection.test_thinking_off_disables_for_normal_model, sym:packages/ai-parrot/tests/clients/test_google_computer_use.py#TestZeroThinkingBudgetRejection.test_thinking_off_omits_config_for_rejecting_model
- `blast-radius` [advisory]; waived_by: not recorded; participants: adr:spec:google-thinking-budget-policy#flash-lite-thinking-off-uses-minimal@1; scope: sym:packages/ai-parrot-client-google/src/parrot/clients/google/client.py#GoogleGenAIClient._invoke_thinking_config; message: sym:packages/ai-parrot-client-google/src/parrot/clients/google/client.py#GoogleGenAIClient._invoke_thinking_config impacts 4 dependent(s): sym:packages/ai-parrot-client-google/src/parrot/clients/google/client.py#GoogleGenAIClient._invoke_with_request_tools, sym:packages/ai-parrot-client-google/src/parrot/clients/google/client.py#GoogleGenAIClient.invoke, sym:packages/ai-parrot/tests/clients/test_google_computer_use.py#TestZeroThinkingBudgetRejection.test_invoke_thinking_config_skips_rejecting_model, sym:tests/clients/test_invoke_max_tokens.py#TestGoogleInvokeThinkingBudget.test_thinking_config_selection

Diagnostics:
- none

Coverage:
- Subsystems: bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, skills, tools
- Unmapped tags: gemini, google, latency, thinking-budget
- Targets resolved: 3/3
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
    "targets_resolved": 3,
    "targets_total": 3,
    "unmapped_tags": [
      "gemini",
      "google",
      "latency",
      "thinking-budget"
    ]
  },
  "diagnostics": [],
  "evaluation_digest": "sha256:e61909807a5e96ba25c9418d76bbcd2d574be65ce7578ef8073e7b100d4aee73",
  "exit_code": 0,
  "findings": [
    {
      "blocking": false,
      "fingerprint": "sha256:21f5755d0794170b34f9796b47dd2b4fb6dfe4d22ea7512ce88da6609aef1230",
      "kind": "blast-radius",
      "message": "sym:packages/ai-parrot-client-google/src/parrot/clients/google/client.py#GoogleGenAIClient._build_thinking_config impacts 3 dependent(s): sym:packages/ai-parrot-client-google/src/parrot/clients/google/client.py#GoogleGenAIClient._ask_stream_with_request_tools, sym:packages/ai-parrot-client-google/src/parrot/clients/google/client.py#GoogleGenAIClient._ask_with_request_tools, sym:packages/ai-parrot-client-google/src/parrot/clients/google/client.py#GoogleGenAIClient.ask",
      "participants": [
        {
          "decision_id": "adr:spec:google-thinking-budget-policy#bounded-default-thinking-budget-8192",
          "revision": 1
        }
      ],
      "rule_version": 1,
      "scope": [
        "sym:packages/ai-parrot-client-google/src/parrot/clients/google/client.py#GoogleGenAIClient._build_thinking_config"
      ],
      "waived_by": null
    },
    {
      "blocking": false,
      "fingerprint": "sha256:3f814cccbe51cb2aa93a62df9c21e4f8faba58d507b6da4eb32a25ea3555f36f",
      "kind": "blast-radius",
      "message": "sym:packages/ai-parrot-client-google/src/parrot/clients/google/client.py#GoogleGenAIClient._invoke_thinking_config impacts 4 dependent(s): sym:packages/ai-parrot-client-google/src/parrot/clients/google/client.py#GoogleGenAIClient._invoke_with_request_tools, sym:packages/ai-parrot-client-google/src/parrot/clients/google/client.py#GoogleGenAIClient.invoke, sym:packages/ai-parrot/tests/clients/test_google_computer_use.py#TestZeroThinkingBudgetRejection.test_invoke_thinking_config_skips_rejecting_model, sym:tests/clients/test_invoke_max_tokens.py#TestGoogleInvokeThinkingBudget.test_thinking_config_selection",
      "participants": [
        {
          "decision_id": "adr:spec:google-thinking-budget-policy#flash-unstructured-invoke-disables-thinking",
          "revision": 1
        }
      ],
      "rule_version": 1,
      "scope": [
        "sym:packages/ai-parrot-client-google/src/parrot/clients/google/client.py#GoogleGenAIClient._invoke_thinking_config"
      ],
      "waived_by": null
    },
    {
      "blocking": false,
      "fingerprint": "sha256:71b21de301998e5624b4ee9193b841795c690dc481d21eaa98e187dbd46386ca",
      "kind": "blast-radius",
      "message": "sym:packages/ai-parrot-client-google/src/parrot/clients/google/client.py#GoogleGenAIClient._thinking_off impacts 6 dependent(s): sym:packages/ai-parrot-client-google/src/parrot/clients/google/client.py#GoogleGenAIClient._ask_stream_with_request_tools, sym:packages/ai-parrot-client-google/src/parrot/clients/google/client.py#GoogleGenAIClient._ask_with_request_tools, sym:packages/ai-parrot-client-google/src/parrot/clients/google/client.py#GoogleGenAIClient._build_thinking_config, sym:packages/ai-parrot-client-google/src/parrot/clients/google/client.py#GoogleGenAIClient.ask_to_image, sym:packages/ai-parrot/tests/clients/test_google_computer_use.py#TestZeroThinkingBudgetRejection.test_thinking_off_disables_for_normal_model, sym:packages/ai-parrot/tests/clients/test_google_computer_use.py#TestZeroThinkingBudgetRejection.test_thinking_off_omits_config_for_rejecting_model",
      "participants": [
        {
          "decision_id": "adr:spec:google-thinking-budget-policy#flash-lite-thinking-off-uses-minimal",
          "revision": 1
        }
      ],
      "rule_version": 1,
      "scope": [
        "sym:packages/ai-parrot-client-google/src/parrot/clients/google/client.py#GoogleGenAIClient._thinking_off"
      ],
      "waived_by": null
    },
    {
      "blocking": false,
      "fingerprint": "sha256:b3a41acba39308f34e0f2444a658a19719deb528258924328a82dcac9756774f",
      "kind": "blast-radius",
      "message": "sym:packages/ai-parrot-client-google/src/parrot/clients/google/client.py#GoogleGenAIClient._invoke_thinking_config impacts 4 dependent(s): sym:packages/ai-parrot-client-google/src/parrot/clients/google/client.py#GoogleGenAIClient._invoke_with_request_tools, sym:packages/ai-parrot-client-google/src/parrot/clients/google/client.py#GoogleGenAIClient.invoke, sym:packages/ai-parrot/tests/clients/test_google_computer_use.py#TestZeroThinkingBudgetRejection.test_invoke_thinking_config_skips_rejecting_model, sym:tests/clients/test_invoke_max_tokens.py#TestGoogleInvokeThinkingBudget.test_thinking_config_selection",
      "participants": [
        {
          "decision_id": "adr:spec:google-thinking-budget-policy#flash-lite-thinking-off-uses-minimal",
          "revision": 1
        }
      ],
      "rule_version": 1,
      "scope": [
        "sym:packages/ai-parrot-client-google/src/parrot/clients/google/client.py#GoogleGenAIClient._invoke_thinking_config"
      ],
      "waived_by": null
    }
  ],
  "input_digest": "sha256:f2dd5162f5a29c50d78e2de2ee60db952c1be6e6591d0c5c7b211c685fe4e091",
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
    "structural_revision": "sha256:cdbab671b91e961712e50a3f081460387a4d106c765db8057de65dd1284151aa",
    "taxonomy_digest": "27e82ce95be2f39f18b60533117a3fe30f38b4a95c87fb24c1911ecf4d2e4bda"
  },
  "status": "pass"
}
```

## 8. Open Questions

- [x] What should `_thinking_off()` / `_invoke_thinking_config()` return for `gemini-3.5-flash-lite` (which rejects `thinking_budget=0`)? — *Resolved by Jesus Lara (2026-12-11)*: `ThinkingConfig(thinking_level=ThinkingLevel.MINIMAL, ...)` (verified live at 0.40s TTFT, 0 thought tokens).
- [x] What default `thinking_budget` cap should apply on Gemini 2.5/3.x when `use_thinking=True` or `computer_use=True` has no explicit budget or level? — *Resolved by Jesus Lara (2026-12-11)*: `8192` tokens (`_default_thinking_budget = 8192`, matching existing `_requires_thinking` budget).
- [x] Should `invoke(structured=False)` on Flash models disable/minimize thinking by default? — *Resolved by Jesus Lara (2026-12-11)*: Yes — match `ask()` via `_thinking_off()` and update `tests/clients/test_invoke_max_tokens.py:650`.
- [x] Should `GeminiOpenAICompatClient` (`openai_compat.py`) be included in this spec? — *Resolved by Jesus Lara (2026-12-11)*: No — scope strictly to `GoogleGenAIClient` (`client.py`); defer `openai_compat.py`.

---

## 9. Design Research Cross-Check

> Independent design opinion from the `codex` seat over the **accepted exploration doc** (never over this spec). Model: `none` · Status: skipped (direct feature request — no prior accepted brainstorm/proposal) · Transcript: none

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

Summary: **0** confirmed · **0** rejected · **0** escalated.

---

## 10. Documentation

- **Policy**: `required`
- **Pages**:
  - `wiki/clients/google-thinking-policy.md` — create: guide documenting `GoogleGenAIClient` reasoning controls (`thinking_budget`, `thinking_level`, `use_thinking`, `_default_thinking_budget`), the per-model policy matrix across Gemini 2.5 / 3.5 / 3.6 / 3.8 / 4.x, `gemini-3.5-flash-lite`'s `MINIMAL` behavior, and `gemini-3.8-flash`'s server-side thinking floor.
- **API modules**:
  - `parrot.clients.google.client`

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-11 | Jesus Lara | Initial specification for FEAT-1012 |
