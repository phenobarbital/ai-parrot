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
An external review flagged that Gemini 3.5 Flash turns can spend multiple seconds reasoning on every round when no bounded thinking budget is set. Verification of `GoogleGenAIClient` (`packages/ai-parrot-client-google/src/parrot/clients/google/client.py`) and live TTFT benchmarking on 2026-12-11 confirmed that while default `ask()` / `ask_stream()` on `gemini-3.5-flash` (auto-routed to `gemini-3.6-flash`) already passes `thinking_budget=0`, five concrete paths leave Gemini 2.5/3.x Flash models with an unbounded reasoning budget on every turn:

1. `use_thinking=True` and `computer_use=True` in `_build_thinking_config()` emit `ThinkingConfig(include_thoughts=True)` with no `thinking_budget` cap (~4.14s TTFT, ~412–745 thought tokens per turn on `gemini-3.6-flash`).
2. `GoogleGenAIClient` exposes `thinking_level` and `use_thinking`, but provides no `thinking_budget` parameter on `__init__`, `ask`, `ask_stream`, or `invoke` for callers that need explicit token caps on Gemini 2.5/3.x.
3. `gemini-3.5-flash-lite` rejects `thinking_budget=0` with HTTP `400 INVALID_ARGUMENT`, so `_thinking_off()` and `_invoke_thinking_config()` currently return `None` (unbounded provider default). Live benchmarking on 2026-12-11 verified `ThinkingConfig(thinking_level=ThinkingLevel.MINIMAL)` returns `200 OK` with `0.40s` TTFT and `0` thought tokens.
4. `invoke(structured=False)` on Flash models (including `gemini-3.5-flash` / `gemini-3.6-flash` and phase 1 of two-call tool invocations) returns `None` from `_invoke_thinking_config()`, incurring ~4.51s TTFT and ~470–674 thought tokens per round.
5. `resume()` and `question()` construct `GenerateContentConfig` without calling `_build_thinking_config()`, leaving every resumed HITL multi-turn round and stateless `question()` call unbounded. Additionally, the three structured-output reformat sites inline `if not self._rejects_zero_thinking_budget(...)` instead of delegating to `_thinking_off()`.

### Goals
- Expose an optional `thinking_budget: Optional[int] = None` parameter on `GoogleGenAIClient` (`__init__`, `ask`, `ask_stream`, `invoke`, `_build_thinking_config`, `_invoke_thinking_config`) with strict validation (non-negative integer; rejected on Gemini 4.x models, which must only use `thinking_level`; rejected when `0` is explicitly passed to a model in `_rejects_zero_thinking_budget`).
- Bound `use_thinking=True` and `computer_use=True` in `_build_thinking_config()` for Gemini 2.5/3.x models using the effective `thinking_budget` or class default `_default_thinking_budget: int = 8192` when no `thinking_level` is specified.
- Update `_thinking_off()` so models that reject `thinking_budget=0` but accept `ThinkingLevel.MINIMAL` (`gemini-3.5-flash-lite`) receive `ThinkingConfig(thinking_level=ThinkingLevel.MINIMAL, **kwargs)` instead of `None`, while thinking-only Pro/computer-use models (`_requires_thinking`) continue to return `None`.
- Align `_invoke_thinking_config()` for Flash models so both `structured=True` and `structured=False` disable/minimize thinking via `_thinking_off()` unless the caller explicitly provides `thinking_budget` or `thinking_level`.
- Route `resume()`, `question()`, and the three reformat call sites through `_build_thinking_config()` / `_thinking_off()` so no `GoogleGenAIClient` text/tool call path silently omits thinking configuration.

### Non-Goals (explicitly out of scope)
- Modifying Gemini 4.x `thinking_level` policy in `GeminiClient` (`packages/ai-parrot-client-google/src/parrot/clients/google/gemini4.py`) — Gemini 4.x already rejects `thinking_budget` and enforces per-model `thinking_level`.
- Changing `gemini-3.8-flash` API behavior (live probe showed `gemini-3.8-flash` rejects `MINIMAL` with 400 and ignores `budget=0` server-side; changing default model selection is out of scope).
- Adding new client packages or modifying `AbstractClient` (`packages/ai-parrot/src/parrot/clients/base.py`).
- Deferred: Default `reasoning_effort` policy in `GeminiOpenAICompatClient` (`packages/ai-parrot-client-google/src/parrot/clients/google/openai_compat.py`) — `GoogleCompatCodeDispatcher` already sets `reasoning_effort` per seat; revisit if direct `google-compat` callers report unbounded reasoning latency.
