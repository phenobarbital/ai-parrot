---
title: Bedrock Converse and Nova text clients
summary: Native Bedrock text calls, bearer authentication, caching and bounded tool rounds.
---

# Bedrock Converse and Nova text clients

## Purpose

Use `BedrockConverseClient` for the native Bedrock Converse wire and `NovaClient`
for Amazon Nova text. Both inherit one engine, `BedrockConverseBase`, which owns
credential and region resolution, message and tool conversion, the tool-use loop,
`ask()`, `ask_stream()`, `resume()` and `invoke()`. This page is the canonical
description of how those clients authenticate, cache prompts and bound their tool
loop.

## Public API

- [BedrockConverseBase and BedrockConverseClient](ref:parrot.clients.amazon.bedrock)
- [NovaClient](ref:parrot.clients.amazon.nova.client)

## Configuration & Parameters

### Credential resolution

Credentials are resolved once, in the constructor:

1. Explicit keyword arguments (`aws_access_key`, `aws_secret_key`,
   `aws_session_token`, `aws_bearer_token`).
2. The `AWS_CREDENTIALS` profile named by `aws_id`. When the name is missing the
   `default` profile is used. With no `aws_id` the dedicated `bedrock` profile is
   read.
3. The botocore default chain (environment, shared credentials file, SSO,
   instance role), including `AWS_BEARER_TOKEN_BEDROCK` already present in the
   process environment.

A static access key wins over an API key: the bearer token is only resolved when no
access key resolved. The bearer token comes from `aws_bearer_token`, then the
profile's `aws_bearer_token`, then `AWS_NOVA_API_KEY`.

The region comes from `region`, then the profile's `region_name`, then
`BEDROCK_AWS_REGION`, then `AWS_REGION_NAME`, then `us-east-1`. A key can be valid
in one region only, so set the region explicitly when a call is rejected.

### API-key (bearer) authentication and botocore versions

A configured Bedrock API key is authoritative. The client registers it as the
session's `token_provider` and pins `signature_version="bearer"`, so ambient SigV4
credentials are bypassed. botocore 1.40.61 and later call
`load_token(signing_name=...)` on that provider; the provider accepts and ignores
keyword arguments, so older and newer botocore both work. Older releases of this
package fail on botocore 1.40.61 and later with a `TypeError` for the
`signing_name` keyword.

### Tool-round limit

`max_iterations` bounds the tool loop of `ask()` and `resume()`.

- The class default is 15 (`BedrockConverseBase.max_iterations`), inherited by
  `BedrockConverseClient` and `NovaClient`.
- The constructor keyword `max_iterations=` overrides it for one instance.
- `ask(..., max_iterations=N)` overrides it for one call. `None` uses the
  instance value.
- `resume()` takes no argument and uses the instance value, counted from that
  `resume()` call.
- A value that is not an `int >= 1` (a `bool` included, so `True`, `0`, `-1` and
  `"3"` all fail) raises `ValueError`. The constructor checks its own value
  immediately, and `ask()` checks the resolved value before sending any request.
  The resolved value is never `None` on this client, so there is no unlimited mode.

A tool round is one model response whose tool calls the client executes. With a
limit of N the call executes at most N rounds. The request that follows is an
ordinary request, with tools enabled. If the model answers there the call ends as
it always did. If it asks for tools again, those calls are not executed and the
response is discarded. One synthesis request then follows, so a call makes at most
N + 2 model requests. Its billed usage is still accumulated.

The synthesis request is built by the same helper the token-budget finalization
uses: it carries no `toolConfig`, rewrites earlier `toolUse` and `toolResult`
blocks as text and appends the instruction "Answer from the information already
available. Do not request tools." The caller's payload is deep-copied, never
mutated.

The synthesis request goes through the existing loop body, so budget admission,
the fallback-model retry, usage accumulation and lifecycle events apply to it.

### Prompt cache

`prompt_cache=True` marks the system prompt with a Converse `cachePoint` block
only. The `additionalModelRequestFields.promptCaching` field was removed because
Nova rejects it. The block is skipped, with no error, when the installed botocore
service model has no `cachePoint` member (an older botocore) or when the model
family does not support caching. Cache hits show as `cacheReadInputTokens` and
`cacheWriteInputTokens` in the usage metadata.

## Usage Examples

```python
import asyncio

from parrot.clients.amazon.nova import NovaClient


async def main() -> None:
    # Credentials come from the environment (AWS_NOVA_API_KEY or the botocore chain).
    client = NovaClient(max_iterations=4)
    # The async context manager closes the SDK client even when ask() raises.
    async with client:
        response = await client.ask(
            "Summarize the open incidents using the registered tools.",
            model="nova-lite",
            max_iterations=3,
            prompt_cache=True,
        )
    reached = (response.metadata or {}).get("max_iterations_reached", False)
    client.logger.info("answer=%s round_limit_synthesis=%s", response.output, reached)


asyncio.run(main())
```

Here the call limit (3) beats the instance limit (4). `max_iterations_reached` is
`True` only when the answer is the output of the synthesis request.

## Gotchas

An N-round limit allows an ordinary request N+1, then synthesis only if tools remain.
Only a returned round-limit synthesis sets metadata["max_iterations_reached"].
Budget finalization takes precedence; ignored terminal tools mark an active report incomplete.
Streaming retains its existing 25-round cap without this limit or synthesis.
The reused adapter converts binary attachments to strings; text-only tests do not validate multimodal synthesis.

- **Marker absence.** The key is absent when the model answered on request N+1,
  when the call ended before the limit and when a token-budget finalization
  replaced a denied synthesis request. In that last case `stop_reason` is
  `"budget_exhausted"` and the forced-answer state is preserved. A call without a
  budget scope gains no budget report.
- **Budget precedence.** If admission denies the synthesis request, the existing
  owner-only finalization path runs exactly once. When finalization is
  unavailable, already claimed, belongs to a child scope or fails,
  `BudgetExhausted` propagates with the partial answer, as before.
- **Ignored terminal tools.** If the synthesis response still asks for tools
  (`stopReason == "tool_use"` or any `toolUse` block), the calls are never
  executed, the loop ends and the response text, possibly empty, is returned.
  Under an active token-budget scope the report has
  `metadata["token_budget"]["answer_complete"] == False` even when text came back.
- **History rewrite.** The rewrite of tool blocks into text happens on a copy of
  the request. The conversation history that the caller or the loop holds keeps
  its original `toolUse` and `toolResult` blocks.
- **Failing tools.** A tool error goes back to the model as an error
  `toolResult` and counts as a round. A tool that always fails is therefore
  bounded by the same limit.
- **Live evidence.** The live Nova scenarios are host-run and skipped without
  `PARROT_TEST_REAL_LLM=1`. This page does not claim they have run.

## Related

- [OpenAI-compatible clients](openai-compatible.md)
- [Bedrock Mantle](bedrock-mantle.md)
- [Token budgets](token-budgets.md)
