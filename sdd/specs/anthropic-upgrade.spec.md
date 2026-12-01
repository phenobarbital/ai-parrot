---
type: feature
base_branch: dev
projects: [ai-parrot]
tags: [anthropic, claude, llm-clients, fable-5-2, refusal-handling]
docs:
  policy: required
  pages: [wiki/clients/anthropic-client.md]
  api_modules: [parrot.clients.anthropic.client, parrot.clients.anthropic.models]
---

# Feature Specification: Anthropic SDK upgrade and Claude Fable 5.2 in AnthropicClient

**Feature ID**: FEAT-911
**Date**: 2026-11-30
**Author**: Jesus Lara
**Status**: approved
**Target version**: next release

---

## 1. Motivation & Business Requirements

### Problem Statement

`AnthropicClient` (`ai-parrot-client-anthropic`) does not know Claude Fable 5.2
(`claude-fable-5-2`), Anthropic's most capable generally available model, and the
pinned SDK predates it.

Evaluation of the current state (2026-11-30, base `227ca41b13`):

| Item | Declared | Locked / installed | Latest on PyPI | Verdict |
|---|---|---|---|---|
| `anthropic[aiohttp,aws]` | `>=2.3.0,<3.0.0` | 2.6.0 | 2.14.0 (2026-11-24) | **Upgrade.** 2.7.0 added `claude-fable-5-2`; 2.7–2.14 are additive (no `BREAKING CHANGES` entry in the changelog). |
| `claude-agent-sdk` | `>=0.2.174` | 0.2.179 | 0.2.189 (2026-11-25) | **Refresh the lock**, floor unchanged. |

The client is already on SDK 2.x / API version `2026-10-21`, so there is no major-version
migration. Three 2.7–2.14 changes are behavioural and worth knowing (see §7): failed aiohttp
connections are no longer reported as timeouts (2.10.0), `proxy=` now wins over proxy
environment variables (2.14.0), and Bedrock sends `user_profile_id` in the body (2.12.0).

Beyond the version bump, adding Fable 5.2 exposes four gaps in the client:

1. **No refusal handling.** Fable 5.2 can decline a request with HTTP 200 and
   `stop_reason: "refusal"` (empty content, `stop_details` carrying a category). Today that
   comes back from `ask()` / `invoke()` / `ask_stream()` as a silent empty answer.
2. **`betas` is sent to an endpoint that does not accept it.** `ask(context_1m=True)` puts
   `betas` into the payload and calls the stable `client.messages.create()`, whose signature has
   no `betas` parameter (verified on 2.6.0) — the call raises `TypeError`. Server-side refusal
   fallbacks need the same beta routing, so both are fixed by one dispatch change.
3. **Model guards miss Bedrock-shaped ids.** `_REJECTS_THINKING_DISABLED_PATTERN` is anchored
   on `^claude-`, but on the `bedrock` backend the payload model is already translated
   (`global.anthropic.claude-fable-5-1`), so the guard never fires there.
4. **Context windows are under-reported.** `MODEL_WINDOWS` maps every `claude-` model to
   200K, while Fable 5.2 and the rest of the current Claude family have a 1M window.

### Goals

- Raise the `anthropic` floor to the first release that knows Fable 5.2 and refresh
  `uv.lock` to the latest 2.x for `anthropic` and `claude-agent-sdk`.
- `ClaudeModel.FABLE_5_2` exists and Fable 5.2 is wired wherever Fable 5.1 is: Bedrock
  translation, dev-loop catalog, cost pricing, token audit.
- A refused response is never silent: it is flagged on the returned `AIMessage`, and raises a
  typed error where a parsed result was promised.
- An **opt-in** constructor option enables Anthropic's server-side refusal fallbacks on the
  direct backend. Off by default — existing calls keep the endpoint they use today.
- Payloads carrying `betas` reach the beta Messages endpoint (fixes `context_1m=True`).
- Model-capability guards also match Bedrock-shaped model ids, and a fixed thinking budget is
  rewritten to adaptive thinking for models that reject it.
- `MODEL_WINDOWS` reports 1M for every current 1M-context Claude model.
- `AnthropicClient._fallback_model` is a valid model id (`claude-sonnet-4-5`), so the
  capacity-error retry can succeed instead of failing on an unknown model.

### Non-Goals (explicitly out of scope)

- Changing `_default_model` or `_lightweight_model`, or choosing a *different* fallback model.
  `_fallback_model` only has its id corrected (`claude-sonnet-4.5` → `claude-sonnet-4-5`); the
  fallback stays Sonnet 4.5.
- Claude Mythos 5.2 (`claude-mythos-5-2`, verified organizations only).
- Refusal fallbacks on the `bedrock` / `aws` backends (the server-side parameter is not
  available on Bedrock; the SDK's client-side `BetaRefusalFallbackMiddleware` is a separate
  design) and on Message Batches (the API rejects `fallbacks` there).
- `output_config.effort`, fast mode (`speed`), `thinking.display`, task budgets — no public
  parameter is added for them.
- `ClaudeAgentClient` (`claude_agent.py`): it takes the model id as a string, so Fable 5.2
  already works there; only the lock refresh touches `claude-agent-sdk`.
- Window resolution for Bedrock-shaped ids in `resolve_window()` (they match no prefix today
  and keep falling back to `FALLBACK_WINDOW`).
- Lifting the 21,333 non-streaming `max_tokens` ceiling (`client.py:131`).

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:8626e5f03cba742f0f5a10eb276133808527f21a189fea9ba460ac0e67f0b50e evaluation_digest=sha256:51ed670584da1a8a919082a32df7846051d9b88ca84e8ea10a2933fa35e3db1d rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

Seven small changes, all inside existing files plus three new test files and one wiki page.

**Dependency.** `anthropic[aiohttp,aws]>=2.7.0,<3.0.0`; `uv.lock` moves `anthropic` to 2.14.x
and `claude-agent-sdk` to 0.2.189 with a package-scoped relock.

**Model wiring.** `ClaudeModel.FABLE_5_2 = "claude-fable-5-2"` and one new entry next to each
existing Fable 5.1 entry. Bedrock: base id `anthropic.claude-fable-5-2`, default region prefix
`global` (the Bedrock model table lists `global` and `us` only). Pricing: $8 / $40 per MTok,
cache read $0.20, 5-minute cache write $10, 1-hour cache write $16.

**Request shape for Fable 5.2.** The client already never sends `tool_choice`, a prefill, or
a `thinking` block of its own, and `_sanitize_payload_for_model()` already strips sampling
parameters, so a plain Fable 5.2 call is valid today. The guard changes are for caller-supplied
batch params and for Bedrock-shaped ids: guards use `search` on `(?:^|\.)claude-…` instead of a
`^claude-` match, and `thinking={"type": "enabled", "budget_tokens": N}` is rewritten to
`{"type": "adaptive"}` (keeping `display`) on models that removed budgets.

