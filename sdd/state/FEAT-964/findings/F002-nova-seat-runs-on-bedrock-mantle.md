---
id: F002
query_id: Q008, Q026, Q003, Q005
type: read + git_log + wiki_page + wiki_query
intent: "Read the nova dispatcher: which client it builds, how it resolves the model ID, tool loop, credentials."
executed_at: 2026-12-04T11:41:00Z
duration_ms: 0
parent_id: null
depth: 1
merged_from: [FC-002, FG-003, FW-002, FW-003]
---

# F002 — The nova coding seat runs on Bedrock Mantle (OpenAI-compatible), never Converse; dispatcher design and history

## Summary

**[FC-002]** `NovaCodeDispatcher` extends `LLMCodeDispatcher` and builds a `BedrockMantleClient` (Chat Completions at
`https://bedrock-mantle.{region}.api.aws/v1`), explicitly NOT `NovaClient`/Converse, because the Converse
base exposes no OpenAI-shaped `_chat_completion`. The model id comes from `LLMFactory.parse_llm_string(llm)`
and is forwarded verbatim — no enum check, no `translate()`. Credentials: `conf.AWS_NOVA_API_KEY` (bearer)
plus `DEV_LOOP_NOVA_MANTLE_BASE_URL` or `DEV_LOOP_NOVA_MANTLE_REGION`. Output tokens are clamped by a
per-model table `MODEL_MAX_OUTPUT_TOKENS` (unmapped models pass unclamped); the profile caps `max_tokens`
at 32768 and defaults to 4096. Consequence: an Ergo code seat on backend `nova` works only if Ergo is served
on the Mantle chat-completions route — the repo already records one model (`google.gemma-4-26b-a4b`) and one
family (Llama4 Maverick) that are Converse-only.

**[FG-003]** 15 commits in the 180-day window (2026-08-03 → 2026-09-05); nothing has touched the file in the
last three months, so the dispatcher is stable. The substantive changes are the August
novaclient-dev-loop series (reviewer dispatcher, PR-summary seat, credential rule) and
`e3b51996d3`, which introduced `NOVA_DEFAULT_CONVERSE_MODEL` and co-changed
`docs/dev_loop/nova-backend.md`, `conf.py` and `flows/dev_loop/catalog.py`. September commits are
import-path moves (PEP 420 client split) and formatting.

**[FW-002]** `BedrockMantleClient(OpenAIBaseClient)` only resolves endpoint
(`https://bedrock-mantle.{region}.api.aws/v1`, default region `us-east-1`) and API key
(`BEDROCK_MANTLE_API_KEY`, then `AWS_NOVA_API_KEY`); all completion/tool-calling machinery is
inherited. It imports `AmazonModel` from `..models`. It coexists with the boto/Converse clients
(`BedrockConverseClient`, `NovaClient`). A wrong region shows up as a DNS/connection error, not
an auth error. Whether Ergo is served on Mantle (vs Converse only) is NOT answered by the wiki.

