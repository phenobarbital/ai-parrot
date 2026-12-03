---
title: Gemini 4 native client
summary: Async Gemini 4 Interactions, continuation, managed agents and remote environments.
---

# Gemini 4 native client

## Purpose

`GeminiClient` is the native asynchronous client for the Gemini 4 Interactions API. Use it for active Gemini 4
models, typed multimodal inputs, native structured output and function-tool rounds, long-running background
interactions, and Google-managed agents with remote sandbox environments.

Use `GoogleGenAIClient` for its established Gemini 2.5/3.x, Imagen, Veo, and legacy Google API behavior. The two
clients are intentionally separate: `GeminiClient` accepts only the active Gemini 4 model identifiers and is not a
migration layer for the legacy client.

## Public API

- [GeminiClient](ref:parrot.clients.google.gemini4.GeminiClient) — asynchronous Gemini 4 Interactions client.
- [Gemini4Model](ref:parrot.clients.google.models.Gemini4Model) — active Gemini 4 model catalogue.
- [ManagedAgent](ref:parrot.clients.google.models.ManagedAgent) — Google-hosted agent selectors.
- [MediaInput](ref:parrot.clients.google.gemini4_io.MediaInput) — typed local or URI-based multimodal input.
- [EnvironmentConfig](ref:parrot.clients.google.gemini4_io.EnvironmentConfig) — remote sandbox configuration.
- [EnvironmentSource](ref:parrot.clients.google.gemini4_io.EnvironmentSource) — inline sandbox source file.
- [ManagedAgentConfig](ref:parrot.clients.google.gemini4_io.ManagedAgentConfig) — managed-agent configuration.
- [InteractionHandle](ref:parrot.clients.google.gemini4_io.InteractionHandle) — background interaction snapshot.

## Configuration & Parameters

The default model is `gemini-4-neon`. `gemini-4-hydrogen` is the lightweight and fallback model; select
`gemini-4-carbon` explicitly for deep reasoning and long decodes. `GeminiClient` accepts only these three model
identifiers. `gemini-4-argon` and all legacy Gemini identifiers raise `ValueError` before an SDK request.

| Model | Allowed `thinking_level` values |
| --- | --- |
| `gemini-4-neon` | `low`, `medium`, `high`, `xhigh` |
| `gemini-4-hydrogen` | `low`, `medium`, `high`, `xhigh` |
| `gemini-4-carbon` | `low`, `medium`, `high` |

`minimal` is unsupported. The client never sends legacy `thinking_budget` or `temperature`. `automatic_continuation`
defaults to `True`; `store` defaults to `True`; and `enable_redaction` is opt-in. When redaction is enabled,
`ask_stream()` releases only complete lines so its scrubber can inspect a full line.

Pass `api_key=` directly, or configure `GOOGLE_API_KEY` for the inherited Google client. The factory discovers the
`gemini` key from installed `ai-parrot-client-google` distribution metadata. After changing an editable checkout's
entry points, its operator must reinstall that distribution before `LLMFactory.create("gemini:...")` can discover it.

## Usage Examples

### Construct a client

```python
import asyncio

from parrot.clients.factory import LLMFactory
from parrot.clients.google import Gemini4Model


async def main() -> None:
    # Pass Gemini options as keyword arguments: `model_args` only forwards sampling parameters.
    client = LLMFactory.create("gemini:gemini-4-carbon", thinking_level="high")
    answer = await client.ask("Summarize the design in two sentences.")
    print(answer.response)


asyncio.run(main())
```

### Send media, execute a function tool, and request structured output

```python
import asyncio
from pathlib import Path

from pydantic import BaseModel

from parrot.clients.google import GeminiClient, Gemini4Model, MediaInput
from parrot.tools.decorators import tool


class InvoiceSummary(BaseModel):
    total: float
    currency: str


@tool
async def lookup_exchange_rate(currency: str) -> str:
    """Return the current exchange-rate reference for a currency code."""
    return f"Reference rate for {currency} is available from the accounting service."


async def main() -> None:
    client = GeminiClient(model=Gemini4Model.GEMINI_4_CARBON)
    client.register_tool(lookup_exchange_rate)
    message = await client.ask(
        "Read this invoice and return its total in the source currency.",
        media=[MediaInput(path=Path("invoice.pdf"), resolution="high")],
        use_tools=True,
        structured_output=InvoiceSummary,
    )
    summary: InvoiceSummary = message.structured_output
    print(summary.model_dump())


asyncio.run(main())
```