**Dispatch.** `_sdk_create()` / `_sdk_stream()` choose the Messages resource per payload: the
beta resource (`client.beta.messages`) when the sanitized payload carries `betas` or
`fallbacks`, the stable resource otherwise. When the active SDK client has no `beta` namespace,
those two keys are dropped with a warning and the stable resource is used. `batch_ask(context_1m=True)`
moves `betas` out of each request's `params` (where it is invalid) to the top-level
`betas=` of `client.beta.messages.batches.create()`.

**Refusals.** A new `ResponseRefusedError(InvokeError)` in `parrot/exceptions.py`.
`AnthropicClient._refusal_details()` reads `stop_reason` / `stop_details` from a response.

| Call | On `stop_reason == "refusal"` |
|---|---|
| `ask()` without `structured_output` | returns the `AIMessage` (`stop_reason="refusal"`), `metadata["refusal"] = {"category", "explanation"}`, one `WARNING` log |
| `ask()` with `structured_output` | raises `ResponseRefusedError` (same place a truncated response raises today) |
| `invoke()` | raises `ResponseRefusedError` |
| `ask_stream()` | no token-limit retry; the final `AIMessage` carries the same `metadata["refusal"]`; one `WARNING` log |

**Opt-in fallbacks.** `AnthropicClient(refusal_fallbacks=...)` accepts `None` (default, off),
`"default"` (Anthropic routes by refusal category) or a sequence of model ids / `ClaudeModel`
members. When set, on the `direct` backend, and for a model in
`REFUSAL_FALLBACK_MODEL_PREFIXES`, the payload gains `fallbacks` and the beta flag
`server-side-fallback-2026-07-01`, which the dispatch change routes to the beta endpoint. When
a fallback model served the turn, `metadata["refusal_fallback"]` records `from` / `to` and
`AIMessage.model` is the model that answered. On any other backend the option is ignored with
one warning at construction.

**Context windows.** Nine longer prefixes at 1,000,000 are added to `MODEL_WINDOWS`; the
existing `"claude-": 200_000` entry stays as the fallback for Haiku 4.5 and older models
(longest prefix wins, `budget.py:57`).

### Component Diagram
```
ask / ask_stream / invoke / batch_ask
        │ payload
        ▼
_apply_refusal_fallbacks ──(opt-in, direct backend, eligible model)──→ +fallbacks, +betas
        │
        ▼
_sanitize_payload_for_model ──→ drop sampling · drop thinking disabled · budget → adaptive
        │
        ▼
_messages_resource ──┬─ betas/fallbacks present + client.beta ──→ client.beta.messages
                     └─ otherwise ───────────────────────────────→ client.messages
        │ response
        ▼
_refusal_details ──→ AIMessage.metadata["refusal"]  |  ResponseRefusedError
_fallback_details ─→ AIMessage.metadata["refusal_fallback"]
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `AnthropicClient` | modifies | guards, dispatch, refusal handling, new constructor kwarg |
| `ClaudeModel` | extends | one new member |
| `parrot.exceptions.InvokeError` | extends | new `ResponseRefusedError` subclass |
| `parrot.clients.amazon.models` | extends | three data entries for Fable 5.2 |
| `parrot.flows.dev_loop.catalog` | extends | `claude-code` backend model list |
| `parrot.observability.cost` pricing | extends | `anthropic.json` entry |
| `parrot.memory.compaction.budget.MODEL_WINDOWS` | modifies | 1M prefixes; budgets grow for those models |
| `AbstractClient` (`clients/base.py`) | none | **not modified** |

### Data Models
```python
# AIMessage.metadata additions (plain dict entries, no new Pydantic model)
metadata["refusal"] = {"category": Optional[str], "explanation": Optional[str]}
metadata["refusal_fallback"] = {"from": str, "to": str}
```

### New Public Interfaces
```python
class ResponseRefusedError(InvokeError): ...          # parrot.exceptions

class ClaudeModel(Enum):
    FABLE_5_2 = "claude-fable-5-2"

AnthropicClient(..., refusal_fallbacks: Union[None, Literal["default"], Sequence[Union[str, ClaudeModel]]] = None)
```

---

## 3. Module Breakdown

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1: Dependency upgrade | no | version strings fixed below | needs a lockfile relock run by an operator shell, not a writer |
| M2: Fable 5.2 model wiring | yes | every new literal and its neighbour line is fixed in §6 Edit Sites | — |
| M3: Model-capability guards | yes | patterns, the rewrite rule and the corrected `_fallback_model` literal are fixed below | — |
| M4: Beta-aware dispatch | yes | routing rule and fallback-to-stable rule fixed below | — |
| M5: Refusal surfacing | yes | error class, metadata keys and per-call behaviour table fixed in §2 | — |
| M6: Opt-in refusal fallbacks | yes | kwarg type, beta flag, eligibility prefixes fixed below | — |
| M7: 1M context windows | yes | the nine prefixes are fixed below | — |
| M8: Documentation | yes | page path and content outline fixed in §10 | — |

### Module 1: Dependency upgrade
- **Path**: `packages/ai-parrot-client-anthropic/pyproject.toml`, `uv.lock`
- **Responsibility**: Raise the `anthropic` floor to `>=2.7.0,<3.0.0` and update the comment
  above it; relock only `anthropic` and `claude-agent-sdk`
  (`uv lock --upgrade-package anthropic --upgrade-package claude-agent-sdk`). The
  `claude-agent-sdk>=0.2.174` floor does not change. No package `version =` bump (the release
  flow owns versions).
- **Depends on**: nothing
- **Interface Skeleton**:
  ```toml
  # packages/ai-parrot-client-anthropic/pyproject.toml  (modifies :19)
  # 2.x = API version 2026-10-21 (no temperature/top_p/top_k; Bedrock
  # backend needs Claude 4.7+). 2.7.0 is the first release whose model
  # types include claude-fable-5-2. See AnthropicClient._sanitize_payload_for_model.
  "anthropic[aiohttp,aws]>=2.7.0,<3.0.0",
  ```

### Module 2: Fable 5.2 model wiring
- **Path**: `packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/models.py`,
  `packages/ai-parrot-client-amazon/src/parrot/clients/amazon/models.py`,
  `packages/ai-parrot/src/parrot/flows/dev_loop/catalog.py`,
  `packages/ai-parrot/src/parrot/observability/cost/pricing/anthropic.json`,
  `scripts/sdd/token_audit.py`
- **Responsibility**: Add Fable 5.2 next to every Fable 5.1 entry. `FABLE_5_1`'s trailing
  comment becomes `# Fable 5.1`; the new member takes `# latest Fable (5.2)`.
  `anthropic.json` `last_updated` becomes the implementation date.
