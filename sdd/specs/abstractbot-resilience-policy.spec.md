---
type: feature
base_branch: dev
projects: [agents, clients]
tags: [resilience, timeout, retry, fallback, model-switching]
docs:
  policy: required
  pages: [wiki/bots/features/llm-resilience-policy.md, wiki/clients/abstract-client.md]
  api_modules: [parrot.clients.models, parrot.bots.abstract]
---

# Feature Specification: Unified LLM resilience policy on `AbstractBot` (timeout, retry, fallback)

**Feature ID**: FEAT-968
**Date**: 2026-12-04
**Author**: Jesus Lara (drafted with Claude)
**Status**: approved
**Target version**: next minor release cut from `dev`

**Input.** No brainstorm or proposal. Scope comes from the request "unify timeout, retry and
fallback in AbstractBot", a code survey of the current declarations, and four design answers
given by the author on 2026-12-04 (recorded as resolved items in §8).

---

## 1. Motivation & Business Requirements

### Problem Statement

A bot or agent cannot declare how its LLM call should behave when the provider is slow or
failing. `AbstractBot` and `Agent` declare no timeout, no retry and no fallback for the LLM
call. Each concern lives somewhere else, with different names, defaults and coverage:

| Concern | Where it lives today | Gap |
|---|---|---|
| Timeout | `OpenAIBaseClient._default_timeout = 60.0` only (`clients/openai_base.py:95`) | Anthropic, Google and Bedrock clients declare no request timeout; no bot-level deadline exists at all |
| Retry / backoff | tenacity hard-coded to 3 attempts, 2–10 s (`clients/openai_base.py:315-318`, `:424-429`); Anthropic SDK `max_retries=2` (`anthropic/backends.py:84`); Google `max_retries` kwarg default 2 (`google/client.py:3805`); botocore `max_retries=4` (`amazon/bedrock.py:220`) | Four mechanisms, four defaults, none settable from the bot |
| Same-provider fallback | `AbstractClient._fallback_model` (`clients/base.py:410`) with a per-provider default | Settable only on the client (`fallback_model=`), not declared on the bot |
| Cross-provider fallback | `ModelSwitchingMixin` (`bots/mixins/model_switching.py:59`) | Opt-in mixin; a plain `Agent` cannot use it |

All non-streaming bot calls already go through one hook, `AbstractBot.execute_llm_call`
(`bots/abstract.py:1422`), so a single policy can be enforced there.

### Goals

- **G1** — One declaration on `AbstractBot` (`resilience`) covers timeout, retry/backoff and
  fallback (same-provider and cross-provider) for the bot's LLM calls.
- **G2** — Timeout and cross-provider fallback are enforced by the bot in `execute_llm_call`.
- **G3** — Retry/backoff is executed by the client, from one common retry model that the bot
  hands to its clients. When that model is set, the client's own hard-coded or SDK-native
  retries are replaced by it, so attempts never multiply.
- **G4** — Cross-provider fallback moves from `ModelSwitchingMixin` into `AbstractBot`. The
  mixin keeps the `contrastive` mode and stays backward compatible.
- **G5** — Opt-in: a bot that declares no policy behaves exactly as it does today.
- **G6** — `ask_stream` honors the timeout up to the first chunk and can fall back to the
  secondary client before anything was emitted.

### Non-Goals (explicitly out of scope)

- Tool-execution timeouts, `AgentCrew.agent_execution_timeout`, flow `execution_timeout` and
  node `max_retries` are separate layers and are not touched.
- No new default timeout or retry for existing bots (G5).
- Deferred: retry or resume after a stream has started emitting — build it when a provider
  exposes resumable streams or a product need for mid-stream recovery appears.
- Deferred: policy-driven `StreamingRetryConfig` defaults for `ask_stream` — build it together
  with the item above.
- No per-HTTP-request timeout unified across provider SDKs. `timeout` is the only deadline;
  an agent with many tools declares a large one (§8 Q2).
- The budget-enforced attempt paths of the Anthropic, Bedrock and Google clients stay exactly
  as they are in the clients; `resilience.retry` does not govern them (§8 Q1).
- Deferred: `resilience` columns in the DB-backed bot model (`models/bots.py`) and the agent
  admin UI — build it when DB-configured bots need to set the policy without code.
- Deferred: the Google tool-loop retry budget (`google/client.py:2404`, `max_retries: int = 3`)
  — build it if tool-round retries need to follow the bot policy.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:f2f2b4edb6bf69fca4dc4a3767a086436bdb60b4f548959d3a47bc74fe767fd0 evaluation_digest=sha256:4327f315a1e5d29cca2db279cdc38c7489abbbc49d2f779b4f37b61b872affa5 rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

A bot declares one `ResiliencePolicy` (class attribute or `resilience=` constructor kwarg). The
policy has four parts and each is enforced at one place:

1. **`timeout`** — total deadline, in seconds, for one client attempt. The bot wraps the call in
   `execute_llm_call` with `asyncio.timeout`. The deadline covers everything the client does
   inside that call: its tool loop, its retries and its same-provider fallback. Expiry raises
   the built-in `TimeoutError`.
2. **`retry`** — an `LLMRetryPolicy` (attempts, exponential backoff, jitter). The bot hands it to
   every client it builds (`retry_policy=`). Each client applies it at its single non-streaming
   wire call and, while it is set, turns off its hard-coded or SDK-native retries.
3. **`fallback_model`** — same-provider fallback. The bot passes it to the client through the
   existing `fallback_model=` constructor kwarg; client behaviour is unchanged.
4. **`secondary_llm`** — cross-provider fallback. `AbstractBot` builds a secondary client in
   `post_configure` and, when the primary attempt fails (including a timeout) and
   `should_switch_on(error)` is true, repeats the same call once on the secondary under a fresh
   `timeout`.

Order of defence for one `ask`: client retries (2) → client same-provider fallback (3) → bot
deadline (1) bounds both → bot cross-provider fallback (4).

With `resilience = None` (the default) none of the above runs: `execute_llm_call` takes today's
path, clients receive no `retry_policy`, no secondary client is built.

Streaming: `BaseBot.ask_stream` obtains its chunks from a new `AbstractBot.execute_llm_stream`.
It waits for the first chunk under `timeout`; if that fails before anything was yielded and a
secondary client exists, it streams from the secondary instead (first chunk under `timeout`
again, no further fallback). After the first chunk it is a plain passthrough.

`ModelSwitchingMixin` keeps its public configuration (`secondary_llm`, `model_switch_mode`,
`enable_model_switching`). In `fallback` mode it only translates that configuration into the
bot's `resilience.secondary_llm` and delegates. In `contrastive` mode it keeps its own
concurrent dual call and disables the bot-level cross-provider fallback for that bot.

### Component Diagram