`MediaInput` accepts exactly one of a local `path`, in-memory `data`, or `uri`, plus an optional MIME type and
resolution. Local document support includes PDF, CSV, Microsoft Office, and OpenDocument files. Regular `ask()` and
`ask_stream()` execute declared function tools; structured output and function tools can be used in one request.

Register `@tool` functions with `client.register_tool()` and enable them with `use_tools=True` (tools are off by
default). The `tools=` argument takes tool objects exposing a `name` or raw wire dictionaries; a bare decorated
function passed there is ignored.

### Preserve continuation recovery data and resume a human-tool interruption

```python
import asyncio

from google.genai import errors as genai_errors

from parrot.clients.google import GeminiClient
from parrot.core.exceptions import HumanInteractionInterrupt


async def run() -> dict[str, object]:
    client = GeminiClient(model="gemini-4-carbon")
    try:
        message = await client.ask("Produce a detailed migration plan.")
        return {"response": message.response, "usage": message.usage.model_dump()}
    except genai_errors.ContinuationInterruptedError as error:
        # Persist this JSON-safe state with the job; it has the interaction id,
        # continuation token, continuation ids, partial text, and usage.
        return {"status": "interrupted", "recovery": error.state}
    except HumanInteractionInterrupt as error:
        # A tool requested a human answer. The client populated error.state.
        resumed = await client.resume("customer-42", "Approve the plan", error.state)
        return {"response": resumed.response, "usage": resumed.usage.model_dump()}


print(asyncio.run(run()))
```

For deliberate provider-side continuation control, pass `automatic_continuation=False`. A
`requires_continuation` result then carries `interaction_id` and `continuation_token` in `message.metadata`; retain
them as a recovery checkpoint. Do not implement an unbounded manual retry loop or invent a continuation request that
omits the provider token. With the default enabled, the SDK bridges continuation hops itself.

### Submit and manage a background interaction

```python
import asyncio

from parrot.clients.google import GeminiClient


async def main() -> None:
    client = GeminiClient(model="gemini-4-carbon")
    submitted = await client.ask("Analyze every document in this project.", background=True)
    interaction_id = submitted.metadata["interaction_id"]

    try:
        final = await client.wait_for_interaction(interaction_id, poll_interval=2.0, timeout=900.0)
        print(final.response)
    except TimeoutError:
        handle = await client.cancel_interaction(interaction_id)
        print(f"Cancelled {handle.id}: {handle.status}")
    finally:
        await client.delete_interaction(interaction_id)


asyncio.run(main())
```

`background=True` forces stored interactions and returns metadata containing the interaction id and status. Use
`get_interaction()` when a status snapshot is sufficient, or `wait_for_interaction()` for bounded polling.

### Create a remote sandbox and invoke a managed agent

```python
import asyncio

from parrot.clients.google import (
    EnvironmentConfig,
    EnvironmentSource,
    GeminiClient,
    Gemini4Model,
    ManagedAgentConfig,
)


async def main() -> None:
    client = GeminiClient(model=Gemini4Model.GEMINI_4_CARBON)
    environment = await client.create_environment(
        EnvironmentConfig(
            sources=[EnvironmentSource(target="/workspace/brief.txt", content="Use primary sources.")],
            system_instruction="Keep generated files in /workspace.",
        )
    )
    environment_id = environment["id"]
    await client.upload_environment_file(environment_id, "workspace/data.csv", b"region,value\nES,1\n")

    message = await client.run_managed_agent(
        "Analyze /workspace/data.csv and write a report.",
        agent_config=ManagedAgentConfig(
            model=Gemini4Model.GEMINI_4_CARBON,
            max_total_tokens=4096,
        ),
        environment_id=environment_id,
        background=True,
    )
    finished = await client.wait_for_interaction(message.metadata["interaction_id"])
    report = await client.download_environment_file(environment_id, "workspace/report.md")
    print(finished.response, report.decode("utf-8"))
    await client.delete_environment(environment_id)


asyncio.run(main())
```

Foreground `run_managed_agent()` and `stream_managed_agent()` execute the local function tools the agent asks
for, in the sandbox the provider returned. Background managed runs do not: `wait_for_interaction()` reports
their calls in `metadata["pending_function_calls"]`. Background runs always enable
automatic continuation. To fork a persistent environment, pass `EnvironmentConfig(environment_id="...")` to
`create_environment()`; it cannot also contain `sources`. `create_environment()` rejects `config.env`; remote file
paths also reject parent-directory traversal.

