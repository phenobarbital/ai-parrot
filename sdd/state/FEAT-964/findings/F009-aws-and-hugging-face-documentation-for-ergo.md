---
id: F009
query_id: Q030
type: read
intent: "External documentation for Amazon Ergo 1.0 (requester-supplied model card + AWS Bedrock docs): endpoints, ids, auth, limits, coding-tool setups."
executed_at: 2026-12-04T11:36:00Z
duration_ms: 0
parent_id: null
depth: 0
---

# F009 — External docs: Ergo is served on bedrock-runtime (Responses, Chat Completions, Converse, InvokeModel), inference profiles only

## Summary

Sources read on 2026-12-04: the Hugging Face card https://huggingface.co/Amazon-FMR/Ergo and the AWS
pages `model-card-amazon-ergo-1-0.html` and `model-card-amazon-ergo-1-0-coding-tools.html` under
https://docs.aws.amazon.com/bedrock/latest/userguide/ . No repository path is cited — this finding is
external evidence only. AWS lists four APIs, all on **bedrock-runtime**: Responses, Chat Completions
(base URL `https://bedrock-runtime.<region>.amazonaws.com/openai/v1`), Converse and InvokeModel;
bedrock-mantle is not mentioned. The base id `amazon.ergo-1.0` cannot be called (400, in-region not
supported); use `global.amazon.ergo-1.0` (any commercial region) or `us.amazon.ergo-1.0` (US only, ~10%
dearer). Auth in the examples is a Bedrock API key in `AWS_BEARER_TOKEN_BEDROCK`. Client-side tool use
is supported in OpenAI function format. The model always reasons; reasoning counts against the output
limit and AWS advises at least 8,192 output tokens (symptom of too few: empty answer with stop reason
`max_tokens`). Chat Completions accepts `reasoning_effort` low|medium|high|xhigh|max (`none` → 400) —
the Hugging Face card instead says "fixed reasoning effort"; the two sources disagree.

## Citations

(none in the repository — external sources only)

## Notes

- Limits: context 1M (configs use 1048568), max output 131,072, text only. Knowledge cutoff: May 2026
  (AWS) / June 2026 (Hugging Face).
- Price per 1M tokens: global profile $1.00 in / $3.00 out / $0.03 cache read / $1.25 cache write;
  US profile $1.10 / $3.30 / $0.033 / $1.375. "Each request reserves its full output limit against
  your account's quota, so keep limit.output close to what you need."
- AWS documents three coding-tool setups: OpenCode (openai-compatible provider), **Codex CLI**
  (`model_provider = "bedrock-runtime"`, `wire_api = "responses"`, `env_key = "AWS_BEARER_TOKEN_BEDROCK"`,
  `web_search = "disabled"` required, `AWS_REGION` must be exported) and Claude Code through a local
  LiteLLM proxy. The Codex one is a second possible route for a seat (the roster already has a `codex`
  backend), with the model driven by the Codex harness rather than by the repository's own tool loop.
- Hugging Face card: open weights (MXFP4 626 GB … BF16 2.22 TB), also on OpenRouter
  (`amazon/ergo-1.0`), vLLM / SGLang serve it OpenAI-compatibly. Recommended sampling temperature 1.0,
  top_p 0.99. Stated limitation: first-attempt accuracy trails the strongest closed models; the card
  recommends letting the agent test and verify its own changes.
- Not stated by either source: parallel tool calls, `tool_choice` values, how reasoning content is
  returned. F008 answers the first two empirically for one call.
