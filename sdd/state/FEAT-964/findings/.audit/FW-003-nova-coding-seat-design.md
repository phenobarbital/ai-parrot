---
id: FW-003
query_id: Q005
type: wiki_query
intent: "Prior design of the nova coding seat (FEAT novaclient-dev-loop) and its decisions."
executed_at: 2026-12-04T11:40:00Z
duration_ms: 0
parent_id: null
depth: 1
---

# FW-003 — Nova coding seat runs on bedrock-mantle, never on Converse

## Summary

`NovaCodeDispatcher` (spec `novaclient-dev-loop`, TASK-2086) is a local tool loop inherited from
`LLMCodeDispatcher` whose `client_factory` builds a `BedrockMantleClient`. The design explicitly
forbids driving the dev seat through `NovaClient`/Converse: `BedrockConverseBase` has no
OpenAI-shaped `_chat_completion`, so dispatch would raise `DispatchExecutionError`. Model IDs on
Mantle are unprefixed (`minimax.minimax-m2.5`, `moonshotai.kimi-k2.5`, `zai.glm-5`) and
`_completion_args` applies a per-model output clamp. Consequence: an Ergo code seat on the
existing `nova` backend works only if Ergo is exposed on Mantle Chat Completions; if it is
Converse-only, a new dispatcher path is needed.

## Citations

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

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/nova.py`
  lines: n/a
  symbol: `NovaAdversarialReviewDispatcher`
  excerpt: |
    class NovaAdversarialReviewDispatcher: Read-only adversarial second-opinion reviewer on a
    Bedrock Converse model.  def review(self): ... directly against NovaClient.ask()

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

- path: `sdd/tasks/index/novaclient-dev-loop.json`
  lines: n/a
  symbol: `novaclient-dev-loop`
  wiki: `file:sdd/tasks/index/novaclient-dev-loop.json` (score 1.00)
  excerpt: |
    per-spec index of the feature that introduced the Nova dev/review seats

## Notes

- Related pages (wiki_related on nova.py): `dispatchers/llm.py`, `dispatchers/_shared.py`,
  `flows/dev_loop/models/nova.py` (profile incl. `NovaCodeDispatchProfile`), `clients/factory.py`,
  `code_review.py`.
- TASK-2086 added `DEV_LOOP_NOVA_*` config keys (base URL, region, code model) to `parrot/conf.py`.
- [cross-lane: type=read, intent=read _completion_args in nova.py for the per-model clamp table — a new model (Ergo: always-reasoning, 128K output) likely needs an entry]
- [cross-lane: type=grep, intent=DEV_LOOP_NOVA_ keys in parrot/conf.py and their defaults]