- **Depends on**: nothing
- **Interface Skeleton**:
  ```python
  # parrot/clients/anthropic/models.py  (modifies :13)
  class ClaudeModel(Enum):  # verified: models.py:4
      FABLE_5_2 = "claude-fable-5-2"  # latest Fable (5.2)
      FABLE_5_1 = "claude-fable-5-1"  # Fable 5.1

  # parrot/clients/amazon/models.py
  REQUIRES_REGION_PREFIX["claude-fable-5-2"] = "global"                  # next to :78
  # public → Bedrock id map entry                                        # next to :121
  "claude-fable-5-2": "anthropic.claude-fable-5-2",
  CLAUDE_FABLE_5_2 = "claude-fable-5-2"                                  # enum member, next to :383

  # parrot/flows/dev_loop/catalog.py — claude-code backend `models=(…)`   # insert before :248
  "claude-fable-5-2",

  # scripts/sdd/token_audit.py PRICES                                    # next to :65
  "claude-fable-5-2": (8.00, 40.00, 10.00, 16.00, 0.20),
  ```
  ```json
  "claude-fable-5-2": {
    "input_per_1m": 8.0,
    "output_per_1m": 40.0,
    "cached_input_per_1m": 0.2,
    "cache_creation_per_1m": 10.0
  }
  ```

### Module 3: Model-capability guards
- **Path**: `packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py`
- **Responsibility**: Make the guards match Bedrock-shaped ids and rewrite a fixed thinking
  budget to adaptive thinking where budgets were removed. Update the two docstrings that say
  "Fable 5/5.1" to "Fable 5/5.1/5.2". Correct the `_fallback_model` class attribute from the
  invalid `claude-sonnet-4.5` to `claude-sonnet-4-5` (one-literal change; the retry logic at
  `client.py:620-627` and `AbstractClient._should_use_fallback` are not touched).
- **Depends on**: nothing
- **Interface Skeleton**:
  ```python
  # client.py  (modifies :108, :332-345, :347-385)
  _fallback_model: str = "claude-sonnet-4-5"            # verified: client.py:108 (was "claude-sonnet-4.5")

  _REJECTS_THINKING_DISABLED_PATTERN = re.compile(      # verified: client.py:332
      r"(?:^|\.)claude-(?:fable-|mythos-|opus-5-5|sonnet-5-5)"
  )
  _REJECTS_THINKING_BUDGET_PATTERN = re.compile(
      r"(?:^|\.)claude-(?:fable-|mythos-|opus-5|opus-4-[78]|sonnet-5|haiku-5)"
  )

  @classmethod
  def _rejects_explicit_thinking_disabled(cls, model) -> bool:   # verified: client.py:337
      """Unchanged contract; now uses ``.search`` so ``global.anthropic.claude-fable-5-2`` matches."""

  @classmethod
  def _rejects_thinking_budget(cls, model) -> bool:
      """Whether ``thinking={"type": "enabled", "budget_tokens": N}`` returns a 400.

      True for Fable/Mythos 5.x, Opus 5.5/5/4.8/4.7, Sonnet 5.5/5 and Haiku 5.5,
      in public or Bedrock-shaped form. False for Opus 4.6, Sonnet 4.6, Haiku 4.5 and older.
      """

  def _sanitize_payload_for_model(self, payload: dict) -> dict:  # verified: client.py:347
      """Existing behaviour, plus: when ``_rejects_thinking_budget(model)`` and ``thinking``
      is ``{"type": "enabled", ...}``, replace it with ``{"type": "adaptive"}``, carrying
      over ``display`` when present, and log at DEBUG. Mutates and returns ``payload``."""
  ```

### Module 4: Beta-aware dispatch
- **Path**: `packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py`
- **Responsibility**: Route payloads that carry `betas` or `fallbacks` to the beta Messages
  resource; fix `batch_ask(context_1m=True)`.
- **Depends on**: Module 3 (same function region; `_sdk_create` calls the sanitizer)
- **Interface Skeleton**:
  ```python
  # client.py  (modifies :387-393, :1232-1250)
  BETA_PAYLOAD_KEYS: tuple = ("betas", "fallbacks")

  def _messages_resource(self, payload: dict):
      """Return the SDK Messages resource for an already-sanitized ``payload``.

      ``self.client.beta.messages`` when the payload has a truthy ``betas`` or ``fallbacks``
      and ``getattr(self.client, "beta", None)`` is not None. Otherwise pops both keys from
      ``payload`` (logging one WARNING naming the dropped keys when any was present) and
      returns ``self.client.messages``.
      """

  async def _sdk_create(self, payload: dict):   # verified: client.py:387
      """Sanitize, pick the resource with ``_messages_resource``, then ``create(**payload)``."""

  def _sdk_stream(self, payload: dict):         # verified: client.py:391
      """Sanitize, pick the resource with ``_messages_resource``, then ``stream(**payload)``."""

  async def batch_ask(self, requests: List[BatchRequest], context_1m: bool = False) -> List[AIMessage]:  # verified: client.py:1232
      """Unchanged signature. ``params`` never contain ``betas``. With ``context_1m`` and a
      client that has ``beta``: ``self.client.beta.messages.batches.create(betas=[...], requests=[...])``;
      otherwise the existing ``self.client.messages.batches.create(requests=[...])``."""
  ```

### Module 5: Refusal surfacing
- **Path**: `packages/ai-parrot/src/parrot/exceptions.py`,
  `packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py`
- **Responsibility**: Typed error plus detection in `ask()`, `invoke()` and `ask_stream()`
  following the table in §2.
- **Depends on**: Module 4 (shared file `client.py`)
- **Interface Skeleton**:
  ```python
  # parrot/exceptions.py  (new class after TruncatedResponseError, :88)
  class ResponseRefusedError(InvokeError):  # InvokeError verified: exceptions.py:61
      """Raised when the provider declined the request (``stop_reason == "refusal"``).

      Attributes:
          category: Provider refusal category (e.g. ``"cyber"``, ``"bio"``), or ``None``.
          explanation: Provider explanation text, or ``None``.
          model: Model identifier used for the call, or ``None``.
      """
      def __init__(self, message: str, *args, category: Optional[str] = None,
                   explanation: Optional[str] = None, model: Optional[str] = None, **kwargs) -> None: ...

  # client.py
  REFUSAL_STOP_REASON: str = "refusal"

  @staticmethod
  def _refusal_details(response: Any) -> Optional[Dict[str, Optional[str]]]:
      """``{"category", "explanation"}`` when ``response`` (SDK message object or its
      ``model_dump()`` dict) has ``stop_reason == "refusal"``; ``None`` otherwise.
      ``stop_details`` may be absent or ``None`` — both keys are then ``None``."""

  def _raise_if_refused(self, response: Any, *, model: Optional[str] = None) -> None:
      """Raise ``ResponseRefusedError`` when ``_refusal_details(response)`` is not None."""
  ```
  Call sites: `ask()` immediately before `self._raise_if_truncated(result.get("stop_reason"))`
  (`client.py:754`, structured path) and after `AIMessageFactory.from_claude(...)` (metadata,
  non-structured path); `invoke()` right after `response = await self._sdk_create(kwargs)`
  (`client.py:2075`); `ask_stream()` next to `if stop_reason == "max_tokens":` (`client.py:1114`)
  and where the final `AIMessage` is built (`client.py:1186-1196`).