```
AbstractBot.resilience: ResiliencePolicy
   │
   ├─ retry, fallback_model ──→ _create_llm_client ──→ AbstractClient(retry_policy=, fallback_model=)
   │                                                       │
   │                                                       └─ wire call: _retry_call(...)   [per client]
   │
   ├─ secondary_llm ──→ post_configure ──→ _secondary_client (retry_policy only; fallback_model stays on the primary)
   │
   └─ timeout ──→ execute_llm_call ── primary attempt ──(error/timeout)──→ secondary attempt
                  execute_llm_stream ─ first chunk ─────(error/timeout)──→ secondary stream

ModelSwitchingMixin ── fallback mode ──→ sets resilience.secondary_llm, delegates
                    └─ contrastive ───→ own dual call; _fallback_client() returns None
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `AbstractBot.execute_llm_call` | modifies | adds deadline + cross-provider fallback when a policy is set |
| `AbstractBot._create_llm_client` | modifies | forwards `retry_policy` / `fallback_model` to the client |
| `AbstractBot.post_configure` / `tool_clients` / `cleanup` | modifies / overrides | secondary client lifecycle, moved from the mixin |
| `AbstractClient` | extends | `retry_policy` attribute + `_retry_call` helper; user chose the hybrid design, which authorizes this change to `clients/base.py` |
| `OpenAIBaseClient._chat_completion` (+ budgeted funnel) | modifies | tenacity stop/wait derived from the policy |
| `AnthropicClient._sdk_create`, `BedrockClient._sdk_create` | modifies | wrap the wire call in `_retry_call` |
| `GoogleGenAIClient.ask` | modifies | its own loop takes attempts and delays from the policy |
| `ModelSwitchingMixin` | modifies | fallback mode delegates to `AbstractBot` |
| `BaseBot.ask_stream` | modifies | one call site switches to `execute_llm_stream` |

### Data Models

```python
class LLMRetryPolicy(BaseModel):
    max_attempts: int = Field(3, ge=1, le=10)      # total attempts, including the first
    base_delay: float = Field(1.0, ge=0.0)         # seconds before the 2nd attempt
    max_delay: float = Field(60.0, ge=0.0)         # cap for one wait
    backoff_factor: float = Field(2.0, ge=1.0)     # delay multiplier per attempt
    jitter: bool = True

class ResiliencePolicy(BaseModel):
    timeout: Optional[float] = Field(None, gt=0)   # total deadline per client attempt, seconds
    retry: Optional[LLMRetryPolicy] = None         # None = clients keep their own behaviour
    fallback_model: Optional[str] = None           # same provider
    secondary_llm: Any = None                      # cross provider; any format configure_llm accepts
```

`LLMRetryPolicy` field names `base_delay`, `max_delay`, `backoff_factor` and `jitter` match
`StreamingRetryConfig` (`clients/base.py:233`) on purpose, so the existing
`AbstractClient._wait_with_backoff` (`clients/base.py:3026`) computes the wait for both.

### New Public Interfaces

```python
# declaration
class SupportAgent(Agent):
    resilience = ResiliencePolicy(
        timeout=90,
        retry=LLMRetryPolicy(max_attempts=3),
        fallback_model="claude-haiku-4-5",
        secondary_llm="google:gemini-3.5-flash-lite",
    )

