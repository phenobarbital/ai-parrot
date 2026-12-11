---
id: FW-006
query_id: Q007
type: wiki_query
intent: "Find existing wiki docs on Bedrock prompt caching / cachePoint and API-key auth."
executed_at: 2026-12-11T20:32:09Z
duration_ms: 0
parent_id: null
depth: 1
---

# FW-006 — No wiki page documents Converse prompt caching or bearer-key auth; tests for both exist

## Summary

`wiki/clients/` has nine pages (abstract-client, anthropic-client, bedrock-mantle, gemini4-client,
jev, meta, openai-compatible, per-loop-cache, token-budgets) and none is a Bedrock Converse / Nova
page: a grep for `promptCaching|cachePoint|prompt_cache|bearer|AWS_BEARER_TOKEN_BEDROCK` over
`wiki/clients/*.md` matches only the Mantle page's bearer-key lines. The wiki query does surface the
code and tests that own both topics: `bedrock.py` (file page), a dedicated prompt-cache unit test in
the amazon distribution, the credentials test (bearer token), and a live model-support matrix test.

## Citations

- path: `packages/ai-parrot-client-amazon/tests/unit/test_bedrock_prompt_cache.py`
  wiki_page_id: file:packages/ai-parrot-client-amazon/tests/unit/test_bedrock_prompt_cache.py (score 27.88)
  excerpt: |
    Prompt caching on the Bedrock Converse client: ``cachePoint`` placement and gating.

- path: `packages/ai-parrot/tests/clients/test_bedrock_credentials.py`
  wiki_page_id: file:packages/ai-parrot/tests/clients/test_bedrock_credentials.py (score 29.13)
  excerpt: |
    Unit tests for the ``aws_id`` credential resolution fix (FEAT-315, TASK-1806).

- path: `packages/ai-parrot/tests/clients/test_bedrock_live_matrix.py`
  wiki_page_id: file:packages/ai-parrot/tests/clients/test_bedrock_live_matrix.py (score 27.87)
  excerpt: |
    Live model-support matrix for AWS Bedrock (FEAT-407 / FEAT-405 follow-up).

- path: `packages/ai-parrot-client-amazon/src/parrot/clients/amazon/bedrock.py`
  wiki_page_id: file:packages/ai-parrot-client-amazon/src/parrot/clients/amazon/bedrock.py (score 42.81)
  excerpt: |
    Native AWS Bedrock Converse API client for AI-Parrot (FEAT-302, FEAT-315).

- path: `sdd/tasks/completed/TASK-1746-advanced-features.md`
  wiki_page_id: file:sdd/tasks/completed/TASK-1746-advanced-features.md (score 31.31)
  excerpt: |
    TASK-1746: BedrockConverseClient Advanced Features

- path: `packages/ai-parrot/tests/bots/test_bedrock_bot_wiring.py`
  wiki_page_id: file:packages/ai-parrot/tests/bots/test_bedrock_bot_wiring.py (score 27.35)
  excerpt: |
    issue:be9b40e8105e: Claude on Bedrock from a bot.

- path: `wiki/clients/bedrock-mantle.md`
  lines: 23
  excerpt: |
    API key as a plain bearer token — no AWS SigV4 signing, no `aioboto3`.

- path: `wiki/clients/token-budgets.md`
  excerpt: |
    (exists; "cumulative question token budgets on Mantle / Bedrock (FEAT-550)" per the Mantle page)

## Notes

- Tests for Bedrock are split across two distributions: `packages/ai-parrot/tests/clients/test_bedrock_*.py`
  (legacy location) and `packages/ai-parrot-client-amazon/tests/unit/`. The live E2E has an existing
  sibling to model on: `test_bedrock_live_matrix.py`.
- The parent's earlier grep found `promptCaching` in source nowhere and in exactly one test comment
  (`packages/ai-parrot/tests/clients/test_bedrock_advanced.py:99`: "models reject an extra
  ``promptCaching`` field") — i.e. the field may already have been removed on dev.
- [cross-lane: type=git_log, intent=pickaxe promptCaching to date its removal and check whether the user's run predates it (plan Q041)]
- [cross-lane: type=read, intent=read test_bedrock_prompt_cache.py and test_bedrock_live_matrix.py for gating rules, markers and env keys (plan Q024/Q027)]
- A documentation gap any spec would have to fill: no `wiki/clients/` page for Bedrock Converse / Nova.