### Module 6: Opt-in refusal fallbacks
- **Path**: `packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py`
- **Responsibility**: Constructor option, payload decoration, served-by metadata.
- **Depends on**: Module 4 (beta routing), Module 5 (refusal detection, shared file)
- **Interface Skeleton**:
  ```python
  # client.py  (modifies __init__ :133-145, _sdk_create/_sdk_stream)
  REFUSAL_FALLBACK_BETA: str = "server-side-fallback-2026-07-01"
  REFUSAL_FALLBACK_MODEL_PREFIXES: tuple = (
      "claude-fable-5", "claude-mythos-5", "claude-opus-5", "claude-sonnet-5-5",
  )

  def __init__(self, ..., region_prefix: Optional[str] = None,          # verified: client.py:144
               refusal_fallbacks: Union[None, Literal["default"], Sequence[Union[str, ClaudeModel]]] = None,
               **kwargs):
      """``refusal_fallbacks``: ``None`` disables (default). ``"default"`` lets Anthropic pick
      the fallback by refusal category. A sequence names fallback models in order. Honoured on
      the ``direct`` backend only; on other backends it is ignored and one WARNING is logged."""

  def _apply_refusal_fallbacks(self, payload: dict) -> dict:
      """No-op unless ``self._refusal_fallbacks`` is set, ``self._backend_name == "direct"``,
      the payload model starts with one of ``REFUSAL_FALLBACK_MODEL_PREFIXES`` and the payload
      has no ``fallbacks`` yet. Otherwise sets ``payload["fallbacks"]`` to ``"default"`` or
      ``[{"model": "<id>"}, ...]`` and appends ``REFUSAL_FALLBACK_BETA`` to ``payload["betas"]``
      (created if missing, no duplicates). Called by ``_sdk_create`` / ``_sdk_stream`` before
      the sanitizer. Never called for batch params. Mutates and returns ``payload``."""

  @staticmethod
  def _fallback_details(response: Any) -> Optional[Dict[str, str]]:
      """``{"from": <model>, "to": <model>}`` from the last content block of type
      ``"fallback"`` in ``response`` (object or ``model_dump()`` dict); ``None`` when absent."""
  ```

### Module 7: 1M context windows
- **Path**: `packages/ai-parrot/src/parrot/memory/compaction/budget.py`
- **Responsibility**: Add 1M prefixes; keep `"claude-": 200_000`.
- **Depends on**: nothing
- **Interface Skeleton**:
  ```python
  # budget.py  (modifies MODEL_WINDOWS, :43-55)
  MODEL_WINDOWS: Dict[str, int] = {      # verified: budget.py:43
      "claude-": 200_000,                # verified: budget.py:44 — unchanged fallback
      "claude-fable-": 1_000_000,
      "claude-mythos-": 1_000_000,
      "claude-opus-5": 1_000_000,
      "claude-opus-4-6": 1_000_000,
      "claude-opus-4-7": 1_000_000,
      "claude-opus-4-8": 1_000_000,
      "claude-sonnet-5": 1_000_000,
      "claude-sonnet-4-6": 1_000_000,
      "claude-haiku-5": 1_000_000,
      ...                                # every non-Claude entry unchanged
  }
  ```

### Module 8: Documentation
- **Path**: `wiki/clients/anthropic-client.md`
- **Responsibility**: New page — see §10.
- **Depends on**: Modules 2, 5, 6 (documents their names)

---

## 4. Test Specification

### Unit Tests
| Test | Module | Description |
|---|---|---|
| `test_claude_model_exposes_fable_5_2` | M2 | `ClaudeModel.FABLE_5_2.value == "claude-fable-5-2"` |
| `test_bedrock_translate_fable_5_2` | M2 | `translate("claude-fable-5-2")` → `global.anthropic.claude-fable-5-2` |
| `test_fable_in_claude_code_backend_models` (extend) | M2 | `claude-fable-5-2` in the `claude-code` backend models |
| price coverage (extend `priced` list) | M2 | `("anthropic", "claude-fable-5-2")` resolves a cost |
| `test_thinking_disabled_guard_matches_bedrock_ids` | M3 | `global.anthropic.claude-fable-5-2` → True; `us.anthropic.claude-opus-4-8` → False |
| `test_rejects_thinking_budget` (parametrized) | M3 | True for fable-5-2, opus-5-5, opus-4-7, sonnet-5, haiku-5-5; False for opus-4-6, sonnet-4-6, haiku-4-5 |
| `test_sanitize_rewrites_budget_to_adaptive` | M3 | budget dropped, `display` kept, untouched on sonnet-4-6 |
| `test_fallback_model_is_a_valid_model_id` | M3 | `AnthropicClient._fallback_model == "claude-sonnet-4-5"`; the id is a key of the Bedrock public→Bedrock map and of `anthropic.json` pricing |
| `test_sdk_create_uses_stable_resource_by_default` | M4 | no `betas` → `client.messages.create` |
| `test_sdk_create_routes_betas_to_beta_resource` | M4 | `betas` present → `client.beta.messages.create(betas=…)` |
| `test_sdk_stream_routes_betas_to_beta_resource` | M4 | same for `stream` |
| `test_dispatch_drops_beta_keys_without_beta_namespace` | M4 | client without `beta` → keys popped, stable resource, warning logged |
| `test_batch_ask_context_1m_uses_beta_batches` | M4 | `betas` top-level, absent from every `params` |
| `test_refusal_details_from_object_and_dict` | M5 | both shapes; `stop_details=None` tolerated; non-refusal → `None` |
| `test_ask_refusal_sets_metadata` | M5 | `stop_reason="refusal"`, `metadata["refusal"]["category"]` |
| `test_ask_structured_refusal_raises` | M5 | `ResponseRefusedError` with `category` and `model` |
| `test_invoke_refusal_raises` | M5 | `ResponseRefusedError`, not a generic `InvokeError` wrap |
| `test_ask_stream_refusal_no_retry` | M5 | one request only; final `AIMessage` flagged |
| `test_fallbacks_off_by_default` | M6 | payload unchanged, stable resource |
| `test_fallbacks_default_mode` | M6 | `fallbacks == "default"`, beta flag present, beta resource |
| `test_fallbacks_model_list` | M6 | `[{"model": …}]`; `ClaudeModel` members normalised to strings |
| `test_fallbacks_skipped_for_ineligible_model` | M6 | `claude-haiku-5-5` → unchanged |
| `test_fallbacks_ignored_on_bedrock_backend` | M6 | warning at construction, payload unchanged |
| `test_fallback_served_metadata` | M6 | fallback block → `metadata["refusal_fallback"]`, `AIMessage.model` is the serving model |
| `test_resolve_window` (update + extend) | M7 | `claude-sonnet-5`, `claude-fable-5-2`, `claude-opus-4-6`, `claude-haiku-5-5` → 1_000_000; `claude-haiku-4-5`, `claude-sonnet-4-5` → 200_000 |
| `test_context_budget` (update `:19`) | M7 | `claude-sonnet-5` window is 1_000_000 |

