---
id: FC-002
query_id: Q008
type: read
intent: "Read the nova dispatcher: which client it builds, how it resolves the model ID, tool loop, credentials."
executed_at: 2026-12-04T11:41:00Z
duration_ms: 0
parent_id: null
depth: 0
---

# FC-002 — The `nova` coding seat is OpenAI-compatible bedrock-mantle only, never Converse; model id is passed through unvalidated

## Summary

`NovaCodeDispatcher` extends `LLMCodeDispatcher` and builds a `BedrockMantleClient` (Chat Completions at
`https://bedrock-mantle.{region}.api.aws/v1`), explicitly NOT `NovaClient`/Converse, because the Converse
base exposes no OpenAI-shaped `_chat_completion`. The model id comes from `LLMFactory.parse_llm_string(llm)`
and is forwarded verbatim — no enum check, no `translate()`. Credentials: `conf.AWS_NOVA_API_KEY` (bearer)
plus `DEV_LOOP_NOVA_MANTLE_BASE_URL` or `DEV_LOOP_NOVA_MANTLE_REGION`. Output tokens are clamped by a
per-model table `MODEL_MAX_OUTPUT_TOKENS` (unmapped models pass unclamped); the profile caps `max_tokens`
at 32768 and defaults to 4096. Consequence: an Ergo code seat on backend `nova` works only if Ergo is served
on the Mantle chat-completions route — the repo already records one model (`google.gemma-4-26b-a4b`) and one
family (Llama4 Maverick) that are Converse-only.

## Citations

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/nova.py`
  lines: 66-142
  symbol: `NovaCodeDispatcher._create_mantle_client`
  excerpt: |
    126         from parrot.clients.amazon.nova.mantle import BedrockMantleClient
    128         _provider, model = LLMFactory.parse_llm_string(llm)
    130         if model:
    131             init_params["model"] = model
    138         return BedrockMantleClient(
    139             api_key=self._resolve_bedrock_api_key(),
    140             base_url=self._resolve_mantle_base_url(),

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/nova.py`
  lines: 1-29
  symbol: `nova (module docstring)`
  excerpt: |
    11 This dispatcher does **NOT** drive the dev seat through :class:`NovaClient`/
    12 Converse — ``BedrockConverseBase`` exposes no OpenAI-shaped
    13 ``_chat_completion``, so the base dispatcher's ``_chat_completion`` would
    14 raise ``DispatchExecutionError("... does not expose chat completion")``

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/nova.py`
  lines: 144-174
  symbol: `NovaCodeDispatcher._resolve_bedrock_api_key`
  excerpt: |
    152         api_key = conf.AWS_NOVA_API_KEY
    164         base_url = conf.DEV_LOOP_NOVA_MANTLE_BASE_URL
    167         region = conf.DEV_LOOP_NOVA_MANTLE_REGION
    174         return f"https://bedrock-mantle.{region}.api.aws/v1"

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/nova.py`
  lines: 176-200
  symbol: `NovaCodeDispatcher._completion_args`
  excerpt: |
    190         args: Dict[str, Any] = {
    191             "tools": tools,
    192             "tool_choice": "auto",
    195             "parallel_tool_calls": getattr(profile, "parallel_tool_calls", True),
    196             "max_tokens": effective_max_tokens(model or profile.model, profile.max_tokens, self.logger),
    198         if profile.temperature is not None:
    199             args["temperature"] = profile.temperature

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/models/nova.py`
  lines: 51-56
  symbol: `MODEL_MAX_OUTPUT_TOKENS`
  excerpt: |
    51 MODEL_MAX_OUTPUT_TOKENS: dict[str, int] = {
    52     "minimax.minimax-m2.5": 8_192,
    53     "moonshotai.kimi-k2.5": 16_384,
    54     "zai.glm-5": 131_072,
    55     "anthropic.claude-opus-5": 131_072,

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/models/nova.py`
  lines: 93-127
  symbol: `NovaCodeDispatchProfile`
  excerpt: |
    102     model: str = Field(
    103         default="minimax.minimax-m2.5",
    110     llm: str = "nova:minimax.minimax-m2.5"
    111     max_tokens: int = Field(
    112         default=4096,
    113         ge=256,
    114         le=32768,

- path: `packages/ai-parrot-client-amazon/src/parrot/clients/amazon/nova/mantle.py`
  lines: 99-126
  symbol: `BedrockMantleClient`
  excerpt: |
    101     models: type[Enum] = AmazonModel
    102     _default_model: str = "openai.gpt-oss-120b"
    105     # "google.gemma-4-26b-a4b", but a live probe (2026-09-05) got back
    106     # ``400 validation_error: model 'google.gemma-4-26b-a4b' isn't supported
    107     # on this route`` — the id is not valid on Mantle's chat-completions
    112     _fallback_model: str | None = None
    121         resolved_key = api_key or BEDROCK_MANTLE_API_KEY or AWS_NOVA_API_KEY

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/agent_builder.py`
  lines: 273-279
  symbol: `build_dispatcher`
  excerpt: |
    273     if spec.agent == "nova":
    274         dispatcher = NovaCodeDispatcher(**common)
    275         profile = NovaCodeDispatchProfile(
    276             model=spec.model or config_getter("DEV_LOOP_NOVA_CODE_MODEL", "minimax.minimax-m2.5"),
    277             max_turns=llm_max_turns,

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py`
  lines: 3903-3903
  symbol: `SddCoderEngine._run_attempt`
  excerpt: |
    3903                 DevAgentSpec(agent=seat.backend, model=seat.model),

## Notes

- The dispatcher reads `conf.AWS_NOVA_API_KEY` only, while the roster probe and `BedrockMantleClient`
  also accept `BEDROCK_MANTLE_API_KEY` (FC-003) — a seat can probe as available with only
  `BEDROCK_MANTLE_API_KEY` set and then fail at dispatch. Pre-existing, not specific to Ergo.
- `_completion_args` always sends `tools`, `tool_choice: auto`, `parallel_tool_calls`; and `temperature`
  only when the profile sets it. The Ergo model card recommends temperature 1.0 / top_p 0.99 and says
  reasoning is always on (fixed effort); tool-calling format is "not stated" on the card.
- Ergo's stated max output is 131,072; the profile's `le=32768` already bounds it lower, so a
  `MODEL_MAX_OUTPUT_TOKENS` row is optional, not required.
- [cross-lane: type=git_log, intent=history of dispatchers/nova.py for fixes around always-reasoning models spending the completion budget (cf. live-matrix MAX_TOKENS comment)]
