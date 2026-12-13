---
id: F008
query_id: Q029
type: read
intent: "Follow-up (depth 1) to F002/F005: which Bedrock surface actually serves Ergo on this account, and does a dispatcher-shaped tool call work?"
executed_at: 2026-12-04T11:38:00Z
duration_ms: 0
parent_id: F002
depth: 1
---

# F008 — Live probe: Ergo is NOT on bedrock-mantle; it answers a dispatcher-shaped tool call on bedrock-runtime's OpenAI-compatible route

## Summary

Two live checks were run from the main checkout with the credentials in the environment (scripts kept
out of the repo; total spend well under one cent). (1) **Catalog listing, no inference**:
`GET /v1/models` on `bedrock-mantle.us-east-1` (63 models) and `bedrock-mantle.us-west-2` (49 models)
lists no `ergo` id and no `amazon.*` id at all; the Bedrock control plane lists `amazon.ergo-1.0` as
`ACTIVE` with `inferenceTypesSupported = ['INFERENCE_PROFILE']` and the inference profiles
`us.amazon.ergo-1.0` and `global.amazon.ergo-1.0`. (2) **One inference call** to
`https://bedrock-runtime.us-east-1.amazonaws.com/openai/v1/chat/completions`, model
`global.amazon.ergo-1.0`, bearer = `AWS_NOVA_API_KEY` (the only Bedrock key configured), with the same
argument shape `NovaCodeDispatcher._completion_args` sends (`tools`, `tool_choice: auto`,
`parallel_tool_calls: true`, `max_tokens: 8192`): HTTP 200 in 2.0 s, `finish_reason = tool_calls`, one
well-formed `write_file` call, usage 120 prompt / 108 completion tokens of which 81 reasoning. A second
call with `temperature: 0.2` returned HTTP 400: "This model accepts 'temperature' only with the value 1."

## Citations

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/nova.py`
  lines: 160-174
  symbol: `NovaCodeDispatcher._resolve_mantle_base_url`
  excerpt: |
    164         base_url = conf.DEV_LOOP_NOVA_MANTLE_BASE_URL
    167         region = conf.DEV_LOOP_NOVA_MANTLE_REGION
    174         return f"https://bedrock-mantle.{region}.api.aws/v1"

- path: `packages/ai-parrot/src/parrot/conf.py`
  lines: 1253-1258
  symbol: `DEV_LOOP_NOVA_MANTLE_BASE_URL`
  excerpt: |
    1253 # derives it as ``https://bedrock-mantle.{DEV_LOOP_NOVA_MANTLE_REGION}.api.aws/v1``.
    1254 DEV_LOOP_NOVA_MANTLE_BASE_URL: str = config.get("DEV_LOOP_NOVA_MANTLE_BASE_URL", fallback="")
    1257 DEV_LOOP_NOVA_MANTLE_REGION: str = config.get(

## Notes

- Consequence 1: a roster line `{backend: nova, model: global.amazon.ergo-1.0}` would be sent to
  bedrock-mantle and fail — the YAML-only path (F003) does not work for Ergo today.
- Consequence 2: the base URL of the `nova` backend is ONE process-wide setting
  (`DEV_LOOP_NOVA_MANTLE_BASE_URL` / `_REGION`), not per seat. Pointing it at bedrock-runtime would move
  every other nova seat (qwen, kimi, glm, … — all Mantle ids, F004) off the surface that serves them.
  Ergo needs a per-model or per-seat endpoint, or its own backend.
- Consequence 3: the wire protocol the existing tool loop speaks (OpenAI Chat Completions with tools)
  is accepted by Ergo unchanged. No Converse tool loop is needed.
- Consequence 4: any non-1 `temperature` is a hard 400. `_completion_args` forwards
  `profile.temperature` whenever it is not None (F002); the profile's default was not read.
- Not probed: `us.amazon.ergo-1.0`, the Responses route, Converse, streaming, multi-turn tool results,
  `reasoning_effort`, a long coding task, regions other than us-east-1.
- `AWS_BEARER_TOKEN_BEDROCK` and `BEDROCK_MANTLE_API_KEY` are not configured here; `AWS_NOVA_API_KEY`
  is accepted by both surfaces.