### Integration Tests
| Test | Description |
|---|---|
| none new | Every new test mocks the SDK client; no network. `test_bedrock_live_matrix.py` is `real_llm` and is not part of the contract. |

### Validation Contract

tests:
- packages/ai-parrot/tests/test_claude_model_guards.py
- packages/ai-parrot/tests/models/test_bedrock_models.py
- packages/ai-parrot/tests/flows/dev_loop/test_catalog.py
- packages/ai-parrot/tests/flows/dev_flow/test_server_dev_model_plan.py
- packages/ai-parrot/tests/unit/memory/compaction/test_budget.py
- packages/ai-parrot/tests/unit/bots/test_context_budget.py
- packages/ai-parrot-client-anthropic/tests/unit/test_sdk_dispatch.py
- packages/ai-parrot-client-anthropic/tests/unit/test_refusal_handling.py
- packages/ai-parrot-client-anthropic/tests/unit/test_refusal_fallbacks.py
- packages/ai-parrot-client-anthropic/tests/unit/test_claude_multiround_usage.py
- packages/ai-parrot-client-anthropic/tests/unit/test_vision_parity.py
- tests/sdd_scripts/test_price_coverage.py
markers: none

### Test Data / Fixtures
```python
@pytest.fixture
def client():
    """AnthropicClient with a mocked SDK client — no network (same shape as
    packages/ai-parrot/tests/test_claude_model_guards.py:20)."""
    return AnthropicClient(api_key="test-key")

REFUSED = {
    "id": "msg_1", "type": "message", "role": "assistant", "model": "claude-fable-5-2",
    "content": [], "stop_reason": "refusal",
    "stop_details": {"type": "refusal", "category": "cyber", "explanation": "declined"},
    "usage": {"input_tokens": 10, "output_tokens": 0},
}
```

---

## 5. Acceptance Criteria

- [ ] `packages/ai-parrot-client-anthropic/pyproject.toml` declares `anthropic[aiohttp,aws]>=2.7.0,<3.0.0`.
- [ ] `uv.lock` resolves `anthropic` to 2.14.x and `claude-agent-sdk` to 0.2.189; `uv lock --check` passes; the lock diff touches only those two packages and their own dependency changes.
- [ ] `ClaudeModel.FABLE_5_2.value == "claude-fable-5-2"`.
- [ ] `parrot.clients.amazon.models.translate("claude-fable-5-2")` returns `global.anthropic.claude-fable-5-2`.
- [ ] `CostCalculator().cost_usd(provider="anthropic", model="claude-fable-5-2", input_tokens=1000, output_tokens=1000)` is not `None`.
- [ ] `claude-fable-5-2` is listed in the dev-loop `claude-code` backend models and in `scripts/sdd/token_audit.py` `PRICES`.
- [ ] `_rejects_explicit_thinking_disabled("global.anthropic.claude-fable-5-2")` is `True`.
- [ ] A payload with `thinking={"type": "enabled", "budget_tokens": 2048}` for `claude-fable-5-2` leaves the sanitizer as `thinking={"type": "adaptive"}`.
- [ ] `AnthropicClient._fallback_model == "claude-sonnet-4-5"`; the string `claude-sonnet-4.5` no longer appears in `packages/ai-parrot-client-anthropic/src/`.
- [ ] `ask(context_1m=True)` reaches `client.beta.messages.create` with `betas=["context-1m-2025-08-07"]` and no longer raises `TypeError`.
- [ ] A payload without `betas` / `fallbacks` still goes to `client.messages.create` / `client.messages.stream`.
- [ ] `ask()` on a refused response returns an `AIMessage` with `stop_reason == "refusal"` and `metadata["refusal"]`; with `structured_output` it raises `ResponseRefusedError`.
- [ ] `invoke()` on a refused response raises `ResponseRefusedError`.
- [ ] `ask_stream()` on a refused response makes exactly one request.
- [ ] With `refusal_fallbacks` unset, no request carries `fallbacks` or the `server-side-fallback-2026-07-01` beta flag.
- [ ] With `refusal_fallbacks="default"` on the direct backend and model `claude-fable-5-2`, the request carries `fallbacks="default"` and the beta flag, through `client.beta.messages`.
- [ ] `resolve_window("claude-fable-5-2") == 1_000_000` and `resolve_window("claude-haiku-4-5") == 200_000`.
- [ ] `parrot/clients/base.py` is not modified.
- [ ] Every file in the Validation Contract passes; `ruff check` passes on every changed file.
- [ ] `wiki/clients/anthropic-client.md` exists (`parrot sdd techwiki check`).
- [ ] No breaking change to an existing public signature (`refusal_fallbacks` is keyword-only by position after `region_prefix`, default `None`).

---

## 6. Codebase Contract

Verified against `227ca41b13` (origin/dev, 2026-11-30). SDK facts verified on the installed
`anthropic==2.6.0` unless noted.

### Verified Imports
```python
from parrot.clients.anthropic import AnthropicClient, ClaudeClient, ClaudeAgentClient, ClaudeModel
#   verified: packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/__init__.py:1-5
from parrot.exceptions import InvokeError, TruncatedResponseError   # verified: packages/ai-parrot/src/parrot/exceptions.py:61, :88
from ...exceptions import InvokeError       # how client.py imports it — verified: client.py:61
from .models import ClaudeModel             # verified: client.py:62
from parrot.memory.compaction import budget # MODEL_WINDOWS, resolve_window — verified: budget.py:43, :57
from parrot.clients.amazon.models import translate  # verified: used at backends.py:181
from parrot.observability.cost.calculator import CostCalculator  # verified: tests/sdd_scripts/test_price_coverage.py:60
# SDK (installed 2.6.0)
from anthropic import RateLimitError, APIStatusError          # verified: client.py:295
from anthropic import BetaRefusalFallbackMiddleware, BetaFallbackState  # exist; NOT used by this spec
from anthropic.types import RefusalStopDetails                # exists
from anthropic.types.beta import BetaFallbackBlock            # fields: from_ (alias "from"), to, trigger, type
```

