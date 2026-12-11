---
id: FG-002
query_id: Q041
type: git_log
intent: "Was promptCaching ever written by the client, and when was it removed (pickaxe)?"
executed_at: 2026-12-11T19:46:00Z
duration_ms: 1500
parent_id: null
depth: 1
---

# FG-002 — `additionalModelRequestFields.promptCaching` was emitted since 2026-07-11 and removed on 2026-12-11 (PR #2357)

## Summary

Pickaxe over all refs finds exactly two commits: `537d78acdb` (2026-07-11, TASK-1746) introduced the field and
`48a41a0557` (2026-12-11, merged by `167cb9ecd3`, PR #2357) removed it. The removal commit's message describes
the exact defect in the source ("Extra inputs are not permitted"). The fix is on `origin/dev` but **no tag
contains it** and `origin/main` is not among the containing branches — so every released version, v3.0.0
included, still sends the field.

## Citations

- path: `packages/ai-parrot-client-amazon/src/parrot/clients/amazon/bedrock.py`
  symbol: `BedrockConverseBase.ask`
  commit: `48a41a0557` 2026-12-11 Jesus Lara — fix(bedrock): make prompt caching work on the Converse client
  files touched: `packages/ai-parrot-client-amazon/src/parrot/clients/amazon/bedrock.py` (+217/−24),
    `packages/ai-parrot-client-amazon/tests/unit/test_bedrock_prompt_cache.py` (new, 240 lines),
    `packages/ai-parrot/tests/clients/test_bedrock_advanced.py`
  excerpt: |
    @@ -1220,6 +1389,4 @@ class BedrockConverseBase(AbstractClient):
                         "budget_tokens": thinking_budget,
                     }
    -        if prompt_cache:
    -            additional_fields["promptCaching"] = {"cachePoint": {"type": "default"}}
             if additional_fields:
                 payload["additionalModelRequestFields"] = additional_fields

- path: `packages/ai-parrot-client-amazon/src/parrot/clients/amazon/bedrock.py`
  symbol: `BedrockConverseBase._apply_cache_hints`
  commit: `48a41a0557` (same commit — adds `_apply_cache_hints`, `prompt_cache` on `ask_stream`, family +
    botocore-shape gating of the `cachePoint` block)

- commit: `167cb9ecd3` 2026-12-11 phenobarbital — Merge pull request #2357 from phenobarbital/fix-bedrockcache-bedrock-prompt-cache
- commit: `537d78acdb` 2026-07-11 Jesus — feat(bedrock-client-llm): TASK-1746 — BedrockConverseClient Advanced Features (introduced the field)

- containment of `48a41a0557`:
  `git branch -r --contains` → `origin/dev`, `origin/feat/company-agent-knowledge-planes`,
  `origin/fix-bedrockcache-bedrock-prompt-cache`, `origin/fix/retired-client-models` (not `origin/main`);
  `git tag --contains` → empty.

## Notes

Item 4 of the source is therefore already fixed in code on `dev`; what remains for FEAT-1015 is live verification
against Nova models and getting it released. The commit message says the checkpoint is sent "only to model
families that accept it" — whether Nova is in that set is a codebase question.
[cross-lane: type=read, intent=check `supports_prompt_cache` / `_PROMPT_CACHE_FAMILIES` in bedrock.py: are amazon.nova-* ids included, i.e. does Nova get a cachePoint or plain text?]
[cross-lane: type=read, intent=read packages/ai-parrot-client-amazon/tests/unit/test_bedrock_prompt_cache.py — existing unit coverage for the fix]