## Gotchas

- Each foreground continuation hop re-prefills and bills the conversation prefix. Prefer `background=True` for very
  long Carbon work where the server should manage the interaction lifecycle.
- Streaming `interaction.completed` events with `status="requires_continuation"` are nonterminal. `ask_stream()`
  continues through them, sums per-hop usage, and emits a terminal `AIMessage` only after a final status. A stream
  ending without a final status raises `InvokeError`.
- Interrupted requests retain partial output and continuation metadata only when requested with
  `return_partial_on_interrupt=True`; otherwise `ContinuationInterruptedError` is re-raised with recovery state.
  Treat this as partial work, not a successful completion.
- `failed`, `cancelled` and `budget_exceeded` interactions raise `InvokeError`. An `incomplete` response from
  `ask()`/`ask_stream()` carries `metadata["truncated"]`; with structured output, and always in `invoke()`, it
  raises `TruncatedResponseError`.
- A `GenerationBudget` disables automatic continuation (except for background requests), because continuation
  hops cannot be reserved. Only `antigravity` managed agents can be capped; other types raise under a budget.
- A capacity error on the first request of a call is retried once on `gemini-4-hydrogen`.
- With `enable_redaction`, `raw_response` holds only identifiers, status and usage. A human-in-the-loop
  suspension state is internal persistence data: with `store=False` it contains the exchange to replay.
- `resume()` restores the suspended request's configuration. Request-scoped tool objects are not serializable,
  so register tools that may still be pending when a human answers.
- Tool results are limited like in `GoogleGenAIClient`; DataFrames are sent as at most 500 rows.
- Output media is returned in `metadata["media_outputs"]`. Inline input media is limited to 20 MiB per item,
  and a URI without a recognised file extension needs `mime_type`.
- The inherited `generate_content`, batch, media-generation and analysis methods (for example `ask_to_image()`,
  `question()` or `summarize_text()`) and Vertex AI are not supported; use `GoogleGenAIClient`.
- Resume a `requires_continuation` result with `ask(prompt, continuation_token=..., previous_interaction_id=...)`;
  with `store=False` pass `continuation_token` and the original input instead. Such results, and
  `budget_exceeded` ones collected by `wait_for_interaction()`, carry `metadata["truncated"]`.
- Under a `GenerationBudget`, `extra_body` is rejected because it could override the capped request.
- A managed-agent `environment` string other than `"remote"` is the id of an existing environment.
- `wait_for_interaction()` reports the usage and cost of a background result once per client instance.
- Resume a continuation with `model=message.model`: after a capacity fallback the token belongs to that model.
  The managed-agent methods accept `continuation_token` and `continuation_steps` too. When resuming an unstored
  (`store=False`) continuation that may call tools, pass `continuation_steps=message.metadata.get("continuation_steps")`
  so stateless tool-result replays retain the output generated before the token.
- `generation_config` overrides are limited to `max_output_tokens`, `seed`, `stop_sequences`,
  `thinking_level`, `thinking_summaries`, `tool_choice` and `top_p`.
- With redaction on, a suspended run stores redacted text. A pending call whose arguments held a secret is
  not run on `resume()`; the model receives an error and can ask again.
- `extra_body` may not name `model`, `generation_config`, `agent_config`, `temperature` or `thinking_budget`.
- A foreground result that is still `queued`, `idle` or `in_progress` raises `InvokeError`.
- DataFrames in tool results are sent as at most 500 records; models still follow their `model_dump()` rules.
- `get_interaction()` is a snapshot. `wait_for_interaction()` raises for `failed` or `cancelled` states and on its
  timeout; non-success terminal states such as `requires_action`, `incomplete`, and `budget_exceeded` are returned
  with their status.
- Environments are experimental SDK surfaces and are resolved lazily by the environment helpers. No environment API
  is touched during construction or a normal `ask()` call.
- This client excludes Argon and all legacy models. Continue using `GoogleGenAIClient` when those models or legacy
  Google endpoints are required.

## Related

- [Abstract client](abstract-client.md) — common client contracts and provider registration context.
- [Per-loop client cache](per-loop-cache.md) — loop-local SDK lifecycle behavior inherited by this client.