### Existing Class Signatures
```python
# packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py
class AnthropicClient(AbstractClient):                       # line 90
    version: str = "2026-10-21"                              # line 95
    _default_model: str = "claude-sonnet-4-5"                # line 107
    _fallback_model: str = "claude-sonnet-4.5"               # line 108 — invalid id (dot); M3 corrects it to "claude-sonnet-4-5"
    _lightweight_model: str = "claude-haiku-4-5-20251001"    # line 109
    _default_max_tokens: int = 21333                         # line 131
    def __init__(self, api_key: str = None, base_url: str = "https://api.anthropic.com",
                 backend: AnthropicBackend = "direct", aws_access_key=None, aws_secret_key=None,
                 aws_session_token=None, aws_region=None, workspace_id=None, aws_profile=None,
                 region_prefix: Optional[str] = None, **kwargs):          # lines 133-146
    self._backend_name: str = backend                        # line 181  ("direct" | "bedrock" | "aws")
    def _resolve_model(self, model) -> str:                  # line 274
    SAMPLING_PARAMS: tuple = ("temperature", "top_p", "top_k")           # line 308
    @staticmethod
    def _model_str(model) -> str:                            # line 311
    _REJECTS_THINKING_DISABLED_PATTERN = re.compile(r"^claude-(?:fable-|opus-5-5|sonnet-5-5)")  # lines 332-334
    @classmethod
    def _rejects_explicit_thinking_disabled(cls, model) -> bool:         # line 337 (uses .match)
    def _sanitize_payload_for_model(self, payload: dict) -> dict:        # line 347
    async def _sdk_create(self, payload: dict):              # line 387 → self.client.messages.create(**…)
    def _sdk_stream(self, payload: dict):                    # line 391 → self.client.messages.stream(**…)
    async def ask(self, prompt, model=None, max_tokens=None, temperature=None, files=None,
                  system_prompt=None, history=None, structured_output=None, tools=None,
                  use_tools=None, deep_research=False, background=False, lazy_loading=False,
                  context_1m: bool = False) -> AIMessage:    # line 486 (no **kwargs)
    async def ask_stream(self, ...) -> AsyncIterator:        # line 910
    async def batch_ask(self, requests: List[BatchRequest], context_1m: bool = False) -> List[AIMessage]:  # line 1232
    async def invoke(self, ...) -> InvokeResult:             # line 2007
# _sdk_create call sites: 618, 630, 853, 1488, 1671, 1752, 1817, 1888, 1993, 2075; _sdk_stream: 1036

# packages/ai-parrot/src/parrot/exceptions.py
class InvokeError(ParrotError):                              # line 61
    def __init__(self, message: str, *args, original: Optional[Exception] = None, **kwargs) -> None:
class TruncatedResponseError(InvokeError):                   # line 88  (keyword attrs finish_reason, model)

# packages/ai-parrot/src/parrot/clients/base.py  (READ ONLY — do not modify)
    def _handle_invoke_error(self, exception: Exception) -> InvokeError:  # line 2343
    @staticmethod
    def _extract_finish_reason(response: Any) -> Any:        # line 2402
    def _raise_if_truncated(self, finish_reason: Any, *, model: Optional[str] = None) -> None:  # line 2439

# packages/ai-parrot/src/parrot/models/responses.py
class AIMessage:  stop_reason: Optional[str]  (:155)  finish_reason: Optional[str]  (:156)  metadata: Dict[str, Any]  (:195)
AIMessageFactory.from_claude(response: Dict[str, Any], ...) -> AIMessage   # line 619; sets stop_reason/finish_reason from response["stop_reason"] (:644-645)

# packages/ai-parrot/src/parrot/memory/compaction/budget.py
MODEL_WINDOWS: Dict[str, int] = {"claude-": 200_000, ...}    # line 43; longest prefix wins
def resolve_window(model: Optional[str]) -> int:             # line 57

# anthropic SDK 2.6.0
AsyncMessages.create(...)            # stable: NO `betas`, NO `fallbacks`, no **kwargs
AsyncMessages.stream(...)            # stable: NO `betas`
beta.AsyncMessages.create(...)       # has `betas` and `fallbacks`
beta.AsyncMessages.stream(...)       # has `betas` and `fallbacks`
beta.messages.batches.create(...)    # has top-level `betas` and `requests`; no `fallbacks`
Message / BetaMessage                # fields include stop_reason, stop_details, model, usage
StopReason = Literal['end_turn','max_tokens','stop_sequence','tool_use','pause_turn','refusal','model_context_window_exceeded']
```

### Integration Points
| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| `_messages_resource()` | `_sdk_create()` / `_sdk_stream()` | replaces the hard-coded `self.client.messages` | `client.py:389`, `:393` |
| `_apply_refusal_fallbacks()` | `_sdk_create()` / `_sdk_stream()` | called before the sanitizer | `client.py:387`, `:391` |
| `_raise_if_refused()` | `ask()` structured path | before `_raise_if_truncated` | `client.py:754` |
| `_raise_if_refused()` | `invoke()` | after the create call | `client.py:2075` |
| `_refusal_details()` | `ask_stream()` | beside the `max_tokens` branch | `client.py:1114` |
| `ResponseRefusedError` | `InvokeError` | subclass | `exceptions.py:61` |
| Fable 5.2 Bedrock entries | `translate()` | data entries | `amazon/models.py:78`, `:121`, `:383` |

### Does NOT Exist (Anti-Hallucination)
- ~~`betas=` on `client.messages.create()` / `client.messages.stream()`~~ — only the beta resource takes it.
- ~~`tool_choice` anywhere in `client.py`~~ — the client never sends it; do not add a forced-tool guard.
- ~~`**kwargs` on `AnthropicClient.ask()`~~ — callers cannot pass `thinking` / `output_config` through `ask()`; only `BatchRequest.params` can carry them.
- ~~`thinking`, `output_config`, `effort`, `speed` set by the client~~ — never built into a payload today.
- ~~`ClaudeModel.FABLE_5_2`, `ClaudeModel.MYTHOS_*`~~ — `FABLE_5_2` is added by M2; no Mythos member exists or is added.
- ~~`parrot.exceptions.ResponseRefusedError` / any `Refus*` error in `parrot/exceptions.py`~~ — added by M5.
- ~~`beta` on `AsyncAnthropicBedrock` / `AsyncAnthropicBedrockMantle` as a class attribute~~ — not visible on the class (unverified at instance level — always go through `getattr(self.client, "beta", None)`).
- ~~`claude-fable-5-2` in the installed SDK 2.6.0 model literals~~ — arrives with 2.7.0; the id still works as a plain string.
- ~~`wiki/clients/anthropic-client.md`~~ — does not exist yet (M8 creates it).
- ~~Date-suffixed Fable ids (`claude-fable-5-2-2026…`)~~ — the id is exactly `claude-fable-5-2`.
- ~~`uv pip index versions`~~ — not a `uv` subcommand in this environment.

### Edit Sites (Blueprint Anchors)