**[FW-003]** `NovaCodeDispatcher` (spec `novaclient-dev-loop`, TASK-2086) is a local tool loop inherited from
`LLMCodeDispatcher` whose `client_factory` builds a `BedrockMantleClient`. The design explicitly
forbids driving the dev seat through `NovaClient`/Converse: `BedrockConverseBase` has no
OpenAI-shaped `_chat_completion`, so dispatch would raise `DispatchExecutionError`. Model IDs on
Mantle are unprefixed (`minimax.minimax-m2.5`, `moonshotai.kimi-k2.5`, `zai.glm-5`) and
`_completion_args` applies a per-model output clamp. Consequence: an Ergo code seat on the
existing `nova` backend works only if Ergo is exposed on Mantle Chat Completions; if it is
Converse-only, a new dispatcher path is needed.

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
  cited_by: FC-002

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/nova.py`
  lines: 1-29
  symbol: `nova (module docstring)`
  excerpt: |
    11 This dispatcher does **NOT** drive the dev seat through :class:`NovaClient`/
    12 Converse — ``BedrockConverseBase`` exposes no OpenAI-shaped
    13 ``_chat_completion``, so the base dispatcher's ``_chat_completion`` would
    14 raise ``DispatchExecutionError("... does not expose chat completion")``
  cited_by: FC-002

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/nova.py`
  lines: 144-174
  symbol: `NovaCodeDispatcher._resolve_bedrock_api_key`
  excerpt: |
    152         api_key = conf.AWS_NOVA_API_KEY
    164         base_url = conf.DEV_LOOP_NOVA_MANTLE_BASE_URL
    167         region = conf.DEV_LOOP_NOVA_MANTLE_REGION
    174         return f"https://bedrock-mantle.{region}.api.aws/v1"
  cited_by: FC-002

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
  cited_by: FC-002

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/models/nova.py`
  lines: 51-56
  symbol: `MODEL_MAX_OUTPUT_TOKENS`
  excerpt: |
    51 MODEL_MAX_OUTPUT_TOKENS: dict[str, int] = {
    52     "minimax.minimax-m2.5": 8_192,
    53     "moonshotai.kimi-k2.5": 16_384,
    54     "zai.glm-5": 131_072,
    55     "anthropic.claude-opus-5": 131_072,
  cited_by: FC-002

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
  cited_by: FC-002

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
  cited_by: FC-002, FW-002

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/agent_builder.py`
  lines: 273-279
  symbol: `build_dispatcher (nova branch)`
  excerpt: |
    273     if spec.agent == "nova":
    274         dispatcher = NovaCodeDispatcher(**common)
    275         profile = NovaCodeDispatchProfile(
    276             model=spec.model or config_getter("DEV_LOOP_NOVA_CODE_MODEL", "minimax.minimax-m2.5"),
    277             max_turns=llm_max_turns,
  cited_by: FC-002

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py`
  lines: 3903-3903
  symbol: `SddCoderEngine._run_attempt`
  excerpt: |
    3903                 DevAgentSpec(agent=seat.backend, model=seat.model),
  cited_by: FC-002

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/nova.py`
  lines: null
  symbol: `NOVA_DEFAULT_CONVERSE_MODEL`
  excerpt: |
    commit e3b51996d3 2026-08-05 fix(dev-loop): default Nova Converse seats to native Nova models
    "Both seats now default to `us.amazon.nova-2-lite-v1:0` via the new
    `NOVA_DEFAULT_CONVERSE_MODEL` constant ... The `us.` geo prefix is mandatory:
    Nova 2 Lite has no in-region access."
    files: docs/dev_loop/nova-backend.md (+29/-11), packages/ai-parrot/src/parrot/conf.py (+26/-5),
           flows/dev_loop/catalog.py (+6/-2), dispatchers/nova.py (+92/-11)
  cited_by: FG-003

- path: `packages/ai-parrot/src/parrot/conf.py`
  lines: null
  symbol: null
  excerpt: |
    commit e3b51996d3: "conf.py duplicates the literal rather than importing it (conf.py is
    foundational and must not pull in parrot.flows); test_nova_profiles.py pins the two copies
    equal so they cannot drift."
  cited_by: FG-003

- path: `docs/dev_loop/nova-backend.md`
  lines: null
  symbol: null
  excerpt: |
    co-changed in e3b51996d3 — the operator doc for the nova backend
  cited_by: FG-003

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/nova.py`
  lines: null
  symbol: `NovaAdversarialReviewDispatcher`
  excerpt: |
    commit 099b3a46f0 2026-08-03 feat(novaclient-dev-loop): TASK-2087 —
    NovaAdversarialReviewDispatcher read-only reviewer (+178/-1)
  cited_by: FG-003, FW-003

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/nova.py`
  lines: n/a (wiki page, module docstring + outline)
  symbol: `NovaCodeDispatcher`
  wiki: `file:packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/nova.py` (score 0.98)
  excerpt: |
    This dispatcher does **NOT** drive the dev seat through NovaClient/Converse —
    BedrockConverseBase exposes no OpenAI-shaped _chat_completion ...
    class NovaCodeDispatcher:
        def _create_mantle_client(self, llm)
        def _resolve_bedrock_api_key()
        def _resolve_mantle_base_url()
        def _completion_args(self, profile, tools): Build MiniMax/Kimi/GLM-appropriate completion args.
  cited_by: FW-003

- path: `sdd/tasks/completed/TASK-2086-nova-code-dispatcher.md`
  lines: n/a (section "Verified AWS Facts")
  symbol: `TASK-2086`
  wiki: `file:sdd/tasks/completed/TASK-2086-nova-code-dispatcher.md` (score 0.98)
  excerpt: |
    bedrock-mantle (OpenAI-compatible):  https://bedrock-mantle.{region}.api.aws/v1
      MiniMax M2.5  minimax.minimax-m2.5   Chat Completions ✅  no prefix  max output  8K
      Kimi K2.5     moonshotai.kimi-k2.5   Chat Completions ✅  no prefix  max output 16K
      GLM-5         zai.glm-5              Chat Completions ✅  no prefix  max output 128K
      Anthropic models: Chat Completions ❌ — served at /anthropic/v1/messages instead
  cited_by: FW-003

- path: `sdd/tasks/index/novaclient-dev-loop.json`
  lines: n/a
  symbol: `novaclient-dev-loop`
  wiki: `file:sdd/tasks/index/novaclient-dev-loop.json` (score 1.00)
  excerpt: |
    per-spec index of the feature that introduced the Nova dev/review seats
  cited_by: FW-003

<!-- FG-003 -->
Per-commit entries (each touches nova.py; other files not expanded except e3b51996d3):