agent = Agent(name="x", llm="anthropic:claude-sonnet-5", resilience={"timeout": 60})
```

`AbstractBot.execute_llm_stream`, `AbstractBot.should_switch_on` and
`AbstractClient.retry_policy` are the only new public symbols besides the two models.

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: policy models | R7 | Pydantic `BaseModel`; lives in existing `clients/models.py` (verified: `packages/ai-parrot/src/parrot/clients/models.py:8`). Nothing covers it: Does NOT Exist `ResiliencePolicy`, `LLMRetryPolicy`; `bots.flows.plan.models.RetryPolicy` is per-node, constant backoff and not importable from clients (query: `grep -rnE "ResiliencePolicy\|class RetryPolicy" --include=*.py packages/*/src`) | G1, G3 | 2 models | ~35 |
| M2: client retry seam | R7 | `_wait_with_backoff` — verified: `clients/base.py:3026`; `_is_capacity_error` — verified: `clients/base.py:1274`; kwarg-pop pattern of `fallback_model` — verified: `clients/base.py:560`. Nothing covers a non-streaming retry loop: Does NOT Exist `AbstractClient._retry_call`, `AbstractClient.retry_policy` (query: `grep -rnE "retry_policy\b" --include=*.py packages/*/src`) | G3, AC3 | 1 attribute, 1 ctor branch, 1 method | ~45 |
| M3: OpenAI-compatible funnel | R5 | tenacity `stop_after_attempt` / `wait_exponential` / `wait_random` — `packages/ai-parrot/pyproject.toml:46`, already used at `clients/openai_base.py:315` | G3, AC4 | 1 private helper, 2 call-site changes | ~25 |
| M4: Anthropic wire call | R2 | `_retry_call` (M2); `_sdk_create` — verified: `anthropic/client.py:466`; `AsyncAnthropic.with_options` (SDK 2.14.0) | G3, AC4 | call site only | ~15 |
| M5: Google ask loop | R6 | existing loop bound — verified: `google/client.py:3805`; `_retry_delay_from_error` — verified: `google/client.py:1059` | G3, AC4 | 2 single-site changes | ~15 |
| M6: Bedrock wire call | R2 | `_retry_call` (M2); `_sdk_create` — verified: `amazon/bedrock.py:682`; no-retry client `_get_budgeted_client` — verified: `amazon/bedrock.py:467` | G3, AC4 | call site only | ~15 |
| M7: bot policy + fallback | R7 | `execute_llm_call` — verified: `bots/abstract.py:1422`; code relocated from `ModelSwitchingMixin` (`post_configure` `:115`, `tool_clients` `:150`, `should_switch_on` `:166`, `_fallback_call` `:216`, helpers `:432-481`, `cleanup` `:483`); `asyncio.timeout` (stdlib, Python ≥3.11.4 per `packages/ai-parrot/pyproject.toml:18`). Nothing covers a bot deadline: Does NOT Exist `asyncio.timeout(` under `parrot/bots/` (query: `grep -rn "asyncio.timeout(" --include=*.py packages/ai-parrot/src/parrot/bots`) | G1, G2, G4, G5 | policy parsing, deadline wrapper, relocated fallback | ~90 new + ~130 moved |
| M8: mixin delegation | R2 | M7 symbols on `AbstractBot` | G4, AC6 | config translation, 1 hook override; net deletion | ~25 (−150) |
| M9: streaming | R7 | call site — verified: `bots/base.py:2774`; `asyncio.wait_for` + `anext` (stdlib). Nothing covers it: Does NOT Exist `execute_llm_stream` (query: `grep -rn "execute_llm_stream" --include=*.py packages/*/src`) | G6, AC7 | 1 async generator, 1 call-site change | ~60 |
| M10: documentation | R7 | wiki section `wiki/bots/features/` exists; `wiki/clients/abstract-client.md` exists. No page covers the policy (query: `grep -rln "ModelSwitchingMixin" wiki` → only `wiki/tools/toolkits/infographic_authoring.md`) | §10 | 1 new page, 1 updated page | — |

Totals: 10 modules — reuse 3 · stdlib/platform 0 · dependency 1 · single change 1 · new 5 · deferred 4 · est. new LOC ~325 (plus ~130 relocated, ~150 deleted)

- This table is binding downstream. A task that needs a public symbol, a file or a dependency
  that is not here goes back to the spec; it is not added during implementation.
- "Est. LOC" is new non-test lines, rough.

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1 | yes | fields, bounds and defaults fixed in §2 Data Models | — |
| M2 | yes | signature and rules fixed in the skeleton | — |
| M3 | yes | tenacity expressions fixed in the skeleton | — |
| M4 | yes | wrap `_sdk_create` only | — |
| M5 | yes | two named sites | — |
| M6 | yes | wrap `_sdk_create` only, non-budgeted branch | — |
| M7 | no | — | relocation across a 6k-line class plus MRO interplay with the mixin needs judgement |
| M8 | no | — | backward compatibility of class-attribute and kwarg configuration must be reasoned, not transcribed |
| M9 | no | — | generator cleanup on fallback (`aclose`) and guardrail interplay at the call site need judgement |
| M10 | yes | page list fixed in §10 | — |

### Module 1: Policy models
- **Path**: `packages/ai-parrot/src/parrot/clients/models.py`
- **Responsibility**: The two Pydantic models of §2.
- **Depends on**: nothing.
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot/src/parrot/clients/models.py  (modifies; LLMConfig verified: :8)
  class LLMRetryPolicy(BaseModel):
      """Retry and exponential-backoff settings a client applies to its non-streaming wire call.

      ``max_attempts`` counts the first attempt. Wait before attempt n+1 is
      ``min(base_delay * backoff_factor ** (n - 1), max_delay)``, halved-to-full randomized when ``jitter``.
      """
      model_config = ConfigDict(extra="forbid")
      max_attempts: int
      base_delay: float
      max_delay: float
      backoff_factor: float
      jitter: bool

  class ResiliencePolicy(BaseModel):
      """What a bot declares about timeout, retry and fallback of its LLM calls. All parts optional."""
      model_config = ConfigDict(extra="forbid", arbitrary_types_allowed=True)
      timeout: Optional[float]
      retry: Optional[LLMRetryPolicy]
      fallback_model: Optional[str]
      secondary_llm: Any
  ```
  `clients/models.py` imports `AbstractClient` from `.base` (`:4`), so `clients/base.py` must
  import `LLMRetryPolicy` lazily or under `TYPE_CHECKING` to avoid a cycle.

### Module 2: Client retry seam
- **Path**: `packages/ai-parrot/src/parrot/clients/base.py`
- **Responsibility**: Hold the retry policy on the client and provide the one retry loop.
- **Depends on**: M1.
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot/src/parrot/clients/base.py  (modifies)
  class AbstractClient(EventEmitterMixin, ABC):          # verified: :302
      retry_policy: Optional["LLMRetryPolicy"] = None    # next to _fallback_model, verified: :410
      # __init__: `if "retry_policy" in kwargs: self.retry_policy = kwargs.pop("retry_policy")`
      #           next to the fallback_model pop, verified: :560. A dict is validated into the model.

      async def _retry_call(
          self,
          call: Callable[[], Awaitable[Any]],
          *,
          retry_on: Optional[Callable[[Exception], bool]] = None,
      ) -> Any:
          """Run ``call`` under ``self.retry_policy``.

          With no policy: awaits ``call()`` once. With a policy: up to ``max_attempts`` attempts,
          waiting with ``_wait_with_backoff`` between them. An error is retried only when
          ``retry_on(error)`` is true (default ``self._is_capacity_error``). Never retries
          ``asyncio.CancelledError`` or ``BudgetError``. Re-raises the last error unchanged.
          """

      async def _wait_with_backoff(
          self, retry_count: int, config: Union[StreamingRetryConfig, "LLMRetryPolicy"]
      ) -> None:                                          # verified: :3026 — annotation widened only
  ```

### Module 3: OpenAI-compatible funnel
- **Path**: `packages/ai-parrot/src/parrot/clients/openai_base.py`
- **Responsibility**: Derive the tenacity stop/wait of both completion funnels from the policy.
- **Depends on**: M2.
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot/src/parrot/clients/openai_base.py  (modifies :314-319 and :424-430)
  def _retry_strategy(self) -> tuple[Any, Any]:
      """Return tenacity ``(stop, wait)``.

      No policy: ``(stop_after_attempt(3), wait_exponential(multiplier=1, min=2, max=10))`` — today's values.
      With a policy: ``stop_after_attempt(max_attempts)`` and
      ``wait_exponential(multiplier=base_delay, exp_base=backoff_factor, max=max_delay)``,
      plus ``wait_random(0, base_delay)`` when ``jitter``.
      """
  ```
  Both funnels use it. In the budgeted funnel `ctx["single_attempt"]` still wins
  (`stop_after_attempt(1)`). When a policy is set, the non-budgeted funnel dispatches on
  `self.client.with_options(max_retries=0)` (pattern verified at `:404-408`) so the SDK does not
  retry underneath.

### Module 4: Anthropic wire call
- **Path**: `packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py`
- **Responsibility**: Apply the policy at the non-streaming Messages call.
- **Depends on**: M2.
- **Interface Skeleton**:
  ```python
  # modifies _sdk_create, verified: :466
  async def _sdk_create(self, payload: dict) -> Any:
      """Sanitize and dispatch a non-streaming Messages request.

      With ``self.retry_policy`` set: the dispatch runs inside ``self._retry_call`` on an SDK view with
      ``max_retries=0``. Without it: unchanged.
      """
  def _messages_resource(self, payload: dict, *, client: Any = None) -> Any:   # verified: :429
      """As today; ``client`` overrides ``self.client`` (used to pass the no-retry view)."""
  ```
  `_sdk_stream` (`:474`) is not touched.

### Module 5: Google ask loop
- **Path**: `packages/ai-parrot-client-google/src/parrot/clients/google/client.py`
- **Responsibility**: Feed the existing retry loop of `ask` from the policy.
- **Depends on**: M2.
- **Interface Skeleton**:
  ```python
  # modifies :3805 — default becomes policy.max_attempts when a policy is set, else 2 (today)
  max_retries = kwargs.pop("max_retries", ...)
  # modifies _retry_delay_from_error, verified: :1059
  def _retry_delay_from_error(self, retry_count: int, error: Union[Exception, str]) -> int:
      """As today. With a policy, the exponential part is
      ``min(base_delay * backoff_factor ** (retry_count - 1), max_delay)``; a server ``retryDelay`` hint still wins."""
  ```
  An explicit `max_retries=` kwarg and `retry_on_fail=False` keep their precedence. The Google
  client keeps its own loop (it interleaves MAX_TOKENS retries and server hints); it does not
  call `_retry_call`.

### Module 6: Bedrock wire call
- **Path**: `packages/ai-parrot-client-amazon/src/parrot/clients/amazon/bedrock.py`
- **Responsibility**: Apply the policy at the non-budgeted `converse()` call.
- **Depends on**: M2.
- **Interface Skeleton**:
  ```python
  # modifies _sdk_create, verified: :682
  async def _sdk_create(self, payload: dict, handle: Optional[_AttemptHandle] = None) -> Dict[str, Any]:
      """Dispatch a non-streaming ``converse()`` call.

      ``handle`` given (budgeted attempt): unchanged. No handle and ``self.retry_policy`` set: the call
      runs inside ``self._retry_call`` on the per-loop no-retry client (``_get_budgeted_client``).
      No handle and no policy: unchanged (shared adaptive-retry client).
      """
  ```

### Module 7: Bot policy, deadline and cross-provider fallback
- **Path**: `packages/ai-parrot/src/parrot/bots/abstract.py`
- **Responsibility**: Declare the policy, hand its client-side parts to every client the bot
  builds, enforce the deadline and the cross-provider fallback, own the secondary client.
- **Depends on**: M1, M2.
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot/src/parrot/bots/abstract.py  (modifies)
  class AbstractBot(...):                                   # verified: :281
      resilience: Optional[ResiliencePolicy] = None         # class attrs block, verified: :363
      EVENT_MODEL_SWITCHED = "model_switched"               # moved from the mixin (:97)
      _secondary_client: Optional[AbstractClient] = None
      # __init__: `resilience` kwarg (model or dict) overrides the class attribute; a dict is validated.

      def _create_llm_client(self, config: LLMConfig) -> AbstractClient:   # verified: :1206
          """As today, plus: when the policy sets ``retry`` / ``fallback_model`` they are passed as
          ``retry_policy=`` / ``fallback_model=`` unless ``config.extra`` already names them. For an injected
          ``client_instance`` they are assigned on the instance (bot declaration wins, logged at INFO)."""

      async def post_configure(self) -> None:                # verified: :2010
          """As today, plus: builds ``_secondary_client`` from ``resilience.secondary_llm`` through
          ``configure_llm`` (dict → ``model_config=``, else ``llm=``), once. Raises ``ConfigError`` when it
          cannot be resolved."""

      def tool_clients(self) -> List[AbstractClient]:
          """``super().tool_clients()`` plus the secondary client once configured."""   # base verified: interfaces/tools.py:394

      def should_switch_on(self, error: Exception) -> bool:
          """True when ``error`` from the primary triggers the secondary: any exception except
          ``asyncio.CancelledError`` and ``BudgetError``. ``TimeoutError`` from the deadline switches."""

      def _fallback_client(self) -> Optional[AbstractClient]:
          """The client used for cross-provider fallback; default ``self._secondary_client``."""

      async def execute_llm_call(self, client: AbstractClient, method: str = "ask", **llm_kwargs: Any) -> Any:  # verified: :1422
          """No policy: today's behaviour, same calls in the same order.

          With a policy: the existing body runs under ``asyncio.timeout(policy.timeout)`` when set. On failure,
          when ``method == "ask"``, ``_fallback_client()`` is not None and ``should_switch_on(error)``: the same
          call runs once on the secondary (``async with`` it, fresh deadline). If the secondary also fails the
          PRIMARY error is raised ``from`` the secondary one. The response carries ``metadata['model_switching']``
          with the payload shape the mixin produces today (``mode``, ``switched``, ``served_by``, ``primary``) and
          ``model_switched`` is emitted on a switch."""

      async def cleanup(self) -> None:                       # verified: :6246
          """As today, plus: closes the secondary client."""
  ```
  Helpers `_client_label`, `_client_info`, `_response_info`, `_annotate`, `_emit_switch_event`
  move from the mixin unchanged.

### Module 8: `ModelSwitchingMixin` delegation
- **Path**: `packages/ai-parrot/src/parrot/bots/mixins/model_switching.py`
- **Responsibility**: Keep the mixin's public configuration and the contrastive mode; delegate
  fallback to `AbstractBot`.
- **Depends on**: M7.
- **Interface Skeleton**:
  ```python
  class ModelSwitchingMixin:                                 # verified: :59
      def __init__(self, *args: Any, **kwargs: Any) -> None:
          """Pops ``secondary_llm`` / ``model_switch_mode`` / ``enable_model_switching`` as today. When switching
          is enabled and a ``secondary_llm`` is known (kwarg or class attribute), it is written into the bot's
          ``resilience`` (a copy with ``secondary_llm`` set; an explicit ``resilience.secondary_llm`` wins)."""

      def _fallback_client(self) -> Optional[AbstractClient]:
          """``None`` in ``contrastive`` mode or when switching is disabled; otherwise ``super()``."""

      async def execute_llm_call(self, client: AbstractClient, method: str = "ask", **llm_kwargs: Any) -> Any:  # verified: :185
          """``contrastive`` mode with a secondary and ``method == "ask"``: ``_contrastive_call``. Otherwise
          ``super().execute_llm_call`` (the bot does the fallback)."""
  ```
  Removed from the mixin (now on `AbstractBot`): `post_configure`, `tool_clients`,
  `should_switch_on`, `_fallback_call`, `cleanup`, the five helpers, `EVENT_MODEL_SWITCHED`,
  `_secondary_client`.

### Module 9: Streaming first-chunk guard
- **Path**: `packages/ai-parrot/src/parrot/bots/abstract.py` (method),
  `packages/ai-parrot/src/parrot/bots/base.py` (call site)
- **Responsibility**: First-chunk deadline and pre-emission fallback for `ask_stream`.
- **Depends on**: M7.
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot/src/parrot/bots/abstract.py  (new method)
  async def execute_llm_stream(self, client: AbstractClient, **llm_kwargs: Any) -> AsyncIterator[Any]:
      """Yield the chunks of ``client.ask_stream(**llm_kwargs)``.

      No policy: plain passthrough. With a policy: the first chunk is awaited under ``policy.timeout``
      (when set). If that raises before anything was yielded, ``_fallback_client()`` is not None and
      ``should_switch_on(error)``: the primary stream is closed and the secondary's stream is yielded instead
      (first chunk under the deadline again; its failure raises the PRIMARY error). After the first chunk:
      passthrough, no deadline, no retry."""

  # packages/ai-parrot/src/parrot/bots/base.py:2774
  #   async for chunk in client.ask_stream(**llm_kwargs):   →   async for chunk in self.execute_llm_stream(client, **llm_kwargs):
  ```

### Module 10: Documentation
- **Path**: `wiki/bots/features/llm-resilience-policy.md` (create), `wiki/clients/abstract-client.md` (update)
- **Responsibility**: See §10.
- **Depends on**: M1–M9.
- **Interface Skeleton**: none (prose).

---

## 4. Test Specification

### Unit Tests

| Test | Module | Description |
|---|---|---|
| `test_retry_policy_bounds` | M1 | `max_attempts=0`, negative delays, `backoff_factor<1`, unknown field are rejected |
| `test_resilience_policy_from_dict` | M1 | nested dict validates; all-default policy is all `None` |
| `test_retry_call_no_policy_single_attempt` | M2 | one call, error propagates |
| `test_retry_call_retries_capacity_error` | M2 | retries up to `max_attempts`, then re-raises the last error |
| `test_retry_call_skips_non_retryable` | M2 | `retry_on` false → no retry; `CancelledError` and `BudgetError` never retried |
| `test_retry_call_backoff_sequence` | M2 | waits follow `base_delay * factor**(n-1)` capped by `max_delay` (jitter off) |
| `test_client_ctor_pops_retry_policy` | M2 | kwarg sets the attribute, dict is validated, absence leaves the class default |
| `test_openai_retry_strategy_default_and_policy` | M3 | no policy → today's stop/wait; policy → derived values; `single_attempt` still wins |
| `test_anthropic_sdk_create_uses_policy` | M4 | with policy: no-retry view + `_retry_call`; without: one plain dispatch |
| `test_google_ask_attempts_from_policy` | M5 | default attempts from policy; explicit `max_retries=` wins; server `retryDelay` wins over backoff |
| `test_bedrock_sdk_create_uses_policy` | M6 | no handle + policy → no-retry client + `_retry_call`; handle → unchanged |
| `test_no_policy_is_passthrough` | M7 | `resilience=None`: no deadline, no secondary, client built without `retry_policy` |
| `test_resilience_kwarg_overrides_class_attr` | M7 | kwarg (model or dict) wins over the class attribute |
| `test_policy_forwarded_to_client` | M7 | `retry_policy` / `fallback_model` reach the client ctor; `config.extra` wins; injected instance gets them assigned |
| `test_timeout_raises_timeout_error` | M7 | slow client, no secondary → `TimeoutError` |
| `test_timeout_switches_to_secondary` | M7 | slow primary → secondary answer, metadata `switched: True`, event emitted |
| `test_budget_error_never_switches` | M7 | `BudgetError` propagates, secondary untouched |
| `test_secondary_failure_raises_primary_error` | M7 | primary error raised `from` the secondary one |
| `test_secondary_in_tool_clients_and_cleanup` | M7 | secondary listed in `tool_clients()` and closed by `cleanup()` |
| `test_mixin_fallback_delegates_to_bot` | M8 | mixin + `secondary_llm` (kwarg and class attr) → bot-level fallback, same metadata payload |
| `test_mixin_contrastive_disables_bot_fallback` | M8 | contrastive: both models called once; primary error does not trigger a second secondary call |
| `test_stream_passthrough_without_policy` | M9 | chunks identical, no wrapping task |
| `test_stream_first_chunk_timeout_falls_back` | M9 | primary never yields → secondary chunks; primary stream closed |
| `test_stream_no_fallback_after_first_chunk` | M9 | error after first chunk propagates; secondary untouched |

### Integration Tests

| Test | Description |
|---|---|
| `test_agent_ask_with_full_policy` | `BasicBot` with fake primary/secondary clients: retry inside the primary, then deadline, then secondary serves; one `save_conversation_turn` |
| existing `test_model_switching_mixin.py` | passes; the only allowed edits are for symbols that moved to `AbstractBot` |

### Validation Contract

tests:
- packages/ai-parrot/tests/bots/test_resilience_policy.py
- packages/ai-parrot/tests/bots/test_resilience_stream.py
- packages/ai-parrot/tests/bots/test_model_switching_mixin.py
- packages/ai-parrot/tests/clients/test_retry_policy.py
- packages/ai-parrot/tests/clients/test_bedrock_errors.py
- tests/clients/test_base_fallback.py
- tests/clients/test_openai_fallback.py
- tests/clients/test_anthropic_fallback.py
- tests/clients/test_google_fallback.py
- tests/clients/test_fallback_model_shadowing.py
markers: none

### Test Data / Fixtures

```python
class FakeClient:
    """Async-context client double: scripted results/exceptions/delays per call, records calls;
    `ask` and `ask_stream` only. No network, no SDK."""
```

---

## 5. Acceptance Criteria

- [ ] **AC1** A bot with `resilience=None` makes the same client calls, in the same order, with
      the same kwargs as before this feature; no `asyncio.timeout`, no secondary client, no
      `retry_policy` passed to the client.
- [ ] **AC2** `resilience` is accepted as a class attribute and as a constructor kwarg (model or
      dict); an invalid dict raises a validation error at construction.
- [ ] **AC3** `AbstractClient._retry_call` is the only new retry loop; with no policy it performs
      exactly one attempt.
- [ ] **AC4** With `resilience.retry` set, the OpenAI-compatible, Anthropic, Google and Bedrock
      clients perform at most `max_attempts` physical attempts per wire call on their
      non-budgeted path (SDK-native retries disabled for that call).
- [ ] **AC5** With `resilience.timeout` set, an `ask` that exceeds it raises `TimeoutError`, or
      is served by the secondary client when one is configured.
- [ ] **AC6** `ModelSwitchingMixin` users keep working without code changes: same constructor
      kwargs and class attributes, same `metadata['model_switching']` payload, same
      `model_switched` event; contrastive mode output unchanged.
- [ ] **AC7** `ask_stream` falls back to the secondary only before the first chunk; nothing is
      retried or switched after a chunk was yielded.
- [ ] **AC8** `BudgetError` and `asyncio.CancelledError` never trigger a retry or a switch.
- [ ] **AC9** Every operand of the §4 Validation Contract passes.
- [ ] **AC10** `ruff check` passes on every touched file.
- [ ] **AC11** Documentation pages declared in §10 exist under `wiki/` (`parrot sdd techwiki check`).
- [ ] **AC12** No public symbol, file or dependency beyond §3 Interface Skeletons, §6 Edit Sites
      and §7 External Dependencies.

---

## 6. Codebase Contract

### Verified Imports

```python
from parrot.clients.base import AbstractClient, StreamingRetryConfig   # verified: clients/__init__.py:14
from parrot.clients.models import LLMConfig                            # verified: clients/models.py:8
from parrot.core.exceptions import BudgetError                         # verified: bots/mixins/model_switching.py:47
from parrot.exceptions import ConfigError                              # verified: bots/abstract.py:27
from tenacity import stop_after_attempt, wait_exponential, retry_if_exception_type   # verified: clients/openai_base.py:33-37
```

Paths below are relative to `packages/ai-parrot/src/parrot/` unless a package is named.

### Existing Class Signatures

```python
# clients/base.py
class StreamingRetryConfig:                       # :233 — plain class; max_retries, base_delay, max_delay, backoff_factor, jitter, ...
class AbstractClient(EventEmitterMixin, ABC):     # :302
    _fallback_model: Optional[str] = None         # :410
    # __init__ (:471): `if "fallback_model" in kwargs: self._fallback_model = kwargs.pop("fallback_model")`  # :560-561
    def _is_capacity_error(self, error: Exception) -> bool:              # :1274 — string markers 429/503/overloaded/...
    def _should_use_fallback(self, model: str, error: Exception) -> bool:  # :1294
    async def _wait_with_backoff(self, retry_count: int, config: StreamingRetryConfig) -> None:  # :3026
        # delay = min(base_delay * backoff_factor ** (retry_count - 1), max_delay); jitter → *= 0.5 + random()*0.5

# clients/models.py
@dataclass
class LLMConfig:                                  # :8 — provider, model, temperature, top_k, top_p, max_tokens,
                                                  #      client_class, client_instance, extra: Dict[str, Any]
# clients/openai_base.py
    _default_timeout: float = 60.0                # :95 ; self._timeout = kwargs.pop("timeout", ...)  # :137
    async def _chat_completion(self, model, messages, use_tools=False, stream=False, **kwargs) -> Any:  # :271
        # AsyncRetrying(retry=retry_if_exception_type((APIConnectionError, RateLimitError, APIError)),
        #               wait=wait_exponential(multiplier=1, min=2, max=10), stop=stop_after_attempt(3), reraise=True)  # :314-319
    # budgeted funnel: stop_strategy = stop_after_attempt(1) if ctx.get("single_attempt") else stop_after_attempt(3)  # :424
    #                  self.client.with_options(max_retries=0) in enforce mode                                        # :404-408

# bots/abstract.py
class AbstractBot(MCPEnabledMixin, DBInterface, LocalKBMixin, EventEmitterMixin, ToolInterface, VectorInterface, ABC):  # :281
    durable_floor_timeout_s: float = 5.0          # :363 (class-attribute block)
    def __init__(self, name="Nav", system_prompt=None, llm=None, ..., **kwargs)   # :366 ; kwargs read with kwargs.get(...) e.g. :657
    def _resolve_llm_config(self, llm=None, model=None, preset=None, model_config=None, **kwargs) -> LLMConfig:  # :1015
    def _create_llm_client(self, config: LLMConfig) -> AbstractClient:   # :1206 ; `client = config.client_class(` :1230 (… **config.extra)
    def _trigger_event(self, event_name: str, **kwargs) -> None:         # :1301
    def get_client(self) -> AbstractClient:                              # :1409
    async def execute_llm_call(self, client: AbstractClient, method: str = "ask", **llm_kwargs: Any) -> Any:  # :1422-1464
    async def post_configure(self) -> None:                              # :2010 — may run more than once per instance
    async def cleanup(self) -> None:                                     # :6246

# interfaces/tools.py
    def tool_clients(self) -> List[AbstractClient]:                      # :394
    def configure_llm(self, llm: Union[str, Callable] = None, **kwargs) -> AbstractClient:  # :541

# bots/base.py
    #   response = await self.execute_llm_call(client, "ask", **llm_kwargs)   # :754, :1092, :1937
    #   async for chunk in client.ask_stream(**llm_kwargs):                   # :2774 (inside ask_stream, :2354)

# bots/mixins/model_switching.py
class ModelSwitchingMixin:                        # :59
    enable_model_switching: bool = True           # :92
    model_switch_mode: ModelSwitchMode = ModelSwitchMode.FALLBACK        # :93
    secondary_llm: Union[str, dict, AbstractClient, None] = None         # :94
    EVENT_MODEL_SWITCHED = "model_switched"       # :97
    _secondary_client: Optional[AbstractClient] = None                   # :100
    async def post_configure(self) -> None:       # :115
    def tool_clients(self) -> List[AbstractClient]:                      # :150
    def should_switch_on(self, error: Exception) -> bool:                # :166
    async def execute_llm_call(self, client, method="ask", **llm_kwargs) -> Any:  # :185
    async def _fallback_call(self, client, method, **llm_kwargs) -> Any: # :216
    def _client_info(...)                         # :432 ; _response_info :442 ; _client_label :450 ; _annotate :459 ; _emit_switch_event :470
    async def cleanup(self) -> None:              # :483

# packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py
    def _messages_resource(self, payload: dict) -> Any:                  # :429 — self.client.messages or self.client.beta.messages
    async def _sdk_create(self, payload: dict) -> Any:                   # :466
    # backends.py:84 — AsyncAnthropic(api_key=self.api_key, max_retries=2)
    # installed SDK anthropic 2.14.0: AsyncAnthropic.with_options exists

# packages/ai-parrot-client-google/src/parrot/clients/google/client.py
    def _retry_delay_from_error(self, retry_count: int, error: Union[Exception, str]) -> int:  # :1059 — min(2 ** max(retry_count, 1), 60) + retryDelay hint
    async def ask(...)                            # :3703 ; `max_retries = kwargs.pop("max_retries", 2)` :3805 ; loop `while retry_count < max_retries:` :4120

# packages/ai-parrot-client-amazon/src/parrot/clients/amazon/bedrock.py
    # __init__(..., max_retries: int = 4, read_timeout: int = 120, ...)   # :220-221
    async def _build_client(self, *, no_retry: bool = False) -> Any:     # :350
    async def _get_budgeted_client(self) -> Any:                         # :467 — per-loop cached no-retry client
    async def _sdk_create(self, payload: dict, handle: Optional[_AttemptHandle] = None) -> Dict[str, Any]:  # :682
```

### Integration Points

| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| `AbstractBot.resilience.retry` | `AbstractClient.__init__` | `retry_policy=` kwarg in `config.client_class(...)` | `bots/abstract.py:1230`, `clients/base.py:560` |
| `AbstractBot.resilience.fallback_model` | `AbstractClient._fallback_model` | existing `fallback_model=` kwarg | `clients/base.py:560-561` |
| secondary client | `ToolInterface.configure_llm` | `configure_llm(llm=...)` / `configure_llm(model_config=...)` | `interfaces/tools.py:541` |
| `_retry_call` | `_wait_with_backoff`, `_is_capacity_error` | method calls | `clients/base.py:3026`, `:1274` |
| `execute_llm_stream` | `BaseBot.ask_stream` | replaces the direct `client.ask_stream` iteration | `bots/base.py:2774` |

### Does NOT Exist (Anti-Hallucination)

- ~~`parrot.clients.models.ResiliencePolicy`~~, ~~`LLMRetryPolicy`~~ — do not exist yet (M1 adds them)
- ~~`AbstractClient.retry_policy`~~, ~~`AbstractClient._retry_call`~~ — do not exist yet (M2). The name `retry_policy` exists only as a local tenacity variable in `clients/openai_base.py:314`, `:425`
- ~~`AbstractBot.resilience`~~, ~~`AbstractBot.execute_llm_stream`~~, ~~`AbstractBot.should_switch_on`~~, ~~`AbstractBot._secondary_client`~~, ~~`AbstractBot.tool_clients`~~ (inherited from `ToolInterface` only) — M7/M9 add them
- ~~`parrot/models/resilience.py`~~, ~~`parrot/bots/resilience.py`~~ — no such files; the models go in `clients/models.py`
- ~~`LLMTimeoutError`~~ — no custom timeout exception; use the built-in `TimeoutError`
- ~~`parrot.bots.flows.plan.models.RetryPolicy`~~ as the LLM retry model — it exists (`:75`) but is the per-node plan retry (`max_attempts`, `backoff_seconds`); do not import it into clients
- ~~a request timeout on `AbstractClient`~~ — `clients/base.py` declares none; only `OpenAIBaseClient` has `_timeout`
- ~~`asyncio.timeout(` anywhere under `parrot/bots/`~~ — not used today
- ~~`AbstractBot.configure_llm`~~ defined in `bots/abstract.py` — it is inherited from `interfaces/tools.py:541`
- ~~per-request `max_retries=` argument on Anthropic `messages.create`~~ — (unverified — check before use); use the `with_options(max_retries=0)` view

### Edit Sites (Blueprint Anchors)

Verified against: `297ee6859c`

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/clients/models.py` | MODIFY | `class LLMConfig:` | `models.py:8` | 1 |
| `packages/ai-parrot/src/parrot/clients/base.py` | MODIFY | `    _fallback_model: Optional[str] = None` | `base.py:410` | 1 |
| `packages/ai-parrot/src/parrot/clients/base.py` | MODIFY | `        if "fallback_model" in kwargs:` | `base.py:560` | 1 |
| `packages/ai-parrot/src/parrot/clients/base.py` | MODIFY | `async def _wait_with_backoff(self, retry_count: int, config: StreamingRetryConfig) -> None:` | `base.py:3026` | 1 |
| `packages/ai-parrot/src/parrot/clients/openai_base.py` | MODIFY | `            stop=stop_after_attempt(3),` | `openai_base.py:317` | 1 |
| `packages/ai-parrot/src/parrot/clients/openai_base.py` | MODIFY | `stop_strategy = stop_after_attempt(1) if ctx.get("single_attempt") else stop_after_attempt(3)` | `openai_base.py:424` | 1 |
| `packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py` | MODIFY | `async def _sdk_create(self, payload: dict) -> Any:` | `client.py:466` | 1 |
| `packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py` | MODIFY | `def _messages_resource(` | `client.py:429` | 1 |
| `packages/ai-parrot-client-google/src/parrot/clients/google/client.py` | MODIFY | `max_retries = kwargs.pop("max_retries", 2)` | `client.py:3805` | 1 |
| `packages/ai-parrot-client-google/src/parrot/clients/google/client.py` | MODIFY | `def _retry_delay_from_error(self, retry_count: int, error: Union[Exception, str]) -> int:` | `client.py:1059` | 1 |
| `packages/ai-parrot-client-amazon/src/parrot/clients/amazon/bedrock.py` | MODIFY | `async def _sdk_create(self, payload: dict, handle: Optional[_AttemptHandle] = None) -> Dict[str, Any]:` | `bedrock.py:682` | 1 |
| `packages/ai-parrot/src/parrot/bots/abstract.py` | MODIFY | `    durable_floor_timeout_s: float = 5.0` | `abstract.py:363` | 1 |
| `packages/ai-parrot/src/parrot/bots/abstract.py` | MODIFY | `        client = config.client_class(` | `abstract.py:1230` | 1 |
| `packages/ai-parrot/src/parrot/bots/abstract.py` | MODIFY | `    async def execute_llm_call(` | `abstract.py:1422` | 1 |
| `packages/ai-parrot/src/parrot/bots/abstract.py` | MODIFY | `    async def post_configure(self) -> None:` | `abstract.py:2010` | 1 |
| `packages/ai-parrot/src/parrot/bots/abstract.py` | MODIFY | `    async def cleanup(self) -> None:` | `abstract.py:6246` | 1 |
| `packages/ai-parrot/src/parrot/bots/mixins/model_switching.py` | MODIFY | `    async def _fallback_call(` | `model_switching.py:216` | 1 |
| `packages/ai-parrot/src/parrot/bots/base.py` | MODIFY | `async for chunk in client.ask_stream(**llm_kwargs):` | `base.py:2774` | 1 |
| `packages/ai-parrot/tests/bots/test_resilience_policy.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/bots/test_resilience_stream.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/clients/test_retry_policy.py` | CREATE | — | — | — |
| `wiki/bots/features/llm-resilience-policy.md` | CREATE | — | — | — |
| `wiki/clients/abstract-client.md` | MODIFY | (unverified — check before use) | — | — |

---

## 7. Implementation Notes & Constraints

### Patterns to Follow

- Cooperative hooks: `get_client()` / `execute_llm_call()` stay the extension points; mixins
  chain `super()`. `IntentRouterMixin` and `ModelSwitchingMixin` are the references.
- Constructor kwargs that configure a client are popped in `AbstractClient.__init__` only when
  present, so a subclass class-level default is never shadowed (FEAT-438 G5, `clients/base.py:555-561`).
- Pydantic v2 models, `extra="forbid"`; `self.logger`, never `print`.
- `post_configure` can run more than once per instance (`reconfigure()`): building the secondary
  client must be idempotent.

### Known Risks / Gotchas

- **`clients/base.py` is the foundation file** and is changed here (M2). The change is additive:
  one class attribute, one kwarg pop, one method, one widened annotation. Authorized by the
  author's choice of the hybrid design (§8).
- **Deadline cancels the client mid-work.** `asyncio.timeout` cancels the running `ask`,
  including a tool that is executing inside the client's tool loop. A tool with side effects can
  be interrupted, and the secondary attempt may run it again. The wiki page must say so and
  advise a `timeout` sized for the whole tool loop.
- **Deadline is per client attempt, not per HTTP request.** A long tool-heavy `ask` can hit it
  even when every provider request is fast. Decided (§8 Q2): agents with many tools declare a
  large `timeout`; the wiki page must give that guidance.
- **Worst-case latency** with everything set is `2 × timeout` (primary + secondary).
- **Shared client instance.** When a bot receives an already-built client (`llm=<instance>`), the
  bot's `retry` / `fallback_model` are assigned on that instance; two bots sharing one instance
  with different policies overwrite each other. Documented; pass a class or `"provider:model"`.
- **Retry classification differs per client.** `_retry_call` defaults to `_is_capacity_error`
  (string markers). OpenAI-compatible clients keep their exception-type filter
  (`APIConnectionError`, `RateLimitError`, `APIError`) because they stay on tenacity.
- **Anthropic streaming swallows some errors.** `ask_stream` yields a "Streaming failed" text
  chunk after its own retries instead of raising (`anthropic/client.py:1421`), so the
  first-chunk fallback does not trigger for those errors.
- **Import cycle.** `clients/models.py` imports `AbstractClient` from `clients/base.py`; the
  reverse import of `LLMRetryPolicy` must be lazy or under `TYPE_CHECKING`.
- **MRO.** `ModelSwitchingMixin` is mixed in before the bot class; after M8 its fallback pieces
  resolve on `AbstractBot`. A subclass that overrides `should_switch_on` keeps working because
  the name and signature are unchanged.
- **Budget scope.** The bot forwards `budget_scope` inside `execute_llm_call` today (the `current_budget_scope()` block that opens the method body);
  the deadline wrapper must keep that block inside the guarded body, and the secondary attempt
  must not re-designate the owner.

### External Dependencies

None. `tenacity` is already a core dependency (`packages/ai-parrot/pyproject.toml:46`).

### Known Shortcuts

| Module | Shortcut | Limit | Upgrade when |
|---|---|---|---|
| M4, M6 | policy applied only on the non-budgeted wire path | under an enforcing token budget, Anthropic and Bedrock keep one attempt per reservation | not planned — decided in §8 Q1; reopen only with a new spec |
| M5 | Google keeps its own loop, fed by policy values | `jitter` is not applied; server `retryDelay` overrides backoff | Google's loop is refactored onto `_retry_call` |
| M9 | no retry inside a stream | a stream that fails after the first chunk is not recovered | providers expose resumable streams |

---

## Consequences

<!-- decision-audit: input_digest=sha256:f2f2b4edb6bf69fca4dc4a3767a086436bdb60b4f548959d3a47bc74fe767fd0 evaluation_digest=sha256:4327f315a1e5d29cca2db279cdc38c7489abbbc49d2f779b4f37b61b872affa5 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- `SPEC_BLOCK_MISSING`; path: /home/jesuslara/proyectos/ai-parrot/sdd/specs/abstractbot-resilience-policy.spec.md; message: no fenced yaml block under '## Decisions'

Coverage:
- Subsystems: not recorded
- Unmapped tags: fallback, model-switching, resilience, retry, timeout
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
    "subsystems": [],
    "targets_resolved": 0,
    "targets_total": 0,
    "unmapped_tags": [
      "fallback",
      "model-switching",
      "resilience",
      "retry",
      "timeout"
    ]
  },
  "diagnostics": [
    {
      "code": "SPEC_BLOCK_MISSING",
      "decision_id": null,
      "message": "no fenced yaml block under '## Decisions'",
      "path": "/home/jesuslara/proyectos/ai-parrot/sdd/specs/abstractbot-resilience-policy.spec.md"
    }
  ],
  "evaluation_digest": "sha256:4327f315a1e5d29cca2db279cdc38c7489abbbc49d2f779b4f37b61b872affa5",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:f2f2b4edb6bf69fca4dc4a3767a086436bdb60b4f548959d3a47bc74fe767fd0",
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

- [x] Where does the policy execute? — *Resolved by Jesus Lara, 2026-12-04*: hybrid — timeout and
      fallback in the bot; retry/backoff delegated to the client through a common config.
- [x] What happens to `ModelSwitchingMixin`? — *Resolved by Jesus Lara, 2026-12-04*: `AbstractBot`
      absorbs the fallback mode; the mixin keeps `contrastive` and accepts `secondary_llm` for
      compatibility.
- [x] Default behaviour of bots that declare no policy? — *Resolved by Jesus Lara, 2026-12-04*:
      unchanged; the policy is opt-in.
- [x] Is `ask_stream` in scope? — *Resolved by Jesus Lara, 2026-12-04*: only the first-chunk
      timeout and fallback before anything is emitted; no mid-stream retry.
- [x] **Q1** Should `resilience.retry` also govern the budget-enforced attempt paths of the
      Anthropic, Bedrock and Google clients? — *Resolved by Jesus Lara, 2026-12-04*: no; they stay
      as they are in the clients (one physical request per reservation).
- [x] **Q2** Is a total per-attempt deadline enough, or is a per-HTTP-request timeout also
      needed for tool-heavy agents? — *Resolved by Jesus Lara, 2026-12-04*: the total deadline is
      enough; agents with many tools declare a large `timeout`.
- [x] **Q3** Defaults of `LLMRetryPolicy`? — *Resolved by Jesus Lara, 2026-12-04*: keep the
      defaults in §2 Data Models (`max_attempts=3`, `base_delay=1.0`, `max_delay=60.0`,
      `backoff_factor=2.0`, `jitter=True`).

---

## 9. Design Research Cross-Check

> Status: skipped (no accepted exploration document and no intake run — the spec was written
> from `--` notes plus four author answers, so the §3b preconditions do not hold)

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

Summary: **0** confirmed · **0** rejected · **0** escalated.

---

## Worktree Strategy

- **Isolation**: one feature worktree for this spec; each task gets its own sub-worktree.
- **Module dependency graph**:
  - M2 → M1 (annotates and validates `LLMRetryPolicy`).
  - M3, M4, M5, M6 → M2 (read `self.retry_policy`; M4 and M6 call `_retry_call`). They touch four
    different files in four packages and have no edge between them.
  - M7 → M1 (`ResiliencePolicy`) and M2 (`retry_policy=` constructor kwarg).
  - M8 → M7 (inherits the relocated symbols). M9 → M7 (`_fallback_client`, `should_switch_on`).
  - M10 → M1–M9.
- **Shared files**: `bots/abstract.py` is modified by M7 and M9 — serialize them (M7 first).
  `bots/mixins/model_switching.py` is modified only by M8, but M7 copies code out of it: M8
  must start after M7 is merged.
- **Exclusive resources**: none (no lockfile, migration or native build).
- **Cross-feature dependencies**: none known. Check for an open branch touching
  `bots/abstract.py::execute_llm_call` before starting M7.

---

## 10. Documentation

- **Policy**: `required`
- **Pages**:
  - `wiki/bots/features/llm-resilience-policy.md` — create: how to declare `resilience`, what each
    part does and where it is enforced, order of defence, streaming limits, the cancellation and
    shared-instance gotchas, migration note for `ModelSwitchingMixin` users.
  - `wiki/clients/abstract-client.md` — update: `retry_policy`, `_retry_call`, and how each
    provider client maps the policy.
- **API modules**:
  - `parrot.clients.models`
  - `parrot.bots.abstract`

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-04 | Jesus Lara / Claude | Initial draft |
| 0.2 | 2026-12-04 | Jesus Lara / Claude | Q1–Q3 resolved; status approved |