Verified against: `227ca41b13`

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot-client-anthropic/pyproject.toml` | MODIFY | `"anthropic[aiohttp,aws]>=2.3.0,<3.0.0",` | `pyproject.toml:19` | 1 |
| `uv.lock` | MODIFY | `name = "anthropic"` (followed by `version = "2.6.0"`) | `uv.lock` (regenerated, never hand-edited) | — |
| `packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/models.py` | MODIFY | `FABLE_5_1 = "claude-fable-5-1"  # latest Fable (5.1)` | `models.py:13` | 1 |
| `packages/ai-parrot-client-amazon/src/parrot/clients/amazon/models.py` | MODIFY | `"claude-fable-5-1": "global",  # same tier as Fable 5` | `models.py:78` | 1 |
| `packages/ai-parrot-client-amazon/src/parrot/clients/amazon/models.py` | MODIFY | `"claude-fable-5-1": "anthropic.claude-fable-5-1",` | `models.py:121` | 1 |
| `packages/ai-parrot-client-amazon/src/parrot/clients/amazon/models.py` | MODIFY | `CLAUDE_FABLE_5_1 = "claude-fable-5-1"` | `models.py:383` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/catalog.py` | MODIFY | `"claude-fable-5-1",` | `catalog.py:248` | 1 |
| `packages/ai-parrot/src/parrot/observability/cost/pricing/anthropic.json` | MODIFY | `"claude-fable-5-1": {` | `anthropic.json:141` | 1 |
| `packages/ai-parrot/src/parrot/observability/cost/pricing/anthropic.json` | MODIFY | `"last_updated": "2026-11-01",` | `anthropic.json:3` | 1 |
| `scripts/sdd/token_audit.py` | MODIFY | `"claude-fable-5-1": (10.00, 50.00, 12.50, 20.00, 0.25),` | `token_audit.py:65` | 1 |
| `packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py` | MODIFY | `_fallback_model: str = "claude-sonnet-4.5"` | `client.py:108` | 1 |
| `packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py` | MODIFY | `_REJECTS_THINKING_DISABLED_PATTERN = re.compile(` | `client.py:332` | 1 |
| `packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py` | MODIFY | `def _sanitize_payload_for_model(self, payload: dict) -> dict:` | `client.py:347` | 1 |
| `packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py` | MODIFY | `async def _sdk_create(self, payload: dict):` | `client.py:387` | 1 |
| `packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py` | MODIFY | `def _sdk_stream(self, payload: dict):` | `client.py:391` | 1 |
| `packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py` | MODIFY | `region_prefix: Optional[str] = None,` | `client.py:144` | 1 |
| `packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py` | MODIFY | `self._backend_name: str = backend` | `client.py:181` | 1 |
| `packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py` | MODIFY | `self._raise_if_truncated(result.get("stop_reason"))` | `client.py:754` | 1 |
| `packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py` | MODIFY | `if stop_reason == "max_tokens":` | `client.py:1114` | 1 |
| `packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py` | MODIFY | `batch = await self.client.messages.batches.create(**batch_payload)` | `client.py:1250` | 1 |
| `packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py` | MODIFY | `response = await self._sdk_create(kwargs)` | `client.py:2075` | 1 |
| `packages/ai-parrot/src/parrot/exceptions.py` | MODIFY | `class TruncatedResponseError(InvokeError):` | `exceptions.py:88` | 1 |
| `packages/ai-parrot/src/parrot/memory/compaction/budget.py` | MODIFY | `"claude-": 200_000,` | `budget.py:44` | 1 |
| `packages/ai-parrot/tests/test_claude_model_guards.py` | MODIFY | `def test_only_fable5_rejects_thinking_disabled():` | `test_claude_model_guards.py:86` | 1 |
| `packages/ai-parrot/tests/models/test_bedrock_models.py` | MODIFY | `def test_fable5_default_prefix_applied(self):` | `test_bedrock_models.py:159` | 1 |
| `packages/ai-parrot/tests/flows/dev_loop/test_catalog.py` | MODIFY | `assert "claude-fable-5-1" in cc["models"]` | `test_catalog.py:105` | 1 |
| `tests/sdd_scripts/test_price_coverage.py` | MODIFY | `("anthropic", "claude-fable-5-1"),` | `test_price_coverage.py:72` | 1 |
| `packages/ai-parrot/tests/unit/memory/compaction/test_budget.py` | MODIFY | `("claude-sonnet-5", 200_000),` | `test_budget.py:12` | 1 |
| `packages/ai-parrot/tests/unit/bots/test_context_budget.py` | MODIFY | `assert make_bot(llm_model="claude-sonnet-5").context_budget.window == 200_000` | `test_context_budget.py:19` | 1 |
| `packages/ai-parrot-client-anthropic/tests/unit/test_sdk_dispatch.py` | CREATE | — | — | — |
| `packages/ai-parrot-client-anthropic/tests/unit/test_refusal_handling.py` | CREATE | — | — | — |
| `packages/ai-parrot-client-anthropic/tests/unit/test_refusal_fallbacks.py` | CREATE | — | — | — |
| `wiki/clients/anthropic-client.md` | CREATE | — | — | — |

---

## 7. Implementation Notes & Constraints

### Patterns to Follow
- Guards are classmethods on `AnthropicClient` next to the existing ones (`client.py:303-345`)
  and are applied in `_sanitize_payload_for_model()`, the single choke point before every SDK call.
- Errors follow `TruncatedResponseError`: keyword-only extra attributes, forwarded `*args` / `**kwargs`.
- `self.logger` only; refusals log at `WARNING` with model and category, never the prompt.
- Tests mock `client.client` (the SDK object); no network, no `real_llm`.
- Read a refusal from `stop_reason` first, then `stop_details`; `stop_details` is `None` for
  every other stop reason.

### Known Risks / Gotchas
- **The corrected fallback equals `_default_model`.** Both are `claude-sonnet-4-5`, and
  `AbstractClient._should_use_fallback` (`base.py:1298`) skips the retry when the failing
  model is the fallback. So a capacity error on the default model now surfaces as the original
  error (today it is masked by a second failure on the invalid id), and the retry only runs
  for other models (Fable, Opus, …). Callers override it with `fallback_model=`.
- **The fallback retry reuses the already-sanitized payload.** `client.py:627` swaps
  `payload["model"]` only. A caller-supplied fixed thinking budget that M3 rewrote to
  `{"type": "adaptive"}` for a Fable/Opus 5 call is then sent to Sonnet 4.5, which may reject
  it. Not handled here; the test for the corrected id does not cover this path.
- **Bedrock backend.** The `pyproject.toml` comment says the 2.x Bedrock backend needs
  Claude 4.7+; a retry on Sonnet 4.5 through `BedrockBackend` may still fail. Unverified.
- **`uv.lock` may already be stale on `dev`.** Run `uv lock --check` first. If it fails,
  `uv lock --upgrade-package …` also absorbs unrelated pending declarations and widens the
  diff — stop and report rather than commit a wide relock. Relock with the repository's pinned
  `uv` and never `uv sync` inside the worktree.
- **The shared `.venv` stays on `anthropic` 2.6.0** until the main-checkout operator installs
  the new lock. Every new test must pass on 2.6.0 too — they do, because `client.beta.messages`
  with `betas` / `fallbacks` already exists there and all SDK calls are mocked.
- **Refusal fallbacks move the call to the beta endpoint.** The response is a `BetaMessage`;
  `model_dump()` has the same keys the client reads (`content`, `stop_reason`, `usage`,
  `model`) plus `fallback` content blocks. The text join in `ask()` filters on
  `type == "text"`, so the extra blocks are ignored. In a tool loop the assistant turn is
  echoed back as `result["content"]`; fallback blocks must be echoed unchanged.
- **`BetaFallbackBlock.from_` is aliased to `from`.** `model_dump()` emits `from_` unless
  `by_alias=True`; `_fallback_details()` must accept both keys.
- **Sonnet 5.5 array-form fallbacks may name only `claude-sonnet-5`.** The client does not
  validate the list; an invalid pair surfaces as the API's 400. Document it, do not guard it.
- **Fable 5.2 thinking blocks must be replayed unchanged** in the same conversation. The tool
  loop already appends `result["content"]` verbatim — do not filter thinking blocks out of it.
- **1M windows change behaviour for existing bots**: history budgets for Opus 4.6+, Sonnet
  4.6+, Haiku 5.5 and Fable grow fivefold, so compaction starts later and long conversations
  send more input tokens per request. `context_budget=False` / `PARROT_COMPACTION_DISABLED=1`
  and explicit `ContextBudget` values are unaffected.
- **Fable 5.2 requires 30-day data retention**; a zero-data-retention organization gets
  `400 invalid_request_error`. That surfaces through the normal error path.
- **Single Fable requests can run for many minutes.** The non-streaming `max_tokens` ceiling
  of 21,333 still applies to `ask()` / `invoke()`; long generations should use `ask_stream()`.
- **SDK 2.7–2.14 behavioural notes**: 2.10.0 stops reporting failed aiohttp connections as
  timeouts (they now raise `APIConnectionError`, which `_is_capacity_error` does not treat as
  capacity); 2.14.0 makes an explicit `proxy=` win over `HTTP(S)_PROXY` / `NO_PROXY`; 2.12.0
  sends `user_profile_id` in the Bedrock request body.
- **`context-1m-2025-08-07` is a legacy flag** — current models have a 1M window by default.
  This spec only makes the existing `context_1m=True` path stop raising; it does not remove it.

### External Dependencies
| Package | Version | Reason |
|---|---|---|
| `anthropic[aiohttp,aws]` | `>=2.7.0,<3.0.0` (lock: 2.14.x) | first release with `claude-fable-5-2` in its model types |
| `claude-agent-sdk` | `>=0.2.174` (lock: 0.2.189) | lock refresh only |

---

## Worktree Strategy

- **Isolation**: one feature worktree for FEAT-911; the `sdd-coder` engine gives each task its
  own sub-worktree inside it.
- **Module dependency graph**:
  - M4 → M3: `_sdk_create` / `_sdk_stream` call the sanitizer M3 changes, in the same lines of `client.py`.
  - M5 → M4: refusal call sites sit on the dispatch path M4 rewrites (shared file).
  - M6 → M4: needs `_messages_resource()` to reach the beta endpoint.
  - M6 → M5: adds metadata next to M5's refusal metadata (shared file, same call sites).
  - M8 → M2, M5, M6: documents `FABLE_5_2`, `ResponseRefusedError`, `refusal_fallbacks`.
  - M1, M2, M7 have no edges and are expected to run concurrently with each other and with M3.
- **Shared files**: `client.py` (M3, M4, M5, M6 — serialized in that order);
  `packages/ai-parrot/tests/test_claude_model_guards.py` (M2, M3).
- **Exclusive resources**: `uv.lock` (M1) — its task is `parallel: false`.
- **Cross-feature dependencies**: none must merge first. The branch
  `feat/google-genai-3-gemini-4` also modifies `uv.lock` and `packages/ai-parrot/pyproject.toml`;
  whichever lands second re-runs the package-scoped relock instead of resolving the lock by hand.

---

## Consequences

<!-- decision-audit: input_digest=sha256:8626e5f03cba742f0f5a10eb276133808527f21a189fea9ba460ac0e67f0b50e evaluation_digest=sha256:51ed670584da1a8a919082a32df7846051d9b88ca84e8ea10a2933fa35e3db1d rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- `SPEC_BLOCK_MISSING`; path: /home/jesuslara/proyectos/ai-parrot/sdd/specs/anthropic-upgrade.spec.md; message: no fenced yaml block under '## Decisions'

Coverage:
- Subsystems: bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, skills, tools
- Unmapped tags: anthropic, claude, fable-5-2, llm-clients, refusal-handling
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
      "skills",
      "tools"
    ],
    "targets_resolved": 0,
    "targets_total": 0,
    "unmapped_tags": [
      "anthropic",
      "claude",
      "fable-5-2",
      "llm-clients",
      "refusal-handling"
    ]
  },
  "diagnostics": [
    {
      "code": "SPEC_BLOCK_MISSING",
      "decision_id": null,
      "message": "no fenced yaml block under '## Decisions'",
      "path": "/home/jesuslara/proyectos/ai-parrot/sdd/specs/anthropic-upgrade.spec.md"
    }
  ],
  "evaluation_digest": "sha256:51ed670584da1a8a919082a32df7846051d9b88ca84e8ea10a2933fa35e3db1d",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:8626e5f03cba742f0f5a10eb276133808527f21a189fea9ba460ac0e67f0b50e",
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
    "taxonomy_digest": "65548b9a71329b13ab44f4904dff99814e1aac0da4bb2b58171a7201e3a9ba39"
  },
  "status": "pass"
}
```

## 8. Open Questions

- [x] How far should refusal handling go? — *Resolved by Jesus Lara (2026-11-30)*: surface the
  refusal and add an opt-in server-side fallback option, off by default.
- [x] Include a context-window fix in `MODEL_WINDOWS`? — *Resolved by Jesus Lara (2026-11-30)*:
  yes, for every current 1M Claude model.
- [ ] Does the `aws` backend (Claude Platform on AWS, `AsyncAnthropicAWS`) accept server-side
  `fallbacks`? This spec honours the option on `direct` only; extending it is a follow-up once
  verified against a workspace. — *Owner: Jesus Lara*
- [x] Should `_fallback_model = "claude-sonnet-4.5"` (`client.py:108`, invalid id) be fixed
  under this feature or through the ledger? — *Resolved by Jesus Lara (2026-11-30)*: fix it in
  this feature. Landed in M3 (literal corrected to `claude-sonnet-4-5`), §4 and §5.

---

## 9. Design Research Cross-Check

> Model: `gpt-5.6-luna` · Status: skipped (no accepted exploration document and not an intake run — the spec was written from `--` notes)

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

Summary: **0** confirmed · **0** rejected · **0** escalated.

---

## 10. Documentation

- **Policy**: `required`
- **Pages**:
  - `wiki/clients/anthropic-client.md` — create: backends (`direct` / `bedrock` / `aws`),
    supported models including Fable 5.2 and what the client strips or rewrites for each
    family (sampling parameters, disabled thinking, thinking budgets), refusal behaviour per
    call (`metadata["refusal"]`, `ResponseRefusedError`), the opt-in `refusal_fallbacks`
    option and its limits (direct backend only, not on batches, beta endpoint), and
    `context_1m`.
- **API modules**:
  - `parrot.clients.anthropic.client`
  - `parrot.clients.anthropic.models`

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-11-30 | Jesus Lara | Initial draft |
