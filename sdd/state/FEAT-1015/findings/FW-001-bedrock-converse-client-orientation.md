---
id: FW-001
query_id: Q001
type: wiki_query
intent: "Orient: locate the Bedrock Converse client and its tool loop."
executed_at: 2026-12-11T19:30:12Z
duration_ms: 0
parent_id: null
depth: 0
---

# FW-001 — Bedrock Converse client lives in the ai-parrot-client-amazon distribution

## Summary

The wiki query (run by the parent) plus the code outline place the Converse engine in
`packages/ai-parrot-client-amazon/src/parrot/clients/amazon/bedrock.py`: one class
`BedrockConverseBase` (L223-2549) holding `ask`, `ask_stream`, `resume`, `invoke`, the
prompt-cache helpers and the bearer-token provider, and a thin `BedrockConverseClient`
(L2552-2597) for non-Nova families. Prior SDD documents on the client: FEAT-302
(`bedrock-client-llm`), TASK-1745 (core), TASK-1746 (advanced features).

## Citations

- path: `packages/ai-parrot-client-amazon/src/parrot/clients/amazon/bedrock.py`
  lines: 195-220
  symbol: `_StaticBedrockTokenProvider`
  wiki_page_id: code outline of the file (wiki_code_outline, namespace local)
  excerpt: |
    class _StaticBedrockTokenProvider  — "Serves a fixed Bedrock API key as a botocore auth token."
    load_token(self) -> _StaticBedrockTokenProvider   # L214-216
    get_frozen_token(self) -> Any                       # L218-220

- path: `packages/ai-parrot-client-amazon/src/parrot/clients/amazon/bedrock.py`
  lines: 1250-1725
  symbol: `BedrockConverseBase.ask`
  excerpt: |
    "Ask Bedrock a question via the Converse API, with tool-use loop."

- path: `packages/ai-parrot-client-amazon/src/parrot/clients/amazon/bedrock.py`
  lines: 1728-2087
  symbol: `BedrockConverseBase.ask_stream`
  excerpt: |
    "Stream a Bedrock Converse response with tool-use support."

- path: `packages/ai-parrot-client-amazon/src/parrot/clients/amazon/bedrock.py`
  lines: 2090-2396
  symbol: `BedrockConverseBase.resume`

- path: `packages/ai-parrot-client-amazon/src/parrot/clients/amazon/bedrock.py`
  lines: 947-1032
  symbol: `BedrockConverseBase._apply_cache_hints`
  excerpt: |
    "Write the Converse ``system`` blocks, with ``cachePoint`` checkpoints."

- path: `packages/ai-parrot-client-amazon/src/parrot/clients/amazon/bedrock.py`
  lines: 564-667
  symbol: `BedrockConverseBase._finalize_budgeted`
  excerpt: |
    "Owner-only, one tools-disabled final attempt inside A_final (spec §2.3); raises BudgetExhausted with partial_text otherwise."

- path: `packages/ai-parrot-client-amazon/src/parrot/clients/amazon/bedrock.py`
  lines: 144-154
  symbol: `supports_prompt_cache`

- path: `sdd/specs/bedrock-client-llm.spec.md`
  wiki_page_id: file:sdd/specs/bedrock-client-llm.spec.md (score 0.73)

- path: `packages/ai-parrot/tests/clients/test_bedrock_integration.py`
  symbol: `TestBedrockIntegration`
  wiki_page_id: sym:packages/ai-parrot/tests/clients/test_bedrock_integration.py#TestBedrockIntegration (score 0.78)

## Notes

Line numbers come from the wiki symbol outline (not stale per the plane); the codebase lane
reads the bodies. The federated namespaces (eventbus, flowtask, querysource, navigator-auth)
return noise for these queries — use namespace `local`.
