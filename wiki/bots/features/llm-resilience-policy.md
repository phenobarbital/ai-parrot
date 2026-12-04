---
title: "LLM resilience policy (timeout, retry, fallback)"
summary: "Declare one ResiliencePolicy on a bot to bound, retry and fail over its LLM calls."
---

# LLM resilience policy (timeout, retry, fallback)

## Purpose

Before FEAT-968 a bot's LLM calls were defended by scattered, partly hard-coded mechanisms: each client had
its own retry numbers, `fallback_model` lived on the client, and cross-provider failover required
`ModelSwitchingMixin`. There was no deadline at all. A bot now declares **one** `ResiliencePolicy` and
`AbstractBot` enforces it for every provider:

- `timeout` — a deadline on the whole LLM call (`ask`).
- `retry` — an `LLMRetryPolicy` handed to the client for its non-streaming wire call.
- `fallback_model` — the client's same-provider fallback model.
- `secondary_llm` — a second client, possibly another provider, that serves the call when the primary fails.

With `resilience = None` (the default) nothing changes: the same calls run in the same order, with no
deadline, no secondary client and no `retry_policy` passed to any client.

## Public API

- [`ResiliencePolicy`](ref:parrot.clients.models.ResiliencePolicy) — what a bot declares
- [`LLMRetryPolicy`](ref:parrot.clients.models.LLMRetryPolicy) — retry/backoff handed to clients
- [`AbstractBot.execute_llm_call`](ref:parrot.bots.abstract.AbstractBot.execute_llm_call) — deadline + cross-provider fallback
- [`AbstractBot.execute_llm_stream`](ref:parrot.bots.abstract.AbstractBot.execute_llm_stream) — first-chunk guard
- [`AbstractBot.should_switch_on`](ref:parrot.bots.abstract.AbstractBot.should_switch_on) — which errors trigger the secondary

## Configuration & Parameters

| Part | Field | Enforced by | Default |
|---|---|---|---|
| Deadline | `timeout` (seconds, `> 0`) | `AbstractBot.execute_llm_call` via `asyncio.timeout`; raises built-in `TimeoutError` | `None` (no deadline) |
| Retry | `retry` (`LLMRetryPolicy`) | the client: `AbstractClient.retry_policy` | `None` (each client keeps its own retries) |
| Same-provider fallback | `fallback_model` | the client: `_fallback_model` | `None` (the client class default) |
| Cross-provider fallback | `secondary_llm` | `AbstractBot` (`post_configure` builds it once; `execute_llm_call` uses it) | `None` |

`LLMRetryPolicy`: `max_attempts` (1–10, counts the first attempt, default 3), `base_delay` (1.0 s),
`max_delay` (60 s), `backoff_factor` (≥ 1, default 2.0), `jitter` (default `True`, wait randomised to 50–100 %).
Both models forbid unknown fields, so a typo in a dict fails when the bot is constructed.

`secondary_llm` accepts everything `llm` accepts: a `"provider:model"` string, a client class or instance,
or a `model_config` dict.

**Order of defence.** Client retries (`retry_policy`) → client same-provider `fallback_model` → the bot's
`timeout` bounds both → the bot's cross-provider `secondary_llm`. The secondary runs once, under a fresh
deadline. `should_switch_on` is true for every exception except `asyncio.CancelledError` and `BudgetError`
(`TimeoutError` does switch); override it for finer control. If the secondary also fails the **primary**
error is raised, chained `from` the secondary one.

**What a client retries under a `retry_policy`.** Declaring a policy switches the SDK to no-retry
(`max_retries=0` / the no-retry Bedrock client), so the policy classifier must cover at least what the SDK
retried on its own. `BudgetError` and `asyncio.CancelledError` are never retried, whatever the provider.

| Provider | Retried under a policy | Not retried |
|---|---|---|
| Anthropic | `APIConnectionError`, `APITimeoutError`, `InternalServerError`, any `APIStatusError` with status 408, 409 or ≥ 500, plus capacity errors (`RateLimitError`, 429/503/529, string markers) | other 4xx (400, 401, 403, 404, 422) |
| Bedrock | botocore `EndpointConnectionError`, `ConnectTimeoutError`, `ReadTimeoutError`, `ConnectionClosedError`; `ClientError` with HTTP status ≥ 500 or code `InternalServerException`; capacity codes (`ThrottlingException`, `ServiceUnavailableException`, `ModelNotReadyException`, `ModelTimeoutException`) | other `ClientError`s (`ValidationException`, `AccessDeniedException`, …) |
| Other providers | capacity errors only (`_is_capacity_error`: 429/503 and string markers) | everything else |