| SHA | Date | Message | nova.py |
|---|---|---|---|
| 14b548483c | 2026-09-05 | style: apply black formatting (post sdd-worker) | +3 |
| a0471ded2d | 2026-09-04 | TASK-2846 — hard-cut every provider-enum import outside parrot/clients/ | +16/-3 |
| 6a4e7dbcf2 | 2026-09-04 | TASK-2845 — convert bedrock+nova→amazon/ folders with their enums | +4/-4 |
| 6845bb8cb6 | 2026-09-04 | TASK-2842 — convert gpt.py + Codex to parrot/clients/openai/ | +1/-1 |
| 393317e137 | 2026-09-02 | fix(dev-loop-dispatch-event-legibility): address code-reviewer findings | +8 |
| cc304eb545 | 2026-09-02 | style: apply black formatting | +12/-25 |
| a331e5878e | 2026-09-02 | TASK-2728 — LLM-family payload parity + labels | +3 |
| 3e998c342d | 2026-09-01 | fix(dev-loop): stop the LLM coding loop burning its turn budget on dead tools | +3/-1 |
| 22ea6d7de3 | 2026-08-21 | fix(openai-compatible-clients): address code-review findings | +23/-8 |
| e3b51996d3 / 66953d7613 | 2026-08-05 | fix(dev-loop): default Nova Converse seats to native Nova models | +92/-11 |
| 0a06518bc6 | 2026-08-03 | fix(novaclient-dev-loop): mechanical-seat opt-in must not use generic AWS creds | +26/-15 |
| 7742b6b7e5 | 2026-08-03 | fix(novaclient-dev-loop): address code-review findings | +39/-3 |
| c102c204e7 | 2026-08-03 | TASK-2092 — Haiku PR-body enrichment | +65 |
| 099b3a46f0 | 2026-08-03 | TASK-2087 — NovaAdversarialReviewDispatcher read-only reviewer | +178/-1 |

## Notes

[citation-check: missing] docs/dev_loop/nova-backend.md — the path was taken from the file list of commit e3b51996d3; it does not exist in the current tree.

<!-- from FC-002 -->
- The dispatcher reads `conf.AWS_NOVA_API_KEY` only, while the roster probe and `BedrockMantleClient`
  also accept `BEDROCK_MANTLE_API_KEY` (FC-003) — a seat can probe as available with only
  `BEDROCK_MANTLE_API_KEY` set and then fail at dispatch. Pre-existing, not specific to Ergo.
- `_completion_args` always sends `tools`, `tool_choice: auto`, `parallel_tool_calls`; and `temperature`
  only when the profile sets it. The Ergo model card recommends temperature 1.0 / top_p 0.99 and says
  reasoning is always on (fixed effort); tool-calling format is "not stated" on the card.
- Ergo's stated max output is 131,072; the profile's `le=32768` already bounds it lower, so a
  `MODEL_MAX_OUTPUT_TOKENS` row is optional, not required.
- [cross-lane: type=git_log, intent=history of dispatchers/nova.py for fixes around always-reasoning models spending the completion budget (cf. live-matrix MAX_TOKENS comment)]

<!-- from FG-003 -->
- `0a06518bc6` ("must not use generic AWS creds") signals a deliberate credential rule for nova
  seats; which env vars a seat may use is only visible in the source.
  [cross-lane: type=read, intent=in dispatchers/nova.py find the credential-resolution block (BEDROCK_MANTLE_API_KEY / AWS_NOVA_API_KEY vs generic AWS creds) and state which surface (Converse or Mantle) the coding seat calls]
- `22ea6d7de3` (openai-compatible-clients) and the existence of a separate `dispatchers/mantle.py`
  suggest the coding seat may run over the OpenAI-compatible surface rather than Converse; this
  lane cannot confirm it. The Ergo docs found by web search describe the Converse API with
  `global.amazon.ergo-1.0`, so the surface question is material.
- `3e998c342d` (turn budget burned on dead tools) is a known failure mode of LLM-family coding
  seats that a new always-reasoning model would be exposed to.

<!-- from FW-002 -->
- The web source in `source.md` documents Ergo for the **Converse** API with a `global.`/`us.`
  prefix; the existing coding seat runs on **Mantle** with unprefixed IDs (see FW-003). Which
  surface serves Ergo is the key live-probe question.
- [cross-lane: type=read, intent=in mantle.py find how AmazonModel is used (default/fallback model ids) and whether an inference-profile prefix would be passed through unchanged]

<!-- from FW-003 -->
- Related pages (wiki_related on nova.py): `dispatchers/llm.py`, `dispatchers/_shared.py`,
  `flows/dev_loop/models/nova.py` (profile incl. `NovaCodeDispatchProfile`), `clients/factory.py`,
  `code_review.py`.
- TASK-2086 added `DEV_LOOP_NOVA_*` config keys (base URL, region, code model) to `parrot/conf.py`.
- [cross-lane: type=read, intent=read _completion_args in nova.py for the per-model clamp table — a new model (Ergo: always-reasoning, 128K output) likely needs an entry]
- [cross-lane: type=grep, intent=DEV_LOOP_NOVA_ keys in parrot/conf.py and their defaults]