The response carries `metadata["model_switching"]` (`mode: "fallback"`, `switched`, `primary`, `served_by`)
and a switch emits the `model_switched` event, exactly as `ModelSwitchingMixin` did.

**How the policy reaches clients.** `AbstractBot._create_llm_client` forwards `retry_policy=` and
`fallback_model=` to the primary client constructor (the secondary gets `retry_policy=` only) unless `config.extra` already names them. For an injected client
instance the bot assigns them on the instance (the bot declaration wins and an INFO line is logged).

## Usage Examples

```python
from parrot.bots.agent import Agent
from parrot.clients.models import LLMRetryPolicy, ResiliencePolicy


class SupportAgent(Agent):
    resilience = ResiliencePolicy(
        timeout=90,
        retry=LLMRetryPolicy(max_attempts=3),
        fallback_model="claude-haiku-4-5",
        secondary_llm="google:gemini-3.5-flash-lite",
    )


# the constructor kwarg overrides the class attribute; a dict is validated into the model
agent = Agent(name="x", llm="anthropic:claude-sonnet-5", resilience={"timeout": 60})
```

## Gotchas

- **The deadline cancels a running tool.** `timeout` covers the whole `execute_llm_call`, including the tool
  loop that runs inside the client's `ask()`. When it fires, the running tool is cancelled, and the secondary
  may run the same tool again. Size `timeout` for the whole tool loop, not for one HTTP round-trip.
- **The deadline is per attempt of the bot-level call, not per HTTP request.** The primary gets `timeout`
  and the secondary gets a fresh `timeout`, so the worst case is `2 × timeout`.
- **Streaming is guarded at the first chunk only.** `execute_llm_stream` waits for the first chunk under
  `timeout`; if that fails before anything was yielded it streams from the secondary instead. After the
  first chunk it is a passthrough — no deadline, no retry, no resume.
- **The Anthropic "Streaming failed" text chunk is not an error.** It arrives as a normal chunk, so it never
  triggers the fallback.
- **A shared client instance gets the policy of the last bot that applies it.** Injecting one client object
  into several bots with different policies means the last assignment wins; give each bot its own client.
- **Budgeted calls keep one attempt.** Budget-enforced attempt paths and `BudgetError` are untouched: a
  budget error never retries and never switches, and `ctx["single_attempt"]` still forces one attempt.
- **The secondary receives only `retry`.** It is built through `configure_llm`, but `fallback_model` names a
  model of the primary's provider, so it is applied to the primary client alone — a secondary on another
  provider never gets a model name it does not know. To give the secondary its own same-provider fallback,
  pass a pre-configured client instance as `secondary_llm`.
- **Google's `max_attempts` is one combined budget.** The `ask()` loop bound is `policy.max_attempts`, and the
  MAX_TOKENS and MALFORMED_FUNCTION_CALL retries draw from the same counter as transport errors. A policy of
  `max_attempts=3` means three sends in total, however they fail — not three per failure kind.
- **There is no `LLMTimeoutError`.** The deadline raises the built-in `TimeoutError`.

**`ModelSwitchingMixin` and streaming.** `ask_stream` is no longer primary-only: in `fallback` mode the bot's
first-chunk guard fails over to the secondary's stream (see Gotchas); in `contrastive` mode `ask_stream`
still uses the primary. With `enable_model_switching=False` the mixin builds no secondary client. If a
class-level `resilience.secondary_llm` differs from the mixin's `secondary_llm`, the `resilience` one wins and a
warning is logged once at construction.

**Migrating from `ModelSwitchingMixin`.** Nothing breaks: `secondary_llm`, `model_switch_mode` and
`enable_model_switching` keep working as class attributes or constructor kwargs. In `fallback` mode the mixin
only copies `secondary_llm` into `resilience` (a copy; an explicit `resilience.secondary_llm` wins) and the
bot does the fallback. `contrastive` mode still lives in the mixin and disables the bot-level fallback so a
primary error never triggers a second secondary call. New code should declare `resilience` directly.

## Related

- [AbstractClient](../../clients/abstract-client.md) — how each provider applies `retry_policy`
